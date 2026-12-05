"""Local tests with moto (no AWS account needed).

Run from the workers/ folder:
    pip install -r requirements.txt "moto[s3,sqs]==5.2.4" pytest
    python -m pytest -q tests
"""

import importlib.util
import io
import json
import os
import sys

import boto3
import pytest
from moto import mock_aws
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

IN, OUT = "test-input", "test-output"


def png_bytes(w, h, mode="RGBA"):
    buf = io.BytesIO()
    Image.new(mode, (w, h), (10, 120, 200, 128) if mode == "RGBA" else (10, 120, 200)).save(buf, "PNG")
    return buf.getvalue()


def s3_event(key):
    return json.dumps({"Records": [{"eventTime": "2026-10-26T00:00:00.000Z",
                                    "s3": {"bucket": {"name": IN}, "object": {"key": key}}}]})


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-2")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("INPUT_BUCKET", IN)
    monkeypatch.setenv("OUTPUT_BUCKET", OUT)
    with mock_aws():
        s3 = boto3.client("s3")
        cfg = {"LocationConstraint": "ap-southeast-2"}
        s3.create_bucket(Bucket=IN, CreateBucketConfiguration=cfg)
        s3.create_bucket(Bucket=OUT, CreateBucketConfiguration=cfg)
        import common.processor as p
        p._s3 = None
        yield s3, p


def manifests(s3, backend):
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket=OUT, Prefix=f"{backend}/results/").get("Contents", [])]
    return [json.loads(s3.get_object(Bucket=OUT, Key=k)["Body"].read()) for k in keys]


def test_lambda_success_duplicate_and_reject(env, monkeypatch):
    s3, p = env
    monkeypatch.setenv("BACKEND", "lambda")
    s3.put_object(Bucket=IN, Key="lambda/pilot/a+b.png", Body=png_bytes(4000, 2000))
    s3.put_object(Bucket=IN, Key="lambda/pilot/bad.png", Body=b"not an image")
    # "lambda" is a Python keyword, so load the handler file by path.
    path = os.path.join(os.path.dirname(__file__), "..", "lambda", "handler.py")
    spec = importlib.util.spec_from_file_location("lambda_handler", path)
    h = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(h)
    event = {"Records": [
        {"messageId": "1", "body": s3_event("lambda/pilot/a%2Bb.png")},
        {"messageId": "2", "body": s3_event("lambda/pilot/a%2Bb.png")},  # duplicate delivery
        {"messageId": "3", "body": s3_event("lambda/pilot/bad.png")},
        {"messageId": "4", "body": s3_event("fargate/pilot/x.png")},     # wrong prefix -> retry
        {"messageId": "5", "body": json.dumps({"Event": "s3:TestEvent"})},
    ]}
    result = h.handler(event, None)
    assert result == {"batchItemFailures": [{"itemIdentifier": "4"}]}
    ms = {m["status"]: m for m in manifests(s3, "lambda")}
    assert set(ms) == {"succeeded", "rejected"}
    ok = ms["succeeded"]
    assert ok["experiment_id"] == "pilot" and ok["input_key"] == "lambda/pilot/a+b.png"
    assert ok["source"]["dimensions"] == [4000, 2000]
    assert ok["thumbnail"]["dimensions"] == [256, 128]
    assert ok["resized"]["dimensions"] == [1600, 800]
    for part in ("thumbnail", "resized"):
        img = Image.open(io.BytesIO(s3.get_object(Bucket=OUT, Key=ok[part]["key"])["Body"].read()))
        assert img.format == "JPEG" and img.mode == "RGB"
    assert ms["rejected"]["reason"] == "image cannot be decoded"


def test_fargate_rejects_oversized(env, monkeypatch):
    s3, p = env
    monkeypatch.setenv("BACKEND", "fargate")
    s3.put_object(Bucket=IN, Key="fargate/big.png", Body=png_bytes(6000, 5000, "RGB"))
    cfg = p.Config()
    assert p.process_message_body(cfg, s3_event("fargate/big.png"), p.utc_now()) == ["rejected"]
    (m,) = manifests(s3, "fargate")
    assert m["reason"] == "image exceeds 25 megapixels" and m["experiment_id"] == "adhoc"
