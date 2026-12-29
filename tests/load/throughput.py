#!/usr/bin/env python3
"""Measure orders per second and decisions per second on the running Compose stack.

    python3 tests/load/throughput.py                      # 3000 orders, as fast as possible
    python3 tests/load/throughput.py --rate 100 --duration 30
    python3 tests/load/throughput.py --backlog            # the most inventory can decide

Each run creates its own event. Rates come from the timestamps in PostgreSQL
(orders.created_at and orders.decided_at). Needs only Python 3.11 and Docker.
"""
import argparse
import asyncio
import itertools
import json
import os
import random
import subprocess
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]


def compose(*args: str) -> str:
    result = subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        sys.exit(f"docker compose {' '.join(args)} failed:\n{result.stderr}")
    return result.stdout.strip()


def sql(query: str) -> list[list[str]]:
    out = compose("exec", "-T", "postgres", "psql", "-U", "seatrush", "-d", "seatrush", "-tAc", query)
    return [line.split("|") for line in out.splitlines()]


class Connection:
    """A minimal keep-alive HTTP client, so the load generator stays cheap."""

    def __init__(self, host: str, port: int):
        self.host, self.port = host, port
        self.reader = self.writer = None

    async def post(self, path: str, body: bytes) -> tuple[int, bytes]:
        if self.writer is None:
            self.reader, self.writer = await asyncio.open_connection(self.host, self.port)
        self.writer.write(
            f"POST {path} HTTP/1.1\r\nHost: {self.host}\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        head = (await self.reader.readuntil(b"\r\n\r\n")).decode("latin-1").lower()
        headers = dict(line.split(": ", 1) for line in head.split("\r\n")[1:] if ": " in line)
        data = await self.reader.readexactly(int(headers.get("content-length", 0)))
        if headers.get("connection") == "close":
            self.close()
        return int(head.split()[1]), data

    def close(self):
        if self.writer:
            self.writer.close()
        self.reader = self.writer = None


async def send_orders(url: str, seats: list[int], total: int, rate: float, concurrency: int):
    """Send `total` orders. With a rate, order n is due at n / rate seconds."""
    target = urlsplit(url)
    numbers = itertools.count()
    statuses, times = Counter(), []
    start = time.perf_counter()

    async def worker():
        connection = Connection(target.hostname, target.port or 80)
        while (n := next(numbers)) < total:
            if rate:
                await asyncio.sleep(max(start + n / rate - time.perf_counter(), 0))
            body = json.dumps({"seat_id": random.choice(seats), "buyer_name": "Load"}).encode()
            began = time.perf_counter()
            try:
                status, _ = await asyncio.wait_for(connection.post("/api/orders", body), 30)
            except (OSError, TimeoutError, asyncio.IncompleteReadError) as exc:
                connection.close()
                status = type(exc).__name__
            statuses[status] += 1
            times.append(time.perf_counter() - began)
        connection.close()

    await asyncio.gather(*(worker() for _ in range(concurrency)))
    return statuses, sorted(times), time.perf_counter() - start


def percentile(values: list[float], part: float) -> float:
    return values[min(int(len(values) * part), len(values) - 1)]


def wait_until(event_orders: str, condition: str, expected: int, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while int(sql(f"SELECT count(*) {event_orders} AND {condition}")[0][0]) < expected:
        if time.monotonic() > deadline:
            sys.exit(f"Gave up after {timeout:.0f}s. Check: docker compose ps")
        time.sleep(1)


def per_second(event_orders: str, column: str) -> tuple[dict[int, int], float]:
    """Count per clock second, and the average rate between the first and last row."""
    rows = sql(f"SELECT floor(extract(epoch FROM o.{column}))::bigint, count(*) {event_orders} "
               f"AND o.{column} IS NOT NULL GROUP BY 1 ORDER BY 1")
    counts = {int(second): int(n) for second, n in rows}
    span = float(sql(f"SELECT extract(epoch FROM max(o.{column}) - min(o.{column})) {event_orders}")[0][0])
    total = sum(counts.values())
    return counts, total / span if span >= 1 else float(total)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--orders", type=int, default=3000, help="orders to send (default 3000)")
    parser.add_argument("--rate", type=float, default=0, help="orders per second to offer (default: no limit)")
    parser.add_argument("--duration", type=float, help="seconds to run at --rate, instead of --orders")
    parser.add_argument("--concurrency", type=int, default=50, help="connections (default 50)")
    parser.add_argument("--seats", type=int, default=1000, help="seats in the test event (default 1000)")
    parser.add_argument("--backlog", action="store_true",
                        help="stop inventory while sending, then time how fast it clears the queue")
    parser.add_argument("--url", default=f"http://localhost:{os.getenv('FRONTEND_PORT', '8080')}")
    args = parser.parse_args()
    if args.duration:
        if not args.rate:
            parser.error("--duration needs --rate")
        args.orders = int(args.rate * args.duration)
    if min(args.orders, args.concurrency, args.seats) < 1:
        parser.error("--orders, --concurrency and --seats must be at least 1")

    event = int(compose("exec", "-T", "order-api", "python", "-m", "seatrush.seed",
                        "--seats", str(args.seats), "--starts-in", "0"))
    with urllib.request.urlopen(f"{args.url}/api/events/{event}/seats", timeout=30) as response:
        seats = [seat["id"] for seat in json.load(response)]
    event_orders = f"FROM orders o JOIN seats s ON s.id = o.seat_id WHERE s.event_id = {event}"
    offered = f"{args.rate:g} orders/s" if args.rate else "no limit"
    print(f"Event {event}: {args.orders} orders, {args.seats} seats, {args.concurrency} connections, {offered}")

    try:
        if args.backlog:
            compose("stop", "inventory")
        statuses, times, elapsed = asyncio.run(
            send_orders(args.url, seats, args.orders, args.rate, args.concurrency))
        accepted = statuses[202]
        if not accepted:
            sys.exit(f"No order was accepted: {dict(statuses)}")
        if args.backlog:
            # Let every event reach Kafka first, so the relay is not what gets measured.
            wait_until(f"FROM outbox WHERE (payload->>'event_id')::int = {event}",
                       "sent_at IS NOT NULL", accepted, 300)
    finally:
        if args.backlog:
            compose("start", "inventory")

    wait_until(event_orders, "o.decided_at IS NOT NULL", accepted, 600)
    created, order_rate = per_second(event_orders, "created_at")
    decided, decision_rate = per_second(event_orders, "decided_at")
    results = dict(sql(f"SELECT CASE WHEN status = 'rejected' THEN 'rejected' ELSE 'confirmed' END, count(*) "
                       f"{event_orders} GROUP BY 1"))

    print("\nsecond  orders/s  decisions/s")
    first = min(created | decided)
    for second in range(first, max(created | decided) + 1):
        if created.get(second) or decided.get(second):  # skips the pause in --backlog runs
            print(f"{second - first:>6}  {created.get(second, 0):>8}  {decided.get(second, 0):>11}")

    print(f"\nOrders per second:    {order_rate:8.0f} average, {max(created.values())} in the best second")
    print(f"Decisions per second: {decision_rate:8.0f} average, {max(decided.values())} in the best second")
    print(f"Accepted {accepted} of {args.orders} in {elapsed:.1f}s; "
          f"confirmed {results.get('confirmed', 0)}, rejected {results.get('rejected', 0)}")
    print(f"POST /api/orders: p50 {percentile(times, 0.5) * 1000:.0f} ms, "
          f"p95 {percentile(times, 0.95) * 1000:.0f} ms")
    if not args.backlog:
        p50, p95 = sql(f"SELECT percentile_cont(ARRAY[0.5, 0.95]) WITHIN GROUP (ORDER BY "
                       f"extract(epoch FROM o.decided_at - o.created_at)) {event_orders}")[0][0].strip("{}").split(",")
        print(f"Order to decision:    p50 {float(p50) * 1000:.0f} ms, p95 {float(p95) * 1000:.0f} ms")
    if set(statuses) != {202}:
        print(f"Failed requests: { {k: v for k, v in statuses.items() if k != 202} }")


if __name__ == "__main__":
    main()
