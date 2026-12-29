"""Turns ticket jobs into stored PDFs."""
import asyncio
import json
import logging
import uuid

import aio_pika

from . import config, db, rabbit, tickets_pdf, tracing
from .metrics import ERRORS, MESSAGE_SECONDS, MESSAGES, QUEUE_LENGTH
from .runtime import Health, retry, run_worker, sleep_or_stop

logger = logging.getLogger(__name__)
SERVICE = "ticket-worker"


async def create_ticket(pool, order_id: uuid.UUID) -> None:
    """Store exactly one ticket for a confirmed order. Safe to repeat."""
    order = await pool.fetchrow(
        "SELECT o.status, o.buyer_name, s.label, e.name, e.venue FROM orders o "
        "JOIN seats s ON s.id = o.seat_id JOIN events e ON e.id = s.event_id WHERE o.id = $1", order_id,
    )
    if order is None:
        raise LookupError(f"order {order_id} does not exist")
    if order["status"] != "confirmed":
        return  # already has its ticket, or never earned one
    pdf = await asyncio.to_thread(
        tickets_pdf.render, order["name"], order["venue"], order["label"], order["buyer_name"], str(order_id))
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("INSERT INTO tickets (order_id, pdf) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                           order_id, pdf)
        await conn.execute("UPDATE orders SET status = 'ticket_ready' WHERE id = $1 AND status = 'confirmed'",
                           order_id)
    logger.info("ticket ready", extra={"order_id": order_id})


async def handle(message: aio_pika.abc.AbstractIncomingMessage, pool, channel) -> None:
    headers = dict(message.headers or {})
    attempt = int(headers.get("x-attempt", 0))
    with tracing.span("create ticket", headers.get("traceparent")):
        order_id = None
        try:
            order_id = json.loads(message.body)["order_id"]
            with MESSAGE_SECONDS.labels(SERVICE).time():
                await create_ticket(pool, uuid.UUID(order_id))
        except Exception as exc:
            ERRORS.labels(SERVICE).inc()
            delays = rabbit.retry_delays()
            extra = {"order_id": order_id, "attempt": attempt + 1}
            if attempt < len(delays):
                logger.warning("ticket failed, retrying in %ss: %r", delays[attempt], exc, extra=extra)
                # If this publish fails the job stays unacknowledged and is delivered again.
                await rabbit.publish(channel, rabbit.retry_queue(delays[attempt]), message.body,
                                     {**headers, "x-attempt": attempt + 1})
                await message.ack()
                MESSAGES.labels(SERVICE, "retried").inc()
            else:
                logger.error("ticket failed, moved to %s: %r", rabbit.DEAD, exc, extra=extra)
                await message.reject(requeue=False)
                MESSAGES.labels(SERVICE, "dead").inc()
        else:
            await message.ack()
            MESSAGES.labels(SERVICE, "done").inc()


async def report_queues(connection, stop: asyncio.Event):
    while not stop.is_set():
        try:
            async with connection.channel() as channel:
                for name in (rabbit.GENERATE, rabbit.DEAD):
                    queue = await channel.declare_queue(name, passive=True)
                    QUEUE_LENGTH.labels(name).set(queue.declaration_result.message_count)
        except Exception as exc:
            logger.debug("queue length not available: %r", exc)
        await sleep_or_stop(stop, 2)


async def main(stop: asyncio.Event, health: Health):
    connected, pool = await retry(db.create_pool, stop, "connecting to PostgreSQL", SERVICE)
    if not connected:
        return
    connected, connection = await retry(
        lambda: aio_pika.connect_robust(config.RABBITMQ_URL), stop, "connecting to RabbitMQ", SERVICE)
    if not connected:
        return

    channel = await connection.channel(publisher_confirms=True)
    await channel.set_qos(prefetch_count=config.TICKET_PREFETCH)
    queue = await rabbit.declare_topology(channel)
    in_hand: set[asyncio.Task] = set()

    async def on_message(message):
        task = asyncio.current_task()
        in_hand.add(task)
        try:
            await handle(message, pool, channel)
        except Exception as exc:
            logger.warning("job left for redelivery: %r", exc)
            await sleep_or_stop(stop, 1)
            try:
                await message.nack(requeue=True)
            except Exception:
                pass  # the channel is gone, so RabbitMQ requeues it anyway
        finally:
            in_hand.discard(task)

    consumer_tag = await queue.consume(on_message)
    health.ready = True
    queue_task = asyncio.create_task(report_queues(connection, stop))
    await stop.wait()

    # Stop taking jobs, finish the ones in hand, then close.
    health.ready = False
    try:
        await asyncio.wait_for(queue.cancel(consumer_tag), 5)
    except Exception as exc:
        logger.warning("cancelling the consumer failed: %r", exc)
    if in_hand:
        await asyncio.wait(in_hand, timeout=20)
    queue_task.cancel()
    await connection.close()
    await pool.close()


if __name__ == "__main__":
    run_worker(SERVICE, main)
