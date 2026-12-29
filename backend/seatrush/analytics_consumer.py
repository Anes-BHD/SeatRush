"""Counts orders and decisions per event per second, each message once."""
import asyncio
import logging
from datetime import datetime

from . import db, kafka, messages, tracing
from .metrics import MESSAGES
from .runtime import Health, retry, run_worker

logger = logging.getLogger(__name__)
SERVICE = "analytics-consumer"
COLUMNS = {"pending": "orders", "confirmed": "confirmed", "rejected": "rejected"}


async def count(conn, message: dict) -> bool:
    """Add one message to the totals. Returns False if it was counted before."""
    column = COLUMNS[message["status"]]
    second = datetime.fromisoformat(message["occurred_at"]).replace(microsecond=0)
    async with conn.transaction():
        new = await conn.fetchval(
            "INSERT INTO processed_events (event_id) VALUES ($1) ON CONFLICT DO NOTHING RETURNING event_id",
            message["message_id"])
        if new is None:
            return False
        # column comes from COLUMNS above, never from the message text.
        await conn.execute(
            f"INSERT INTO sales_stats (event_id, second, {column}) VALUES ($1, $2, 1) "
            f"ON CONFLICT (event_id, second) DO UPDATE SET {column} = sales_stats.{column} + 1",
            message["event_id"], second)
    return True


async def main(stop: asyncio.Event, health: Health):
    connected, pool = await retry(db.create_pool, stop, "connecting to PostgreSQL", SERVICE)
    if not connected:
        return

    async def handle(message: dict, traceparent):
        with tracing.span("count order event", traceparent):
            async with pool.acquire() as conn:
                counted = await count(conn, message)
            MESSAGES.labels(SERVICE, "counted" if counted else "duplicate").inc()
            logger.info("event counted" if counted else "duplicate ignored",
                        extra={"order_id": message["order_id"], "status": message["status"]})

    await kafka.consume([messages.ORDERS_CREATED, messages.ORDERS_DECIDED], SERVICE, handle, stop, health)
    await pool.close()


if __name__ == "__main__":
    run_worker(SERVICE, main)
