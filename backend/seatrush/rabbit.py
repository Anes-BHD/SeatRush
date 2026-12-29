"""Queue layout and publishing.

tickets.generate --(job failed)--> tickets.retry.<delay> --(delay over)--> tickets.generate
tickets.generate --(last retry failed)--> tickets.dead
"""
import asyncio
import json

import aio_pika

from . import config

GENERATE = "tickets.generate"
DEAD = "tickets.dead"


def retry_delays() -> list[int]:
    return [config.TICKET_RETRY_BASE_SECONDS * 2**n for n in range(config.TICKET_MAX_RETRIES)]


def retry_queue(delay: int) -> str:
    return f"tickets.retry.{delay}s"


async def declare_topology(channel) -> aio_pika.abc.AbstractQueue:
    await channel.declare_queue(DEAD, durable=True, arguments={"x-queue-type": "quorum"})
    generate = await channel.declare_queue(
        GENERATE,
        durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-dead-letter-exchange": "",
            "x-dead-letter-routing-key": DEAD,
        },
    )
    for delay in retry_delays():
        await channel.declare_queue(
            retry_queue(delay),
            durable=True,
            arguments={
                "x-message-ttl": delay * 1000,
                "x-dead-letter-exchange": "",
                "x-dead-letter-routing-key": GENERATE,
            },
        )
    return generate


async def publish(channel, queue: str, body: dict | bytes, headers: dict) -> None:
    """Return only once RabbitMQ has confirmed it holds the message."""
    await channel.default_exchange.publish(
        aio_pika.Message(
            body if isinstance(body, bytes) else json.dumps(body).encode(),
            headers=headers,
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        ),
        routing_key=queue,
        mandatory=True,
        timeout=5,
    )


class Publisher:
    """Connects on first use and reconnects after any failure."""

    def __init__(self):
        self._connection = None
        self._channel = None
        self._lock = asyncio.Lock()

    async def publish(self, queue: str, body: dict, headers: dict) -> None:
        try:
            async with self._lock:
                if self._channel is None or self._channel.is_closed:
                    await self.close()
                    self._connection = await aio_pika.connect(config.RABBITMQ_URL, timeout=5)
                    channel = await self._connection.channel(publisher_confirms=True, on_return_raises=True)
                    await declare_topology(channel)
                    self._channel = channel
            await publish(self._channel, queue, body, headers)
        except Exception:
            await self.close()
            raise

    async def close(self) -> None:
        connection, self._connection, self._channel = self._connection, None, None
        if connection is not None:
            try:
                await asyncio.wait_for(connection.close(), 5)
            except Exception:
                pass
