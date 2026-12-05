"""Shared image-processing core used by both the Lambda and the Fargate worker.

Both backends call process_record() with the same S3 event record, so the
validation, transformation, and commit logic is identical on both paths.

Input key layout:   <backend>/<experiment-id>/<file-name>   (e.g. fargate/pilot-01/img-0001.jpg)
Output key layout:  <backend>/attempts/<job-id>/<attempt-id>/{thumbnail,resized}.jpg
                    <backend>/results/<job-id>.json          (the commit manifest)
"""

import hashlib
import io
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError
from PIL import Image, ImageOps, UnidentifiedImageError

SCHEMA_VERSION = 1
MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 25_000_000
THUMBNAIL_EDGE = 256
RESIZED_EDGE = 1600
JPEG_QUALITY = 82

# Pillow refuses images above this size before decoding them fully.
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

log = logging.getLogger("worker")

_s3 = None


def s3():
    global _s3
    if _s3 is None:
        _s3 = boto3.client("s3")
    return _s3


class Config:
    def __init__(self):
        self.backend = os.environ["BACKEND"]  # "lambda" or "fargate"
        if self.backend not in ("lambda", "fargate"):
            raise RuntimeError("BACKEND must be 'lambda' or 'fargate'")
        self.input_bucket = os.environ["INPUT_BUCKET"]
        self.output_bucket = os.environ["OUTPUT_BUCKET"]
        self.input_prefix = f"{self.backend}/"


class InvalidImage(Exception):
    """Permanent problem with the input. Recorded as 'rejected', never retried."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def log_event(**fields) -> None:
    fields.setdefault("ts", utc_now())
    log.info(json.dumps(fields, sort_keys=True))


def jpeg_bytes(image: Image.Image, maximum: int) -> bytes:
    copy = image.copy()
    copy.thumbnail((maximum, maximum), Image.Resampling.LANCZOS)
    if copy.mode in ("RGBA", "LA") or (copy.mode == "P" and "transparency" in copy.info):
        copy = copy.convert("RGBA")
        background = Image.new("RGB", copy.size, "white")
        background.paste(copy, mask=copy.getchannel("A"))
        copy = background
    else:
        copy = copy.convert("RGB")
    output = io.BytesIO()
    # No exif= argument, so generated images carry no source metadata.
    copy.save(output, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return output.getvalue()


def load_image(bucket: str, key: str) -> tuple[Image.Image, int]:
    try:
        response = s3().get_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NoSuchKey", "404"):
            raise InvalidImage("source object no longer exists") from exc
        raise
    if response.get("ContentLength", 0) > MAX_BYTES:
        raise InvalidImage("file exceeds 10 MiB")
    data = response["Body"].read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise InvalidImage("file exceeds 10 MiB")
    try:
        image = Image.open(io.BytesIO(data))
        if image.format not in ("JPEG", "PNG"):
            raise InvalidImage("only JPEG and PNG are accepted")
        if image.width * image.height > MAX_PIXELS:
            raise InvalidImage("image exceeds 25 megapixels")
        image.load()
        return ImageOps.exif_transpose(image), len(data)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise InvalidImage("image cannot be decoded") from exc


def commit_manifest(cfg: Config, key: str, manifest: dict) -> bool:
    """Create the manifest only if it does not exist yet. Returns False for a duplicate."""
    try:
        s3().put_object(
            Bucket=cfg.output_bucket,
            Key=key,
            Body=json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8"),
            ContentType="application/json",
            IfNoneMatch="*",
        )
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("PreconditionFailed", "412"):
            return False
        # ConditionalRequestConflict (409) and anything else: let the queue retry.
        raise


def experiment_id_from_key(cfg: Config, key: str) -> str:
    parts = key[len(cfg.input_prefix):].split("/")
    return parts[0] if len(parts) > 1 and parts[0] else "adhoc"


def process_record(cfg: Config, record: dict, received_at: str) -> str:
    """Process one S3 event record. Returns 'succeeded', 'rejected' or 'duplicate'.

    Raises on transient errors so the caller leaves the message for SQS to retry.
    """
    started_wall = utc_now()
    started = time.monotonic()

    bucket = record["s3"]["bucket"]["name"]
    key = unquote_plus(record["s3"]["object"]["key"])
    if bucket != cfg.input_bucket or not key.startswith(cfg.input_prefix):
        raise ValueError(f"unexpected bucket or key for {cfg.backend}: {bucket}/{key}")

    job_id = hashlib.sha256(f"{bucket}/{key}".encode()).hexdigest()[:24]
    attempt_id = uuid.uuid4().hex
    manifest_key = f"{cfg.backend}/results/{job_id}.json"
    base = {
        "schema_version": SCHEMA_VERSION,
        "backend": cfg.backend,
        "experiment_id": experiment_id_from_key(cfg, key),
        "job_id": job_id,
        "attempt_id": attempt_id,
        "input_key": key,
        "uploaded_at": record.get("eventTime"),  # S3 event time, used as t_u
        "received_at": received_at,               # message reached the worker
        "started_at": started_wall,               # t_s
    }

    try:
        image, source_bytes = load_image(bucket, key)
    except InvalidImage as exc:
        manifest = {**base, "status": "rejected", "reason": str(exc),
                    "processing_ms": round((time.monotonic() - started) * 1000, 1),
                    "committed_at": utc_now()}
        committed = commit_manifest(cfg, manifest_key, manifest)
        status = "rejected" if committed else "duplicate"
        log_event(backend=cfg.backend, job=job_id, attempt=attempt_id, status=status, reason=str(exc))
        return status

    thumbnail = jpeg_bytes(image, THUMBNAIL_EDGE)
    resized = jpeg_bytes(image, RESIZED_EDGE)
    attempt_prefix = f"{cfg.backend}/attempts/{job_id}/{attempt_id}/"
    thumbnail_key = attempt_prefix + "thumbnail.jpg"
    resized_key = attempt_prefix + "resized.jpg"
    s3().put_object(Bucket=cfg.output_bucket, Key=thumbnail_key, Body=thumbnail, ContentType="image/jpeg")
    s3().put_object(Bucket=cfg.output_bucket, Key=resized_key, Body=resized, ContentType="image/jpeg")

    with Image.open(io.BytesIO(thumbnail)) as t, Image.open(io.BytesIO(resized)) as r:
        thumb_dims, resized_dims = list(t.size), list(r.size)

    manifest = {
        **base,
        "status": "succeeded",
        "settings": {"thumbnail_edge": THUMBNAIL_EDGE, "resized_edge": RESIZED_EDGE,
                     "jpeg_quality": JPEG_QUALITY},
        "source": {"dimensions": [image.width, image.height], "bytes": source_bytes},
        "thumbnail": {"key": thumbnail_key, "dimensions": thumb_dims, "bytes": len(thumbnail)},
        "resized": {"key": resized_key, "dimensions": resized_dims, "bytes": len(resized)},
        "processing_ms": round((time.monotonic() - started) * 1000, 1),
        "committed_at": utc_now(),  # t_c
    }
    committed = commit_manifest(cfg, manifest_key, manifest)
    status = "succeeded" if committed else "duplicate"
    log_event(backend=cfg.backend, job=job_id, attempt=attempt_id, status=status,
              input_key=key, processing_ms=manifest["processing_ms"])
    return status


def process_message_body(cfg: Config, body: str, received_at: str) -> list[str]:
    """An SQS body holds one S3 notification, which may contain several records."""
    event = json.loads(body)
    if event.get("Event") == "s3:TestEvent":
        log_event(backend=cfg.backend, status="ignored_test_event")
        return []
    return [process_record(cfg, record, received_at) for record in event.get("Records", [])]
