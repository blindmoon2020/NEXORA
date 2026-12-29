import http.server
import json
import os
import pathlib
import socket
import subprocess
import sys
import threading
import unittest
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "demo-web"

@unittest.skipUnless(os.environ.get("NEXORA_RUN_BROWSER_TESTS") == "1" and sync_playwright is not None, "Run only in the dedicated Playwright browser workflow")
class NEXORAInstitutionalBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        cls.port = sock.getsockname()[1]
        sock.close()
        cls.server = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(cls.port), "--bind", "127.0.0.1", "--directory", str(APP)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.terminate()
        cls.server.wait(timeout=5)

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 1440, "height": 1000})
        self.page_errors = []
        self.external_requests = []
        self.page.on("pageerror", lambda error: self.page_errors.append(str(error)))
        self.page.on("request", lambda request: self.external_requests.append(request.url)
                     if not request.url.startswith("http://127.0.0.1:") else None)
        self.page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="networkidle")

    def tearDown(self):
        self.page.close()

    def test_all_institutional_modules_render_in_both_locales(self):
        self.assertEqual(self.page.locator("html").get_attribute("dir"), "rtl")
        self.assertEqual(self.page.locator("html").get_attribute("lang"), "fa")
        modules = {
            "portfolio": ("پورتفولیو و دارایی‌ها", "Portfolio & holdings"),
            "risk": ("مرکز ریسک و آزمون تنش", "Risk center & stress testing"),
            "investor": ("پروفایل سرمایه‌گذار و Suitability", "Investor profile & suitability"),
            "research": ("Research و Data Provenance", "Research & data provenance"),
            "reports": ("گزارش‌ها، Audit و مدیریت دسترسی", "Reports, audit & access management"),
        }
        for key, titles in modules.items():
            self.page.locator(f'button[data-page="{key}"]').click()
            self.assertTrue(self.page.locator("#moduleRoot").is_visible())
            self.assertIn(titles[0], self.page.locator("#pageTitle").inner_text())
            self.assertGreaterEqual(self.page.locator(".data-table tbody tr").count(), 4)
            self.assertEqual(self.page.locator(".data-table caption").count(), 1)
            self.page.locator("#languageToggle").click()
            self.assertEqual(self.page.locator("html").get_attribute("dir"), "ltr")
            self.assertEqual(self.page.locator("html").get_attribute("lang"), "en")
            self.assertIn(titles[1], self.page.locator("#pageTitle").inner_text())
            self.assertGreaterEqual(self.page.locator(".data-table tbody tr").count(), 4)
            self.page.locator("#languageToggle").click()
            self.assertEqual(self.page.locator("html").get_attribute("dir"), "rtl")

    def test_mobile_navigation_and_horizontal_data_table(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        menu = self.page.locator("#menuToggle")
        self.assertTrue(menu.is_visible())
        menu.click()
        self.assertIn("open", self.page.locator("#sidebar").get_attribute("class"))
        self.assertEqual(menu.get_attribute("aria-expanded"), "true")
        self.page.locator('button[data-page="portfolio"]').click()
        self.assertNotIn("open", self.page.locator("#sidebar").get_attribute("class"))
        self.assertEqual(menu.get_attribute("aria-expanded"), "false")
        self.assertTrue(self.page.locator("#moduleRoot").is_visible())
        self.assertGreater(self.page.locator(".table-scroll").evaluate("(e) => e.scrollWidth"), self.page.locator(".table-scroll").evaluate("(e) => e.clientWidth"))
        self.assertEqual(self.page_errors, [])

    def test_keyboard_navigation_and_current_page_semantics(self):
        nav = self.page.locator('button[data-page="portfolio"]')
        nav.focus()
        self.page.keyboard.press("Enter")
        self.assertEqual(nav.get_attribute("aria-current"), "page")
        self.assertIsNone(self.page.locator('button[data-page="overview"]').get_attribute("aria-current"))
        self.assertEqual(self.page.locator("#pageTitle").inner_text(), "پورتفولیو و دارایی‌ها")
        self.assertEqual(self.page_errors, [])

    def test_no_external_requests_or_runtime_errors(self):
        self.assertEqual(self.external_requests, [])
        self.assertEqual(self.page_errors, [])
        self.assertIn("SYNTHETIC DATA", self.page.locator(".demo-banner").inner_text())


    def test_api_connection_loads_only_authenticated_tenant_portfolio_metadata(self):
        self.page.locator("#languageToggle").click()
        seen = {}
        def mock_portfolios(route):
            seen.update(route.request.headers)
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "portfolios": [{
                        "portfolio_id": "portfolio-live-001",
                        "name": "Live Tenant Portfolio",
                        "base_currency": "EUR",
                        "version": 3,
                        "created_at": "2026-12-28T10:00:00+00:00",
                        "updated_at": "2026-12-29T06:00:00+00:00",
                    }],
                    "next_cursor": None,
                    "has_more": False,
                }),
            )
        self.page.route("**/v1/portfolios*", mock_portfolios)
        self.page.locator('button[data-page="settings"]').click()
        self.page.locator("#apiBase").fill(f"http://127.0.0.1:{self.port}")
        self.page.locator("#apiTenant").fill("tenant-live-001")
        self.page.locator("#apiToken").fill("synthetic-test-bearer")
        self.page.locator("#apiConnect").click()
        self.page.get_by_text("Live Tenant Portfolio").wait_for()
        self.assertIn("LIVE API", self.page.locator("#moduleRoot").inner_text())
        self.assertIn("API connected", self.page.locator(".demo-banner").inner_text())
        self.assertEqual(seen.get("authorization"), "Bearer synthetic-test-bearer")
        self.assertEqual(seen.get("x-tenant-id"), "tenant-live-001")
        self.assertEqual(self.page.locator(".data-table tbody tr").count(), 1)
        self.assertNotIn("EUGB", self.page.locator("#moduleRoot").inner_text())

        self.page.locator('button[data-page="settings"]').click()
        self.assertEqual(self.page.locator("#apiToken").input_value(), "")
        self.page.locator("#apiDisconnect").click()
        self.page.get_by_text("EUGB").wait_for()
        self.assertIn("SYNTHETIC DATA", self.page.locator(".demo-banner").inner_text())

    def test_api_connection_rejects_cross_origin_before_sending_bearer_token(self):
        self.page.locator("#languageToggle").click()
        self.page.locator('button[data-page="settings"]').click()
        self.page.locator("#apiBase").fill("https://external.example")
        self.page.locator("#apiTenant").fill("tenant-live-001")
        self.page.locator("#apiToken").fill("must-not-leave-browser")
        self.page.locator("#apiConnect").click()
        self.assertIn(
            "Cross-origin token forwarding is disabled",
            self.page.locator("#apiStatus").inner_text(),
        )
        self.assertEqual(self.external_requests, [])

if __name__ == "__main__":
    unittest.main()
