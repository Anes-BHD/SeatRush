"""Logic that needs no running services."""
import io
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from pypdf import PdfReader

from seatrush import rabbit, tracing
from seatrush.analytics_api import build_snapshot
from seatrush.messages import order_message
from seatrush.order_api import NewOrder
from seatrush.seed import seat_labels
from seatrush.tickets_pdf import render


def test_seat_labels():
    labels = seat_labels(261)
    assert labels[:2] == ["A1", "A2"]
    assert labels[10] == "B1"
    assert labels[99] == "J10"
    assert labels[260] == "AA1"
    assert len(set(seat_labels(2000))) == 2000


def test_retries_wait_longer_each_time():
    assert rabbit.retry_delays() == [1, 2, 4, 8, 16]
    assert rabbit.retry_queue(4) == "tickets.retry.4s"


def test_each_message_has_its_own_id():
    now = datetime.now(timezone.utc)
    first, second = (order_message("o", 1, 2, "pending", now) for _ in range(2))
    assert first["message_id"] != second["message_id"]
    assert first["occurred_at"] == now.isoformat()


@pytest.mark.parametrize("data", [
    {"seat_id": 0, "buyer_name": "Sam"},
    {"seat_id": 2**31, "buyer_name": "Sam"},
    {"seat_id": 1, "buyer_name": "   "},
    {"seat_id": 1, "buyer_name": "x" * 81},
    {"seat_id": 1, "buyer_name": "Sam\x00"},
])
def test_bad_orders_are_refused(data):
    with pytest.raises(ValidationError):
        NewOrder(**data)


def test_names_are_trimmed():
    assert NewOrder(seat_id=1, buyer_name="  Zoë Márquez ").buyer_name == "Zoë Márquez"


@pytest.mark.parametrize("buyer", ["Zoë Márquez", "Ольга", "W" * 80])
def test_ticket_pdf(buyer):
    pdf = render("Night Signal, live", "Harbour Hall", "C4", buyer, "0b6f5a2e-1111-2222-3333-444455556666")
    pages = PdfReader(io.BytesIO(pdf)).pages
    assert len(pages) == 1
    text = pages[0].extract_text()
    assert "C4" in text and "Night Signal" in text and "0b6f5a2e" in text


def test_snapshot_fills_quiet_seconds_and_never_goes_negative():
    now = datetime(2026, 1, 1, 12, 0, 30, 500_000, tzinfo=timezone.utc)
    last = now.replace(microsecond=0) - timedelta(seconds=1)
    rows = [{"second": last, "orders": 7, "confirmed": 2, "rejected": 1}]
    result = build_snapshot({"id": 1, "name": "n", "venue": "v"},
                            {"orders": 1, "confirmed": 2, "rejected": None}, rows, 100, 98, now)
    assert len(result["series"]) == 60
    assert result["orders_per_second"] == 7
    assert result["series"][0] == {"orders": 0, "confirmed": 0, "rejected": 0}
    assert result["pending"] == 0


def test_trace_context_survives_a_hop():
    tracing.setup("test")
    with tracing.span("first"):
        carried = tracing.current_traceparent()
    with tracing.span("second", carried.encode()):
        continued = tracing.current_traceparent()
    assert continued.split("-")[1] == carried.split("-")[1]
    assert continued != carried
