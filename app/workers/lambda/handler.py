"""Lambda entry point: SQS event source mapping -> shared processor.

Enable "Report batch item failures" on the event source mapping. Only the
messages listed in batchItemFailures go back to the queue; the rest are deleted.
"""

import logging

from common.processor import Config, log_event, process_message_body, utc_now

logging.getLogger().setLevel(logging.INFO)
logging.getLogger("worker").setLevel(logging.INFO)

CFG = Config()


def handler(event, context):
    received_at = utc_now()
    failures = []
    for message in event.get("Records", []):
        try:
            process_message_body(CFG, message["body"], received_at)
        except Exception:
            logging.getLogger("worker").exception("job_failed")
            log_event(backend=CFG.backend, status="failed_will_retry",
                      message_id=message["messageId"],
                      receive_count=message.get("attributes", {}).get("ApproximateReceiveCount"))
            failures.append({"itemIdentifier": message["messageId"]})
    return {"batchItemFailures": failures}
