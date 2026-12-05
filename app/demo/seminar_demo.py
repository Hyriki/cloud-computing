#!/usr/bin/env python3
"""Seminar demo driver: burst uploads, Fargate vs Lambda race, poison test, live report.

Run in AWS CloudShell (ap-southeast-2):
    pip install --user pillow          # once per CloudShell session
    python3 seminar_demo.py burst --backend fargate --count 150
    python3 seminar_demo.py race --count 100
    python3 seminar_demo.py poison --backend fargate
    python3 seminar_demo.py report <run-id>            # add --watch to refresh until done
    python3 seminar_demo.py warm on|off                # keep 1 Fargate task ready, or back to zero

Every upload goes to <backend>/<run-id>/img-NNNN.jpg in the input bucket. The S3 event
lands in that backend's SQS queue; the worker writes <backend>/results/<job-id>.json.
The job id is sha256("<bucket>/<key>")[:24], the same formula as common/processor.py,
so the report can find every manifest without listing the bucket.
"""

import argparse
import hashlib
import io
import json
import random
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

REGION = "ap-southeast-2"
INPUT_BUCKET = "cloudproj-input-hk261"
OUTPUT_BUCKET = "cloudproj-output-hk261"
BACKENDS = ("fargate", "lambda")
UPLOAD_THREADS = 16
DISTINCT_IMAGES = 12  # generated once, then reused under different keys

s3 = boto3.client("s3", region_name=REGION)


# ---------- images ----------

def make_images(n: int) -> list[bytes]:
    """Synthetic 'photos' (2400x1600 JPEG, ~0.5-1 MB) so each job does real resize work."""
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:
        sys.exit("Pillow is missing. Run:  pip install --user pillow")
    out = []
    rng = random.Random(42)
    for i in range(n):
        w, h = 2400, 1600
        top = tuple(rng.randint(0, 255) for _ in range(3))
        bottom = tuple(rng.randint(0, 255) for _ in range(3))
        img = Image.new("RGB", (w, h))
        draw = ImageDraw.Draw(img)
        for y in range(h):
            t = y / h
            draw.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
        for _ in range(60):
            x, y, r = rng.randint(0, w), rng.randint(0, h), rng.randint(20, 220)
            draw.ellipse([x - r, y - r, x + r, y + r],
                         fill=tuple(rng.randint(0, 255) for _ in range(3)))
        img = img.filter(ImageFilter.GaussianBlur(2))
        noise = Image.effect_noise((w, h), 40).convert("RGB")
        img = Image.blend(img, noise, 0.15)
        ImageDraw.Draw(img).text((60, 60), f"seminar demo #{i + 1}", fill=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        out.append(buf.getvalue())
    return out


def new_run_id(tag: str) -> str:
    return f"{tag}-{datetime.now(timezone.utc).strftime('%m%d-%H%M%S')}"


def job_id(key: str) -> str:
    return hashlib.sha256(f"{INPUT_BUCKET}/{key}".encode()).hexdigest()[:24]


def upload_all(keys: list[str], bodies: list[bytes]) -> None:
    started = time.time()
    done = 0

    def put(item):
        key, body = item
        s3.put_object(Bucket=INPUT_BUCKET, Key=key, Body=body, ContentType="image/jpeg")

    with ThreadPoolExecutor(UPLOAD_THREADS) as pool:
        for _ in pool.map(put, zip(keys, bodies)):
            done += 1
            if done % 25 == 0 or done == len(keys):
                print(f"  uploaded {done}/{len(keys)}  ({time.time() - started:.1f}s)")


def save_run(run_id: str, keys: list[str]) -> None:
    with open(f"run-{run_id}.json", "w") as f:
        json.dump({"run_id": run_id, "keys": keys}, f)


def load_run(run_id: str) -> list[str]:
    try:
        with open(f"run-{run_id}.json") as f:
            return json.load(f)["keys"]
    except FileNotFoundError:
        sys.exit(f"run-{run_id}.json not found. Run report from the same folder as the upload.")


# ---------- commands ----------

def cmd_burst(args):
    run_id = new_run_id("burst")
    print(f"Generating {DISTINCT_IMAGES} test images...")
    imgs = make_images(DISTINCT_IMAGES)
    keys = [f"{args.backend}/{run_id}/img-{i:04d}.jpg" for i in range(args.count)]
    print(f"Uploading {args.count} images to {args.backend}/ (run {run_id})")
    upload_all(keys, [imgs[i % len(imgs)] for i in range(args.count)])
    save_run(run_id, keys)
    print(f"\nWatch the dashboard, then:  python3 seminar_demo.py report {run_id} --watch")


def cmd_race(args):
    run_id = new_run_id("race")
    print(f"Generating {DISTINCT_IMAGES} test images...")
    imgs = make_images(DISTINCT_IMAGES)
    keys, bodies = [], []
    for i in range(args.count):  # interleave so neither backend gets a head start
        for b in BACKENDS:
            keys.append(f"{b}/{run_id}/img-{i:04d}.jpg")
            bodies.append(imgs[i % len(imgs)])
    print(f"Uploading {args.count} images to EACH backend (run {run_id})")
    upload_all(keys, bodies)
    save_run(run_id, keys)
    print(f"\nWatch the dashboard, then:  python3 seminar_demo.py report {run_id} --watch")


def cmd_poison(args):
    run_id = new_run_id("poison")
    key = f"{args.backend}/{run_id}/not-really-a-photo.jpg"
    s3.put_object(Bucket=INPUT_BUCKET, Key=key, Body=b"this is plain text pretending to be a JPEG",
                  ContentType="image/jpeg")
    save_run(run_id, [key])
    print(f"Uploaded a fake JPEG to {key}")
    print(f"Expect status 'rejected':  python3 seminar_demo.py report {run_id} --watch")


def parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def fetch_manifest(key):
    b = key.split("/", 1)[0]
    try:
        obj = s3.get_object(Bucket=OUTPUT_BUCKET, Key=f"{b}/results/{job_id(key)}.json")
        return json.loads(obj["Body"].read())
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NoSuchKey", "404", "AccessDenied"):
            return None
        raise


def pct(values, p):
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p / 100 * (len(values) - 1))))]


def summarize(keys):
    with ThreadPoolExecutor(32) as pool:
        manifests = list(pool.map(fetch_manifest, keys))
    rows = {}
    for key, m in zip(keys, manifests):
        b = key.split("/", 1)[0]
        r = rows.setdefault(b, {"total": 0, "succeeded": 0, "rejected": 0, "lat": [], "proc": [],
                                "first_up": None, "last_commit": None})
        r["total"] += 1
        if not m:
            continue
        r[m["status"]] = r.get(m["status"], 0) + 1
        up, done = parse_ts(m.get("uploaded_at")), parse_ts(m.get("committed_at"))
        if up and done:
            r["lat"].append((done - up).total_seconds())
            r["first_up"] = min(filter(None, [r["first_up"], up]))
            r["last_commit"] = max(filter(None, [r["last_commit"], done]))
        if m.get("processing_ms") is not None:
            r["proc"].append(m["processing_ms"])
        if m["status"] == "rejected":
            r["reason"] = m.get("reason")
    return rows


def print_report(rows):
    print(f"\n{'backend':8} {'done':>9} {'rejected':>8} {'makespan':>9} {'p50 e2e':>8} {'p95 e2e':>8} {'avg work':>9}")
    for b in BACKENDS:
        if b not in rows:
            continue
        r = rows[b]
        finished = r["succeeded"] + r["rejected"]
        span = (r["last_commit"] - r["first_up"]).total_seconds() if r["first_up"] else None
        f = lambda v, unit="s": f"{v:.1f}{unit}" if v is not None else "-"
        print(f"{b:8} {finished:>4}/{r['total']:<4} {r['rejected']:>8} {f(span):>9} "
              f"{f(pct(r['lat'], 50)):>8} {f(pct(r['lat'], 95)):>8} "
              f"{f(statistics.mean(r['proc']) if r['proc'] else None, 'ms'):>9}")
        if r.get("reason"):
            print(f"         rejected because: {r['reason']}")
    print("\nmakespan = first upload -> last result committed;  e2e = per-image upload -> result;"
          "  work = time inside the worker")


def cmd_report(args):
    keys = load_run(args.run_id)
    while True:
        rows = summarize(keys)
        print_report(rows)
        pending = sum(r["total"] - r["succeeded"] - r["rejected"] for r in rows.values())
        if not args.watch or pending == 0:
            break
        print(f"... {pending} still in progress, refreshing in 10s (Ctrl+C to stop)")
        time.sleep(10)


def cmd_warm(args):
    """Keep 1 Fargate task always on (warm) or let it scale to zero again (cold)."""
    aas = boto3.client("application-autoscaling", region_name=REGION)
    minimum = 1 if args.state == "on" else 0
    aas.register_scalable_target(ServiceNamespace="ecs", ResourceId="service/cloudproj/fargate-worker",
                                 ScalableDimension="ecs:service:DesiredCount",
                                 MinCapacity=minimum, MaxCapacity=5)
    if minimum:
        print("Fargate minimum = 1. A task is starting; wait ~2 min until the dashboard shows 1 running.")
        print("Remember: 'python3 seminar_demo.py warm off' afterwards, or it keeps costing ~$0.80/day.")
    else:
        print("Fargate minimum = 0. The service scales to zero after ~3 quiet minutes.")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("warm", help="on = keep 1 Fargate task running, off = back to scale-to-zero")
    w.add_argument("state", choices=("on", "off"))
    w.set_defaults(func=cmd_warm)
    b = sub.add_parser("burst", help="upload many images to one backend")
    b.add_argument("--backend", choices=BACKENDS, default="fargate")
    b.add_argument("--count", type=int, default=150)
    b.set_defaults(func=cmd_burst)
    r = sub.add_parser("race", help="upload the same images to both backends at once")
    r.add_argument("--count", type=int, default=100, help="images per backend")
    r.set_defaults(func=cmd_race)
    z = sub.add_parser("poison", help="upload a fake JPEG to show validation")
    z.add_argument("--backend", choices=BACKENDS, default="fargate")
    z.set_defaults(func=cmd_poison)
    rep = sub.add_parser("report", help="results for a run")
    rep.add_argument("run_id")
    rep.add_argument("--watch", action="store_true", help="refresh until every image is done")
    rep.set_defaults(func=cmd_report)
    args = p.parse_args()
    if getattr(args, "count", 1) < 1 or getattr(args, "count", 1) > 500:
        sys.exit("--count must be between 1 and 500")
    args.func(args)


if __name__ == "__main__":
    main()
