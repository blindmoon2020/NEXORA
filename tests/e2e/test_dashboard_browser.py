"""Real Chromium E2E checks for the local-only NEXORA dashboard."""
from pathlib import Path

import os

import pytest

if os.environ.get("NEXORA_RUN_BROWSER_E2E") != "1":
    pytest.skip("browser E2E is run only in the dedicated browser workflow", allow_module_level=True)

playwright_api = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright


def _dashboard_uri() -> str:
    root = Path(__file__).resolve().parents[2]
    return (root / "web" / "index.html").as_uri()


def test_dashboard_keyboard_navigation_and_mobile_menu():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        try:
            page.goto(_dashboard_uri())
            page.keyboard.press("Tab")
            assert page.locator(":focus").get_attribute("class") == "skip-link"

            menu = page.get_by_role("button", name="منو")
            menu.focus()
            page.keyboard.press("Enter")
            assert menu.get_attribute("aria-expanded") == "true"
            assert "open" in page.locator("#sidebar").get_attribute("class")

            page.get_by_role("link", name="سبد سرمایه‌گذاری").click()
            assert page.locator("#portfolio").is_visible()
            assert page.get_by_role("link", name="سبد سرمایه‌گذاری").get_attribute("aria-current") == "page"
            assert menu.get_attribute("aria-expanded") == "false"
            assert "open" not in page.locator("#sidebar").get_attribute("class")

            assert page.get_by_role("main").count() == 1
            assert page.get_by_role("heading", level=1).count() == 1
        finally:
            browser.close()


def test_dashboard_risk_gate_demo_is_accessible_and_never_submits_orders():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        try:
            page.goto(_dashboard_uri())
            button = page.locator("#simulate-risk-denial")
            assert button.is_visible()
            button.focus()
            page.keyboard.press("Enter")
            output = page.locator("#risk-demo-output")
            assert output.is_visible()
            assert output.get_attribute("aria-live") == "polite"
            assert "هیچ سفارشی ساخته یا ارسال نشده است" in output.inner_text()
        finally:
            browser.close()
