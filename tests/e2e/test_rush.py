"""500 buyers, 100 seats, one instant."""
import random
import statistics

from conftest import wait_for


def test_rush_sells_each_seat_exactly_once(sale):
    event = sale(seats=100)
    # Every seat at least once, the other 400 picks at random.
    picks = event.seats + random.choices(event.seats, k=400)
    random.shuffle(picks)

    ids, times = event.order_all(picks)
    # Rough only: with 500 connections this client adds several seconds of its own.
    print(f"\nPOST /api/orders p95 as this client saw it: {statistics.quantiles(times, n=20)[-1] * 1000:.0f} ms")

    assert len(set(ids)) == 500
    wait_for(lambda: event.counts() == {"ticket_ready": 100, "rejected": 400}, timeout=180, what="all orders")
    assert event.ticket_count() == 100

    # The dashboard agrees with the orders table.
    wait_for(lambda: event.stats()["orders"] == 500 and event.stats()["pending"] == 0, what="totals")
    stats = event.stats()
    assert (stats["confirmed"], stats["rejected"], stats["seats_left"]) == (100, 400, 0)
