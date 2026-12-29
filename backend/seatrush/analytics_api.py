"""Reads the totals every second and streams them to every open dashboard."""
import asyncio
import json
import logging
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

from . import db, log, tracing
from .web import add_ops_routes, serve

logger = logging.getLogger(__name__)
WINDOW_SECONDS = 60


def build_snapshot(event, totals, rows, seats_total: int, seats_left: int, now: datetime) -> dict:
    """Totals plus one entry for each of the last 60 complete seconds, empty ones included."""
    by_second = {row["second"]: row for row in rows}
    end = now.replace(microsecond=0) - timedelta(seconds=1)
    series = []
    for offset in range(WINDOW_SECONDS - 1, -1, -1):
        row = by_second.get(end - timedelta(seconds=offset))
        series.append({key: row[key] if row else 0 for key in ("orders", "confirmed", "rejected")})
    orders, confirmed, rejected = (int(totals[key] or 0) for key in ("orders", "confirmed", "rejected"))
    return {
        "event": {"id": event["id"], "name": event["name"], "venue": event["venue"]},
        "orders": orders,
        "confirmed": confirmed,
        "rejected": rejected,
        # The two topics are read independently, so a decision can be counted first.
        "pending": max(orders - confirmed - rejected, 0),
        "seats_total": seats_total,
        "seats_left": seats_left,
        "orders_per_second": series[-1]["orders"],
        "series": series,
    }


async def snapshot(pool, event_id: int) -> dict | None:
    async with pool.acquire() as conn, conn.transaction(isolation="repeatable_read", readonly=True):
        event = await conn.fetchrow("SELECT id, name, venue FROM events WHERE id = $1", event_id)
        if event is None:
            return None
        totals = await conn.fetchrow(
            "SELECT sum(orders) AS orders, sum(confirmed) AS confirmed, sum(rejected) AS rejected "
            "FROM sales_stats WHERE event_id = $1", event_id)
        now = datetime.now(timezone.utc)
        rows = await conn.fetch(
            "SELECT second, orders, confirmed, rejected FROM sales_stats WHERE event_id = $1 AND second >= $2",
            event_id, now - timedelta(seconds=WINDOW_SECONDS + 2))
        seats = await conn.fetchrow(
            "SELECT count(*) AS total, count(*) FILTER (WHERE order_id IS NULL) AS free "
            "FROM seats WHERE event_id = $1", event_id)
    return build_snapshot(event, totals, rows, seats["total"], seats["free"], now)


class Broadcaster:
    """One query per watched event per second, however many dashboards are open."""

    def __init__(self, pool):
        self.pool = pool
        self.listeners: dict[int, set[asyncio.Queue]] = defaultdict(set)
        self.closing = False

    @staticmethod
    def offer(queue: asyncio.Queue, item: str | None) -> None:
        if queue.full():  # a slow client gets only the newest totals
            queue.get_nowait()
        queue.put_nowait(item)

    async def run(self):
        while True:
            if self.closing:  # None tells a stream to end; the browser reconnects elsewhere
                for queues in self.listeners.values():
                    for queue in queues:
                        self.offer(queue, None)
            for event_id, queues in [] if self.closing else list(self.listeners.items()):
                if not queues:
                    del self.listeners[event_id]
                    continue
                try:
                    data = json.dumps(await snapshot(self.pool, event_id))
                except Exception as exc:
                    logger.warning("could not read totals: %r", exc)
                    continue
                for queue in queues:
                    self.offer(queue, data)
            await asyncio.sleep(0.2 if self.closing else 1)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await db.create_pool()
    app.state.broadcaster = Broadcaster(app.state.pool)
    task = asyncio.create_task(app.state.broadcaster.run())
    yield
    task.cancel()
    await app.state.pool.close()


app = FastAPI(title="SeatRush analytics-api", lifespan=lifespan)
add_ops_routes(app)


@app.get("/api/stats/{event_id}/stream")
async def stream(event_id: int):
    first = await snapshot(app.state.pool, event_id) if 0 < event_id < 2**31 else None
    if first is None:
        raise HTTPException(404, "There is no such event.")
    queue: asyncio.Queue = asyncio.Queue(maxsize=1)
    queue.put_nowait(json.dumps(first))
    listeners = app.state.broadcaster.listeners

    async def events():
        listeners[event_id].add(queue)
        try:
            yield "retry: 2000\n\n"
            while True:
                try:
                    data = await asyncio.wait_for(queue.get(), 10)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if data is None:
                    return
                yield f"data: {data}\n\n"
        finally:
            listeners[event_id].discard(queue)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def main() -> None:
    log.setup("analytics-api")
    tracing.setup("analytics-api")
    # Streams never end by themselves, so shutdown has to close them.
    serve(app, grace_seconds=5, on_shutdown=lambda: setattr(app.state.broadcaster, "closing", True))


if __name__ == "__main__":
    main()
