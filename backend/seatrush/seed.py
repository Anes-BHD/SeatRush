"""Create events and seats. The only way they get into the system.

    python -m seatrush.seed --seats 100 --starts-in 60
"""
import argparse
import asyncio
import string

import asyncpg

from . import config

SEATS_PER_ROW = 10


def seat_labels(count: int) -> list[str]:
    """A1..A10, B1..B10, ... then AA1 after Z."""
    letters = string.ascii_uppercase
    labels = []
    for n in range(count):
        row, number = divmod(n, SEATS_PER_ROW)
        name = letters[row] if row < 26 else letters[row // 26 - 1] + letters[row % 26]
        labels.append(f"{name}{number + 1}")
    return labels


async def create_event(conn, name: str, venue: str, seats: int, starts_in: int) -> int:
    async with conn.transaction():
        event_id = await conn.fetchval(
            "INSERT INTO events (name, venue, sale_starts_at) "
            "VALUES ($1, $2, now() + make_interval(secs => $3)) RETURNING id",
            name, venue, float(starts_in),
        )
        await conn.executemany(
            "INSERT INTO seats (event_id, label) VALUES ($1, $2)",
            [(event_id, label) for label in seat_labels(seats)],
        )
    return event_id


async def main() -> None:
    parser = argparse.ArgumentParser(description="Create an event with its seats.")
    parser.add_argument("--name", default="Night Signal, live")
    parser.add_argument("--venue", default="Harbour Hall")
    parser.add_argument("--seats", type=int, default=100)
    parser.add_argument("--starts-in", type=int, default=30, help="seconds until the sale opens")
    args = parser.parse_args()
    conn = await asyncpg.connect(config.DATABASE_URL)
    try:
        print(await create_event(conn, args.name, args.venue, args.seats, args.starts_in))
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
