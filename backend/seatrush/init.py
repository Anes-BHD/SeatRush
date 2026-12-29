"""One-off setup before the services start: tables, first event, topics and queues."""
import asyncio
import logging
import os
from pathlib import Path

import aio_pika
import asyncpg
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from aiokafka.errors import TopicAlreadyExistsError, for_code

from . import config, log, messages, rabbit, seed
from .runtime import retry

logger = logging.getLogger(__name__)


async def setup_database():
    conn = await asyncpg.connect(config.DATABASE_URL)
    try:
        await conn.execute("SELECT pg_advisory_lock(1)")
        await conn.execute((Path(__file__).parent / "schema.sql").read_text())
        if not await conn.fetchval("SELECT EXISTS (SELECT 1 FROM events)"):
            await seed.create_event(
                conn, "Night Signal, live", "Harbour Hall",
                int(os.getenv("SEED_SEATS", "100")), int(os.getenv("SEED_SALE_STARTS_IN", "30")),
            )
    finally:
        await conn.close()


async def setup_topics():
    admin = AIOKafkaAdminClient(bootstrap_servers=config.KAFKA_BOOTSTRAP)
    try:
        await admin.start()
        response = await admin.create_topics([
            NewTopic(topic, num_partitions=config.KAFKA_PARTITIONS, replication_factor=1)
            for topic in (messages.ORDERS_CREATED, messages.ORDERS_DECIDED)
        ])
        for topic, code, *_ in response.topic_errors:
            if code not in (0, TopicAlreadyExistsError.errno):
                raise for_code(code)(topic)
    finally:
        await admin.close()


async def setup_queues():
    connection = await aio_pika.connect(config.RABBITMQ_URL)
    async with connection:
        await rabbit.declare_topology(await connection.channel())


async def main():
    log.setup("init")
    stop = asyncio.Event()
    for step, what in ((setup_database, "database"), (setup_topics, "topics"), (setup_queues, "queues")):
        await retry(step, stop, f"setting up {what}", "init")
        logger.info("%s ready", what)


if __name__ == "__main__":
    asyncio.run(main())
