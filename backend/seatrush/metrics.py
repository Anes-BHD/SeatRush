from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS = Counter("seatrush_http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_SECONDS = Histogram("seatrush_http_request_seconds", "HTTP request latency", ["method", "route"])
MESSAGES = Counter("seatrush_messages_total", "Messages handled", ["service", "outcome"])
MESSAGE_SECONDS = Histogram("seatrush_message_seconds", "Time to handle one message", ["service"])
ERRORS = Counter("seatrush_errors_total", "Errors that led to a retry", ["service"])
OUTBOX_UNSENT = Gauge("seatrush_outbox_unsent", "Outbox events not yet published")
KAFKA_LAG = Gauge("seatrush_kafka_lag", "Messages behind the end of the partition", ["group", "topic", "partition"])
QUEUE_LENGTH = Gauge("seatrush_rabbitmq_queue_messages", "Messages waiting in a queue", ["queue"])
