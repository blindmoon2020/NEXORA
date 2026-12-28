import pathlib
import re
import unittest

ROOT=pathlib.Path(__file__).resolve().parents[2]
APP=ROOT/"apps"/"demo-mobile"

class NEXORAMobileContractTests(unittest.TestCase):
    def test_local_assets_and_mobile_viewport(self):
        html=(APP/"index.html").read_text(encoding="utf-8")
        self.assertIn('name="viewport"',html)
        self.assertIn('href="./styles.css"',html)
        self.assertIn('src="./app.js"',html)
        self.assertIn('class="bottom-nav"',html)

    def test_bilingual_locales_and_required_screens(self):
        html=(APP/"index.html").read_text(encoding="utf-8")
        js=(APP/"app.js").read_text(encoding="utf-8")
        for screen in ("overview","portfolio","risk","profile","research"):
            self.assertIn(f'id="screen-{screen}"',html)
            self.assertIn(f'data-tab="{screen}"',html)
        self.assertIn('fa:{',js)
        self.assertIn('en:{',js)
        self.assertIn('next==="fa"?"rtl":"ltr"',js)

    def test_synthetic_boundary_and_no_external_runtime(self):
        html=(APP/"index.html").read_text(encoding="utf-8")
        for path in (APP/"index.html",APP/"styles.css",APP/"app.js"):
            source=path.read_text(encoding="utf-8")
            self.assertNotRegex(source,r"https?://")
            self.assertNotRegex(source,r"\b(fetch|XMLHttpRequest|WebSocket)\s*\(")
        self.assertIn("SYNTHETIC",html)
        self.assertIn("ساختگی",html)

if __name__=="__main__":
    unittest.main()
