import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "demo-web"

class WebDemoContractTests(unittest.TestCase):
    def setUp(self):
        self.html = (APP / "index.html").read_text(encoding="utf-8")
        self.css = (APP / "styles.css").read_text(encoding="utf-8")
        self.js = (APP / "app.js").read_text(encoding="utf-8")
        self.pages_js = (APP / "pages.js").read_text(encoding="utf-8")

    def test_required_assets_exist_and_are_local(self):
        self.assertIn('href="./styles.css"', self.html)
        self.assertIn('src="./app.js"', self.html)
        self.assertNotRegex(self.html, r'<script[^>]+src=["\']https?://')
        self.assertNotRegex(self.html, r'<link[^>]+href=["\']https?://')

    def test_bilingual_locales_and_direction_switch_exist(self):
        self.assertIn('lang="fa" dir="rtl"', self.html)
        self.assertIn('fa: {', self.js)
        self.assertIn('en: {', self.js)
        self.assertIn('document.documentElement.dir = language === "fa" ? "rtl" : "ltr"', self.js)

    def test_all_html_translation_keys_are_defined(self):
        keys = set(re.findall(r'data-i18n="([^"]+)"', self.html))
        fa = self.js.split('fa: {', 1)[1].split('\n  },\n  en: {', 1)[0]
        en = self.js.split('en: {', 1)[1].split('\n  }\n};', 1)[0]
        for key in sorted(keys):
            self.assertRegex(fa, rf'\b{re.escape(key)}\s*:')
            self.assertRegex(en, rf'\b{re.escape(key)}\s*:')

    def test_responsive_layout_and_reduced_motion(self):
        self.assertIn('@media(max-width:1100px)', self.css)
        self.assertIn('@media(max-width:800px)', self.css)
        self.assertIn('@media(max-width:480px)', self.css)
        self.assertIn('prefers-reduced-motion:reduce', self.css)

    def test_synthetic_and_no_live_execution_boundary_is_visible(self):
        self.assertIn('SYNTHETIC DATA', self.html)
        self.assertIn('executionGate', self.html)
        self.assertIn('disabled', self.js)
        for forbidden in ('XMLHttpRequest', 'WebSocket(', 'localStorage', 'sessionStorage'):
            self.assertNotIn(forbidden, self.js + self.pages_js)
        self.assertIn('fetch(', self.pages_js)
        self.assertIn('/v1/portfolios', self.pages_js)
        self.assertIn('credentials: "omit"', self.pages_js)
        self.assertIn('cache: "no-store"', self.pages_js)
        self.assertIn('baseUrl.origin !== location.origin', self.pages_js)

    def test_no_external_runtime_dependencies(self):
        for path in (APP / "index.html", APP / "styles.css", APP / "app.js", APP / "pages.js"):
            source = path.read_text(encoding="utf-8")
            self.assertNotRegex(source, r"<script[^>]+src=[\"']https?://")
            self.assertNotRegex(source, r"<link[^>]+href=[\"']https?://")
            self.assertNotRegex(source, r"@import\s+url")
        # The only network request is the authenticated, same-origin, read-only portfolio API.

    def test_demo_interactions_are_wired(self):
        for token in ('languageToggle', 'menuToggle', 'periodSelect', 'dismissNotice', 'exportButton'):
            self.assertIn(token, self.html)
            self.assertIn(token, self.js)

if __name__ == "__main__":
    unittest.main()
