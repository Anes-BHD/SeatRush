"""Publishes outbox rows to Kafka and marks them sent once Kafka has them."""
import asyncio
import json
import logging

from aiokafka import AIOKafkaProducer

from . import config, db, tracing
from .metrics import MESSAGES, OUTBOX_UNSENT
from .runtime import Health, retry, run_worker, sleep_or_stop

logger = logging.getLogger(__name__)
SERVICE = "outbox-relay"


class Relay:
    def __init__(self, pool):
        self.pool = pool
        self.producer = None

    async def close_producer(self):
        producer, self.producer = self.producer, None
        if producer is not None:
            try:
                await asyncio.wait_for(producer.stop(), 5)
            except Exception as exc:
                logger.warning("closing the producer failed: %r", exc)

    async def _send(self, rows):
        if self.producer is None:
            producer = AIOKafkaProducer(
                bootstrap_servers=config.KAFKA_BOOTSTRAP, acks="all", request_timeout_ms=5000)
            try:
                await producer.start()
            except BaseException:
                await producer.stop()
                raise
            self.producer = producer
        acks = []
        for row in rows:
            with tracing.span(f"publish {row['topic']}", row["traceparent"]):
                headers = []
                if traceparent := tracing.current_traceparent():
                    headers.append(("traceparent", traceparent.encode()))
                acks.append(await self.producer.send(
                    row["topic"], row["payload"].encode(), key=row["key"].encode(), headers=headers))
        await asyncio.gather(*acks)

    async def publish_batch(self) -> int:
        """Publish up to one batch. Rows stay unsent unless every send is acknowledged."""
        async with self.pool.acquire() as conn, conn.transaction():
            rows = await conn.fetch(
                "SELECT id, topic, key, payload, traceparent FROM outbox WHERE sent_at IS NULL "
                "ORDER BY id LIMIT $1 FOR UPDATE SKIP LOCKED", config.RELAY_BATCH_SIZE,
            )
            if not rows:
                return 0
            try:
                await asyncio.wait_for(self._send(rows), 10)
            except BaseException:
                await self.close_producer()
                raise
            await conn.execute("UPDATE outbox SET sent_at = now() WHERE id = ANY($1::bigint[])",
                               [row["id"] for row in rows])
        for row in rows:
            logger.info("published", extra={"order_id": json.loads(row["payload"])["order_id"],
                                            "topic": row["topic"]})
        MESSAGES.labels(SERVICE, "published").inc(len(rows))
        return len(rows)


async def report_unsent(pool, stop: asyncio.Event):
    while not stop.is_set():
        try:
            OUTBOX_UNSENT.set(await pool.fetchval("SELECT count(*) FROM outbox WHERE sent_at IS NULL"))
        except Exception as exc:
            logger.warning("could not count unsent events: %r", exc)
        await sleep_or_stop(stop, 2)


async def main(stop: asyncio.Event, health: Health):
    connected, pool = await retry(db.create_pool, stop, "connecting to PostgreSQL", SERVICE)
    if not connected:
        return
    health.ready = True
    relay = Relay(pool)
    unsent_task = asyncio.create_task(report_unsent(pool, stop))
    while not stop.is_set():
        sent, count = await retry(relay.publish_batch, stop, "publishing", SERVICE)
        if sent and count < config.RELAY_BATCH_SIZE:
            await sleep_or_stop(stop, 0.1)
    unsent_task.cancel()
    await relay.close_producer()
    await pool.close()


if __name__ == "__main__":
    run_worker(SERVICE, main)
