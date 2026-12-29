"""Brokers going away and pods dying mid-job."""
import subprocess
import time

from conftest import ROOT, compose, sql, unpause, wait_for


def test_kafka_down_during_a_sale(sale, restore):
    event = sale()
    first = event.order(event.seats[0]).json()["id"]
    compose("stop", "kafka")

    accepted = [event.order(seat) for seat in event.seats[1:6]]
    assert [r.status_code for r in accepted] == [202] * 5
    time.sleep(3)
    assert {event.status(r.json()["id"]) for r in accepted} == {"pending"}

    compose("up", "-d", "--wait", "--no-build", "--no-recreate", "kafka")
    wait_for(lambda: event.counts() == {"ticket_ready": 6}, timeout=120, what="orders after Kafka returned")
    assert event.status(first) == "ticket_ready"
    wait_for(lambda: event.stats()["confirmed"] == 6, what="totals")


def test_rabbitmq_down_during_a_sale(sale, restore):
    event = sale()
    compose("stop", "rabbitmq")
    for seat in event.seats[:5]:
        assert event.order(seat).status_code == 202
    time.sleep(5)
    assert event.ticket_count() == 0

    compose("up", "-d", "--wait", "--no-build", "--no-recreate", "rabbitmq")
    wait_for(lambda: event.counts() == {"ticket_ready": 5}, timeout=120, what="tickets after RabbitMQ returned")
    assert event.ticket_count() == 5


def test_inventory_killed_mid_job(sale, restore):
    event = sale(seats=50)
    # With RabbitMQ frozen, inventory stops between saving a decision and committing its offset.
    compose("pause", "rabbitmq")
    event.order_all(event.seats)
    wait_for(lambda: event.counts().get("confirmed", 0) > 0, what="a decision")
    assert event.counts().get("pending", 0) > 0, "inventory was not caught mid-way"
    compose("kill", "inventory")
    unpause("rabbitmq")

    compose("start", "inventory")
    wait_for(lambda: event.counts() == {"ticket_ready": 50}, timeout=120, what="all tickets")
    assert event.ticket_count() == 50


def test_ticket_worker_killed_mid_job(sale, restore):
    event = sale(seats=20)
    # Holding this lock stops the worker just before it saves a ticket.
    lock = subprocess.Popen(
        ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "seatrush", "-d", "seatrush", "-c",
         "BEGIN; LOCK TABLE tickets IN EXCLUSIVE MODE; SELECT pg_sleep(60); COMMIT;"],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    waiting = "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND query LIKE 'INSERT INTO tickets%'"
    release = ("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
               "WHERE query LIKE 'BEGIN; LOCK TABLE tickets%' AND pid <> pg_backend_pid()")
    try:
        wait_for(lambda: sql("SELECT count(*) FROM pg_locks WHERE mode = 'ExclusiveLock' "
                             "AND relation = 'tickets'::regclass") == "1", what="the lock")
        event.order_all(event.seats)
        wait_for(lambda: int(sql(waiting)) > 0, what="the worker to be mid-job")
        compose("kill", "ticket-worker")
    finally:
        sql(release)
        lock.wait(timeout=30)

    assert event.counts().get("ticket_ready", 0) == 0
    compose("start", "ticket-worker")
    wait_for(lambda: event.counts() == {"ticket_ready": 20}, timeout=120, what="all tickets")
    assert event.ticket_count() == 20
