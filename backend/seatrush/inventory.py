"""Gives each seat to at most one order and queues the ticket job for the winner."""
import asyncio
import logging
import uuid
from datetime import datetime, timezone

from . import db, kafka, messages, rabbit, tracing
from .metrics import MESSAGES
from .runtime import Health, retry, run_worker

logger = logging.getLogger(__name__)
SERVICE = "inventory"


async def decide(conn, order_id: uuid.UUID) -> tuple[str, bool] | None:
    """Confirm or reject a pending order. Returns (status, needs_ticket_job).

    Safe to repeat: a decided order is left alone.
    """
    async with conn.transaction():
        order = await conn.fetchrow(
            "SELECT o.status, o.seat_id, s.event_id, "
            "       EXISTS (SELECT 1 FROM tickets t WHERE t.order_id = o.id) AS has_ticket "
            "FROM orders o JOIN seats s ON s.id = o.seat_id WHERE o.id = $1 FOR UPDATE OF o", order_id,
        )
        if order is None:
            return None
        status = order["status"]
        if status == "pending":
            # Only one transaction can move a seat from free to taken.
            won = await conn.fetchval(
                "UPDATE seats SET order_id = $1 WHERE id = $2 AND order_id IS NULL RETURNING id",
                order_id, order["seat_id"],
            )
            status = "confirmed" if won else "rejected"
            await conn.execute("UPDATE orders SET status = $2, decided_at = now() WHERE id = $1",
                               order_id, status)
            await messages.add_to_outbox(conn, messages.ORDERS_DECIDED, messages.order_message(
                order_id, order["seat_id"], order["event_id"], status, datetime.now(timezone.utc)))
            MESSAGES.labels(SERVICE, status).inc()
            logger.info("order decided", extra={"order_id": order_id, "status": status})
    return status, status == "confirmed" and not order["has_ticket"]


async def main(stop: asyncio.Event, health: Health):
    connected, pool = await retry(db.create_pool, stop, "connecting to PostgreSQL", SERVICE)
    if not connected:
        return
    publisher = rabbit.Publisher()

    async def handle(message: dict, traceparent):
        order_id = uuid.UUID(message["order_id"])
        with tracing.span("decide order", traceparent):
            async with pool.acquire() as conn:
                decision = await decide(conn, order_id)
            if decision is None:
                logger.error("event for an unknown order", extra={"order_id": order_id})
                return
            if decision[1]:
                headers = {}
                if current := tracing.current_traceparent():
                    headers["traceparent"] = current
                # Raises until RabbitMQ has the job, so the offset is not committed before that.
                await publisher.publish(rabbit.GENERATE, {"order_id": str(order_id)}, headers)
                logger.info("ticket job queued", extra={"order_id": order_id})

    await kafka.consume([messages.ORDERS_CREATED], SERVICE, handle, stop, health)
    await publisher.close()
    await pool.close()


if __name__ == "__main__":
    run_worker(SERVICE, main)
