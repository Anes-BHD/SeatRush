"""One buyer, start to finish, in a real browser."""
import os

import pytest

from conftest import BASE_URL

playwright = pytest.importorskip("playwright.sync_api")


def test_buy_a_ticket_and_watch_the_dashboard(sale):
    event = sale(starts_in=6)
    errors = []
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("BROWSER_CHANNEL"))
        page = browser.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))

        page.goto(f"{BASE_URL}/events/{event.id}")
        page.get_by_role("button", name="Seat A3, available").click()
        page.fill("#buyer", "Browser Buyer")
        buy = page.locator("button.buy")
        assert buy.is_disabled()  # the countdown is still running
        playwright.expect(buy).to_have_text("Buy seat A3", timeout=15000)
        buy.click()
        page.wait_for_url("**/orders/*")
        page.wait_for_selector("[data-status=ticket_ready]", timeout=20000)
        with page.expect_download() as download:
            page.get_by_role("link", name="Download ticket").click()
        assert download.value.suggested_filename.endswith(".pdf")

        page.goto(f"{BASE_URL}/dashboard/{event.id}")
        playwright.expect(page.get_by_test_id("seats-left")).to_have_text("9", timeout=10000)
        playwright.expect(page.get_by_test_id("confirmed")).to_have_text("1")
        browser.close()
    assert errors == []
