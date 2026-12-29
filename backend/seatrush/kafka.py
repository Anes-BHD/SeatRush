import asyncio
import json
import logging

from aiokafka import AIOKafkaConsumer, TopicPartition

from . import config
from .metrics import KAFKA_LAG, MESSAGE_SECONDS
from .runtime import Health, retry, sleep_or_stop

logger = logging.getLogger(__name__)


async def _report_lag(consumer: AIOKafkaConsumer, group: str, stop: asyncio.Event):
    while not stop.is_set():
        try:
            assigned = list(consumer.assignment())
            ends = await asyncio.wait_for(consumer.end_offsets(assigned), 3) if assigned else {}
            KAFKA_LAG.clear()
            for tp, end in ends.items():
                lag = max(end - await consumer.position(tp), 0)
                KAFKA_LAG.labels(group, tp.topic, tp.partition).set(lag)
        except Exception as exc:
            logger.debug("lag not available: %r", exc)
        await sleep_or_stop(stop, 2)


async def consume(topics: list[str], group: str, handle, stop: asyncio.Event, health: Health):
    """Call handle(message_dict, traceparent) for every message.

    Offsets are committed only after handle has returned, so a crash means the
    message is delivered again. Partitions run side by side, in order within each.
    """

    async def start():
        consumer = AIOKafkaConsumer(
            *topics,
            bootstrap_servers=config.KAFKA_BOOTSTRAP,
            group_id=group,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
            # A handler may wait a long time for RabbitMQ to come back.
            max_poll_interval_ms=15 * 60 * 1000,
        )
        try:
            await consumer.start()
        except BaseException:
            await consumer.stop()
            raise
        return consumer

    started, consumer = await retry(start, stop, "connecting to Kafka", group)
    if not started:
        return
    health.ready = True
    lag_task = asyncio.create_task(_report_lag(consumer, group, stop))

    async def process(tp: TopicPartition, records):
        next_offset = None
        for record in records:
            if stop.is_set() or tp not in consumer.assignment():
                break
            try:
                message = json.loads(record.value)
                traceparent = dict(record.headers or []).get("traceparent")
            except ValueError:
                logger.error("skipping unreadable message at %s:%s", tp, record.offset)
            else:
                with MESSAGE_SECONDS.labels(group).time():
                    done, _ = await retry(lambda: handle(message, traceparent), stop, "handling a message", group)
                if not done:
                    break
            next_offset = record.offset + 1
        if next_offset is not None:
            try:
                await consumer.commit({tp: next_offset})
            except Exception as exc:
                # Another pod may own the partition now; it will see these again.
                logger.warning("offset commit failed: %r", exc)

    try:
        while not stop.is_set():
            try:
                batches = await consumer.getmany(timeout_ms=500, max_records=100)
            except Exception as exc:
                logger.warning("fetch failed: %r", exc)
                await sleep_or_stop(stop, 1)
                continue
            await asyncio.gather(*(process(tp, records) for tp, records in batches.items()))
    finally:
        health.ready = False
        lag_task.cancel()
        try:
            await asyncio.wait_for(consumer.stop(), 10)
        except Exception as exc:
            logger.warning("closing the consumer failed: %r", exc)
