"""Small S3 -> SQS -> ECS Fargate image worker for a classroom demo."""

import hashlib
import io
import json
import logging
import os
import uuid
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError
from PIL import Image, ImageOps, UnidentifiedImageError


logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger(__name__)

INPUT_BUCKET = os.environ["INPUT_BUCKET"]
OUTPUT_BUCKET = os.environ["OUTPUT_BUCKET"]
QUEUE_URL = os.environ["QUEUE_URL"]
INPUT_PREFIX = "incoming/"
MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 25_000_000

s3 = boto3.client("s3")
sqs = boto3.client("sqs")


class InvalidImage(Exception):
    pass


def jpeg_bytes(image: Image.Image, maximum: int) -> bytes:
    copy = image.copy()
    copy.thumbnail((maximum, maximum), Image.Resampling.LANCZOS)
    if copy.mode == "RGBA":
        background = Image.new("RGB", copy.size, "white")
        background.paste(copy, mask=copy.getchannel("A"))
        copy = background
    else:
        copy = copy.convert("RGB")
    output = io.BytesIO()
    copy.save(output, format="JPEG", quality=82, optimize=True)
    return output.getvalue()


def load_image(bucket: str, key: str) -> Image.Image:
    response = s3.get_object(Bucket=bucket, Key=key)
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
        return ImageOps.exif_transpose(image)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidImage("image cannot be decoded") from exc


def commit_manifest(key: str, manifest: dict) -> bool:
    try:
        s3.put_object(
            Bucket=OUTPUT_BUCKET,
            Key=key,
            Body=json.dumps(manifest, sort_keys=True).encode("utf-8"),
            ContentType="application/json",
            IfNoneMatch="*",
        )
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("PreconditionFailed", "412"):
            log.info(json.dumps({"job": manifest["job_id"], "status": "already_committed"}))
            return False
        raise


def process_record(record: dict) -> None:
    bucket = record["s3"]["bucket"]["name"]
    key = unquote_plus(record["s3"]["object"]["key"])
    if bucket != INPUT_BUCKET or not key.startswith(INPUT_PREFIX):
        raise ValueError("unexpected S3 bucket or key")

    job_id = hashlib.sha256(f"{bucket}/{key}".encode()).hexdigest()[:24]
    manifest_key = f"results/{job_id}.json"

    try:
        image = load_image(bucket, key)
    except InvalidImage as exc:
        committed = commit_manifest(manifest_key, {
            "job_id": job_id, "input_key": key, "status": "rejected", "reason": str(exc)
        })
        if committed:
            log.info(json.dumps({"job": job_id, "status": "rejected", "reason": str(exc)}))
        return

    attempt_id = uuid.uuid4().hex
    attempt_prefix = f"attempts/{job_id}/{attempt_id}/"
    thumbnail = jpeg_bytes(image, 256)
    resized = jpeg_bytes(image, 1600)
    thumbnail_key = attempt_prefix + "thumbnail.jpg"
    resized_key = attempt_prefix + "resized.jpg"
    s3.put_object(Bucket=OUTPUT_BUCKET, Key=thumbnail_key, Body=thumbnail, ContentType="image/jpeg")
    s3.put_object(Bucket=OUTPUT_BUCKET, Key=resized_key, Body=resized, ContentType="image/jpeg")
    committed = commit_manifest(manifest_key, {
        "job_id": job_id,
        "input_key": key,
        "attempt_id": attempt_id,
        "status": "succeeded",
        "source_dimensions": [image.width, image.height],
        "thumbnail_key": thumbnail_key,
        "resized_key": resized_key,
    })
    if committed:
        log.info(json.dumps({"job": job_id, "status": "succeeded", "input_key": key}))


def process_message(body: str) -> None:
    event = json.loads(body)
    for record in event.get("Records", []):
        process_record(record)


def main() -> int:
    log.info(json.dumps({"status": "worker_started"}))
    while True:
        response = sqs.receive_message(
            QueueUrl=QUEUE_URL,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=20,
            VisibilityTimeout=300,
        )
        for message in response.get("Messages", []):
            try:
                process_message(message["Body"])
                sqs.delete_message(QueueUrl=QUEUE_URL, ReceiptHandle=message["ReceiptHandle"])
            except Exception:
                log.exception("job_failed; SQS will retry after visibility timeout")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
