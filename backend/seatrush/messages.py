"""Kafka message formats and the outbox they are written to."""
import json
import uuid
from datetime import datetime

from .tracing import current_traceparent

ORDERS_CREATED = "orders.created"
ORDERS_DECIDED = "orders.decided"


def order_message(order_id, seat_id: int, event_id: int, status: str, occurred_at: datetime) -> dict:
    return {
        # Fixed when the outbox row is written, so a resend carries the same ID.
        "message_id": str(uuid.uuid4()),
        "order_id": str(order_id),
        "seat_id": seat_id,
        "event_id": event_id,
        "status": status,
        "occurred_at": occurred_at.isoformat(),
    }


async def add_to_outbox(conn, topic: str, message: dict) -> None:
    """Call inside the transaction that changes the order."""
    await conn.execute(
        "INSERT INTO outbox (topic, key, payload, traceparent) VALUES ($1, $2, $3, $4)",
        topic, str(message["seat_id"]), json.dumps(message), current_traceparent(),
    )
