"""One JSON object per log line, with the order ID and trace ID when known."""
import json
import logging
import sys
from datetime import datetime, timezone

from opentelemetry import trace

_EXTRAS = ("order_id", "seat_id", "status", "attempt", "count", "queue", "topic")


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "service": self.service,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name in _EXTRAS:
            if hasattr(record, name):
                entry[name] = str(getattr(record, name))
        context = trace.get_current_span().get_span_context()
        if context.is_valid:
            entry["trace_id"] = format(context.trace_id, "032x")
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def setup(service: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    # These report every reconnect attempt in detail; the services log their own retries.
    for noisy in ("aiokafka", "aiormq", "aio_pika"):
        logging.getLogger(noisy).setLevel(logging.CRITICAL)
