import http.server
import os
import pathlib
import socket
import subprocess
import sys
import unittest
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "demo-mobile"

@unittest.skipUnless(os.environ.get("NEXORA_RUN_BROWSER_TESTS") == "1" and sync_playwright is not None, "Run only in the dedicated Playwright browser workflow")
class NEXORAMobileBrowserTests(unittest.TestCase):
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
        self.page = self.browser.new_page(viewport={"width":390,"height":844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        self.errors=[]
        self.external=[]
        self.page.on("pageerror", lambda error:self.errors.append(str(error)))
        self.page.on("request", lambda request:self.external.append(request.url) if not request.url.startswith(f"http://127.0.0.1:{self.port}/") else None)
        self.page.goto(f"http://127.0.0.1:{self.port}/index.html",wait_until="networkidle")

    def tearDown(self):
        self.page.close()

    def test_mobile_tabs_render_and_update_current_page(self):
        self.assertEqual(self.page.locator("html").get_attribute("dir"),"rtl")
        self.assertEqual(self.page.locator("html").get_attribute("lang"),"fa")
        for tab,title in [("portfolio","پورتفولیو"),("risk","مرکز ریسک"),("profile","تناسب سرمایه‌گذار"),("research","تحقیقات"),("overview","خلاصه سبد")]:
            button=self.page.locator(f'[data-tab="{tab}"]')
            button.tap()
            self.assertEqual(button.get_attribute("aria-current"),"page")
            self.assertTrue(self.page.locator(f"#screen-{tab}").is_visible())
            self.assertIn(title,self.page.locator(f"#screen-{tab}").inner_text())

    def test_locale_switch_preserves_current_screen(self):
        self.page.locator('[data-tab="risk"]').tap()
        self.page.locator("#language").tap()
        self.assertEqual(self.page.locator("html").get_attribute("lang"),"en")
        self.assertEqual(self.page.locator("html").get_attribute("dir"),"ltr")
        self.assertTrue(self.page.locator("#screen-risk").is_visible())
        self.assertIn("Risk",self.page.locator("#screen-risk").inner_text())
        self.page.locator("#language").tap()
        self.assertEqual(self.page.locator("html").get_attribute("dir"),"rtl")

    def test_mobile_viewport_has_no_horizontal_page_overflow(self):
        dimensions=self.page.evaluate("({scroll:document.documentElement.scrollWidth,client:document.documentElement.clientWidth})")
        self.assertLessEqual(dimensions["scroll"],dimensions["client"]+1)
        self.assertTrue(self.page.locator(".bottom-nav").is_visible())

    def test_no_external_requests_or_runtime_errors(self):
        self.assertEqual(self.external,[])
        self.assertEqual(self.errors,[])
        banner = self.page.locator(".demo-strip").inner_text().upper()
        self.assertTrue("SYNTHETIC" in banner or "ساختگی" in banner)

if __name__=="__main__":
    unittest.main()
