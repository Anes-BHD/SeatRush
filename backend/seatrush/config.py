"""Settings, all read from the environment."""
import os


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, default))


DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://seatrush:seatrush-dev@localhost:5432/seatrush")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:9092")
RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://seatrush:seatrush-dev@localhost:5672/")

DB_POOL_SIZE = _int("DB_POOL_SIZE", 5)
HTTP_PORT = _int("HTTP_PORT", 8000)
OPS_PORT = _int("OPS_PORT", 9000)

KAFKA_PARTITIONS = 6
RELAY_BATCH_SIZE = _int("RELAY_BATCH_SIZE", 200)
TICKET_PREFETCH = _int("TICKET_PREFETCH", 4)
TICKET_MAX_RETRIES = _int("TICKET_MAX_RETRIES", 5)
TICKET_RETRY_BASE_SECONDS = _int("TICKET_RETRY_BASE_SECONDS", 1)
