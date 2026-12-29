"""End-to-end tests against the running Compose stack.

    docker compose up -d --build --wait
    pytest tests/e2e

They stop and kill containers, so never point them at anything you care about.
"""
import asyncio
import json
import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
BASE_URL = os.getenv("SEATRUSH_URL", f"http://localhost:{os.getenv('FRONTEND_PORT', '8080')}")


def compose(*args: str) -> str:
    result = subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, f"docker compose {' '.join(args)}: {result.stderr}"
    return result.stdout


def unpause(service: str) -> None:
    """Unpause and wait until Compose sees it as healthy again, or dependants will not start."""
    compose("unpause", service)
    wait_for(lambda: compose("ps", "--format", "{{.Health}}", service).strip() == "healthy", what=f"{service} health")


def sql(query: str) -> str:
    return compose("exec", "-T", "postgres", "psql", "-U", "seatrush", "-d", "seatrush", "-tAc", query).strip()


def wait_for(check, timeout: float = 60, what: str = "condition"):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            if last := check():
                return last
        except (httpx.HTTPError, AssertionError) as exc:
            last = exc
        time.sleep(0.5)
    pytest.fail(f"timed out after {timeout}s waiting for {what} (last: {last!r})")


class Sale:
    """A fresh event, so tests do not see each other's orders."""

    def __init__(self, client: httpx.Client, seats: int = 10, starts_in: int = 0):
        self.client = client
        self.id = int(compose("exec", "-T", "order-api", "python", "-m", "seatrush.seed",
                              "--seats", str(seats), "--starts-in", str(starts_in)))
        self.seats = [seat["id"] for seat in client.get(f"/api/events/{self.id}/seats").json()]

    def order(self, seat_id: int, name: str = "Test Buyer", key: str | None = None) -> httpx.Response:
        headers = {"Idempotency-Key": key} if key else {}
        return self.client.post("/api/orders", json={"seat_id": seat_id, "buyer_name": name}, headers=headers)

    def order_all(self, seat_ids: list[int]) -> tuple[list[str], list[float]]:
        """Send every order at the same moment. Returns order IDs and request times."""

        async def run():
            limits = httpx.Limits(max_connections=len(seat_ids))
            async with httpx.AsyncClient(base_url=BASE_URL, timeout=60, limits=limits) as client:
                async def one(seat_id):
                    started = time.perf_counter()
                    response = await client.post("/api/orders", json={"seat_id": seat_id, "buyer_name": "Rush"})
                    assert response.status_code == 202, response.text
                    return response.json()["id"], time.perf_counter() - started

                return await asyncio.gather(*(one(seat_id) for seat_id in seat_ids))

        results = asyncio.run(run())
        return [r[0] for r in results], [r[1] for r in results]

    def counts(self) -> dict[str, int]:
        rows = sql("SELECT o.status, count(*) FROM orders o JOIN seats s ON s.id = o.seat_id "
                   f"WHERE s.event_id = {self.id} GROUP BY o.status")
        return {status: int(n) for status, n in (line.split("|") for line in rows.splitlines())}

    def ticket_count(self) -> int:
        return int(sql("SELECT count(*) FROM tickets t JOIN orders o ON o.id = t.order_id "
                       f"JOIN seats s ON s.id = o.seat_id WHERE s.event_id = {self.id}"))

    def status(self, order_id: str) -> str:
        return self.client.get(f"/api/orders/{order_id}").json()["status"]

    def stats(self) -> dict:
        with self.client.stream("GET", f"/api/stats/{self.id}/stream") as response:
            assert response.status_code == 200
            for line in response.iter_lines():
                if line.startswith("data: "):
                    return json.loads(line[6:])


@pytest.fixture(scope="session")
def client():
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        wait_for(lambda: client.get("/api/events/1").status_code == 200, what="the stack")
        yield client


@pytest.fixture
def sale(client):
    return lambda **options: Sale(client, **options)


@pytest.fixture
def restore():
    """Bring every service back, however the test ended."""
    yield
    if subprocess.run(["docker", "compose", "unpause", "rabbitmq"], cwd=ROOT, capture_output=True).returncode == 0:
        wait_for(lambda: compose("ps", "--format", "{{.Health}}", "rabbitmq").strip() == "healthy")
    compose("up", "-d", "--wait", "--no-build", "--no-recreate")
