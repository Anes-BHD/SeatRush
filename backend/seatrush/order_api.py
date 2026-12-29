"""Seats, orders, order status and ticket download."""
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field, StringConstraints

from . import db, log, messages, tracing
from .web import add_ops_routes, serve

logger = logging.getLogger(__name__)
MaxId = 2**31 - 1


class NewOrder(BaseModel):
    seat_id: int = Field(ge=1, le=MaxId)
    buyer_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80,
                                                 pattern=r"^[^\x00-\x1f]+$")]


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await db.create_pool()
    yield
    await app.state.pool.close()


app = FastAPI(title="SeatRush order-api", lifespan=lifespan)
add_ops_routes(app)


async def _event(event_id: int):
    row = None
    if 0 < event_id <= MaxId:
        row = await app.state.pool.fetchrow("SELECT * FROM events WHERE id = $1", event_id)
    if row is None:
        raise HTTPException(404, "There is no such event.")
    return row


@app.get("/api/events/{event_id}")
async def get_event(event_id: int):
    row = await _event(event_id)
    # server_time lets the countdown ignore a wrong clock on the buyer's device.
    return {**dict(row), "server_time": datetime.now(timezone.utc)}


@app.get("/api/events/{event_id}/seats")
async def get_seats(event_id: int):
    await _event(event_id)
    rows = await app.state.pool.fetch(
        "SELECT id, label, order_id IS NULL AS available FROM seats WHERE event_id = $1 ORDER BY id", event_id
    )
    return [dict(row) for row in rows]


def _same_request(existing, order: NewOrder) -> dict:
    if existing["seat_id"] != order.seat_id or existing["buyer_name"] != order.buyer_name:
        raise HTTPException(422, "This Idempotency-Key was already used for a different order.")
    return {"id": str(existing["id"]), "status": existing["status"]}


@app.post("/api/orders", status_code=202)
async def create_order(
    order: NewOrder,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=200)] = None,
):
    find_by_key = "SELECT id, seat_id, buyer_name, status FROM orders WHERE idempotency_key = $1"
    async with app.state.pool.acquire() as conn:
        if idempotency_key and (existing := await conn.fetchrow(find_by_key, idempotency_key)):
            return _same_request(existing, order)

        seat = await conn.fetchrow(
            "SELECT s.event_id, e.sale_starts_at <= now() AS open "
            "FROM seats s JOIN events e ON e.id = s.event_id WHERE s.id = $1", order.seat_id,
        )
        if seat is None:
            raise HTTPException(404, "There is no such seat.")
        if not seat["open"]:
            raise HTTPException(403, "The sale has not opened yet.")

        order_id = uuid.uuid4()
        with tracing.span("accept order"):
            async with conn.transaction():
                created_at = await conn.fetchval(
                    "INSERT INTO orders (id, seat_id, buyer_name, idempotency_key) VALUES ($1, $2, $3, $4) "
                    "ON CONFLICT (idempotency_key) DO NOTHING RETURNING created_at",
                    order_id, order.seat_id, order.buyer_name, idempotency_key,
                )
                if created_at is not None:
                    await messages.add_to_outbox(conn, messages.ORDERS_CREATED, messages.order_message(
                        order_id, order.seat_id, seat["event_id"], "pending", created_at))
            if created_at is None:  # the same key arrived twice at once
                return _same_request(await conn.fetchrow(find_by_key, idempotency_key), order)
            logger.info("order accepted", extra={"order_id": order_id, "seat_id": order.seat_id})
    return {"id": str(order_id), "status": "pending"}


@app.get("/api/orders/{order_id}")
async def get_order(order_id: uuid.UUID):
    row = await app.state.pool.fetchrow(
        "SELECT o.id, o.status, o.buyer_name, o.created_at, o.seat_id, s.label AS seat_label, "
        "       e.id AS event_id, e.name AS event_name, e.venue "
        "FROM orders o JOIN seats s ON s.id = o.seat_id JOIN events e ON e.id = s.event_id "
        "WHERE o.id = $1", order_id,
    )
    if row is None:
        raise HTTPException(404, "There is no such order.")
    return dict(row)


@app.get("/api/orders/{order_id}/ticket")
async def get_ticket(order_id: uuid.UUID):
    pdf = await app.state.pool.fetchval("SELECT pdf FROM tickets WHERE order_id = $1", order_id)
    if pdf is None:
        raise HTTPException(404, "The ticket is not ready.")
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="seatrush-{str(order_id)[:8]}.pdf"'})


def main() -> None:
    log.setup("order-api")
    tracing.setup("order-api")
    serve(app, grace_seconds=10)


if __name__ == "__main__":
    main()
