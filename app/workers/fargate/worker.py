"""Fargate entry point: long-polling SQS loop -> shared processor.

One image at a time. A message is deleted only after its success or rejection
manifest is committed; on any other error it is left for SQS to redeliver.
On SIGTERM (ECS stopping the task) the worker finishes the current job and exits.
"""

import logging
import os
import signal
import sys

import boto3

from common.processor import Config, log_event, process_message_body, utc_now

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)

CFG = Config()
QUEUE_URL = os.environ["QUEUE_URL"]
VISIBILITY_TIMEOUT = int(os.environ.get("VISIBILITY_TIMEOUT", "300"))

sqs = boto3.client("sqs")
stopping = False


def request_stop(signum, frame):
    global stopping
    stopping = True
    log_event(backend=CFG.backend, status="stop_requested")


def main() -> int:
    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    log_event(backend=CFG.backend, status="worker_started")
    while not stopping:
        response = sqs.receive_message(
            QueueUrl=QUEUE_URL,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=20,
            VisibilityTimeout=VISIBILITY_TIMEOUT,
            MessageSystemAttributeNames=["ApproximateReceiveCount"],
        )
        for message in response.get("Messages", []):
            received_at = utc_now()
            try:
                process_message_body(CFG, message["Body"], received_at)
                sqs.delete_message(QueueUrl=QUEUE_URL, ReceiptHandle=message["ReceiptHandle"])
            except Exception:
                logging.getLogger("worker").exception("job_failed")
                log_event(backend=CFG.backend, status="failed_will_retry",
                          message_id=message["MessageId"],
                          receive_count=message.get("Attributes", {}).get("ApproximateReceiveCount"))
    log_event(backend=CFG.backend, status="worker_stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
