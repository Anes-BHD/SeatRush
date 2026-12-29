"""The buying flow and the API rules."""
import io
import uuid
from concurrent.futures import ThreadPoolExecutor

from pypdf import PdfReader

from conftest import compose, sql, wait_for


def test_two_orders_for_one_seat(sale):
    event = sale()
    first, second = (event.order(event.seats[0], name).json()["id"] for name in ("First", "Second"))
    wait_for(lambda: {event.status(first), event.status(second)} == {"ticket_ready", "rejected"}, what="decisions")

    winner, loser = (first, second) if event.status(first) == "ticket_ready" else (second, first)
    ticket = event.client.get(f"/api/orders/{winner}/ticket")
    assert ticket.status_code == 200 and ticket.headers["content-type"] == "application/pdf"
    assert "A1" in PdfReader(io.BytesIO(ticket.content)).pages[0].extract_text()
    assert event.client.get(f"/api/orders/{loser}/ticket").status_code == 404
    seats = event.client.get(f"/api/events/{event.id}/seats").json()
    assert [seat["available"] for seat in seats].count(False) == 1


def test_refused_orders(sale):
    later = sale(starts_in=3600)
    assert later.order(later.seats[0]).status_code == 403
    assert later.order(2**31 - 1).status_code == 404
    assert later.order(later.seats[0], name="  ").status_code == 422
    assert later.counts() == {}
    assert later.client.get(f"/api/orders/{uuid.uuid4()}").status_code == 404
    assert later.client.get("/api/events/999999").status_code == 404
    assert later.client.get("/api/stats/999999/stream").status_code == 404


def test_one_idempotency_key_makes_one_order(sale):
    event = sale()
    key = uuid.uuid4().hex
    with ThreadPoolExecutor(20) as pool:
        responses = list(pool.map(lambda _: event.order(event.seats[0], key=key), range(20)))
    assert {r.status_code for r in responses} == {202}
    assert len({r.json()["id"] for r in responses}) == 1
    assert sum(event.counts().values()) == 1
    assert event.order(event.seats[1], key=key).status_code == 422


def test_messages_delivered_twice_have_no_second_effect(sale):
    event = sale()
    for seat in (event.seats[0], event.seats[0], event.seats[1]):
        event.order(seat)
    wait_for(lambda: event.counts() == {"ticket_ready": 2, "rejected": 1}, what="decisions")
    wait_for(lambda: event.stats()["confirmed"] == 2 and event.stats()["rejected"] == 1, what="totals")

    mine = f"(payload->>'event_id')::int = {event.id}"
    sql(f"UPDATE outbox SET sent_at = NULL WHERE {mine}")
    wait_for(lambda: sql(f"SELECT count(*) FROM outbox WHERE sent_at IS NULL AND {mine}") == "0", what="resend")
    wait_for(lambda: "duplicate ignored" in compose("logs", "--since", "20s", "analytics-consumer"), what="duplicates")

    stats = event.stats()
    assert (stats["orders"], stats["confirmed"], stats["rejected"]) == (3, 2, 1)
    assert event.counts() == {"ticket_ready": 2, "rejected": 1}
    assert event.ticket_count() == 2


def test_a_job_that_always_fails_is_dead_lettered(client):
    def dead() -> int:
        listing = compose("exec", "-T", "rabbitmq", "rabbitmqctl", "-q", "list_queues", "name", "messages")
        return int(dict(line.split("\t") for line in listing.splitlines() if "\t" in line
                        and not line.startswith("name"))["tickets.dead"])

    before = dead()
    order_id = str(uuid.uuid4())  # no such order, so every attempt fails
    compose("exec", "-T", "rabbitmq", "rabbitmqadmin", "-u", "seatrush",
            "-p", compose("exec", "-T", "rabbitmq", "printenv", "RABBITMQ_DEFAULT_PASS").strip(),
            "publish", "message", "--routing-key", "tickets.generate",
            "--payload", f'{{"order_id": "{order_id}"}}')
    wait_for(lambda: dead() == before + 1, timeout=90, what="the dead-letter queue")
    logs = compose("logs", "--since", "2m", "ticket-worker")
    assert sum(order_id in line and "retrying" in line for line in logs.splitlines()) == 5


def test_probes_and_metrics(client):
    for service, port in [("order-api", 8000), ("analytics-api", 8000), ("outbox-relay", 9000),
                          ("inventory", 9000), ("ticket-worker", 9000), ("analytics-consumer", 9000)]:
        for path, expected in [("healthz", ""), ("readyz", ""), ("metrics", "seatrush_")]:
            body = compose("exec", "-T", service, "python", "-c",
                           f"import urllib.request as u; print(u.urlopen('http://localhost:{port}/{path}').read().decode())")
            assert expected in body, f"{service} /{path}"
