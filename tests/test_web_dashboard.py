from pathlib import Path


def test_web_dashboard_is_accessible_and_discloses_no_live_data():
    root = Path(__file__).resolve().parents[1]
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    assert '<html lang="fa" dir="rtl">' in html
    assert 'href="#main"' in html
    assert 'id="main"' in html
    assert "هیچ قیمت زنده" in html
    assert "Live execution غیرفعال" in html
    assert 'aria-label="ناوبری اصلی"' in html


def test_web_dashboard_uses_local_assets_and_no_external_script_hosts():
    root = Path(__file__).resolve().parents[1]
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    assert 'href="styles.css"' in html
    assert 'src="app.js"' in html
    assert "https://" not in html



def test_risk_gate_demo_is_explicitly_local_and_non_executing():
    root = Path(__file__).resolve().parents[1]
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    script = (root / "web" / "app.js").read_text(encoding="utf-8")
    assert 'id="simulate-risk-denial"' in html
    assert 'aria-live="polite"' in html
    assert 'id="risk-demo-output"' in html
    assert "هیچ سفارشی ساخته یا ارسال نشده است" in script
    assert "fetch(" not in script
    assert "XMLHttpRequest" not in script


def test_dashboard_keyboard_and_accessibility_contracts():
    from html.parser import HTMLParser

    root = Path(__file__).resolve().parents[1]
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    script = (root / "web" / "app.js").read_text(encoding="utf-8")

    class AccessibilityParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.ids = set()
            self.targets = []
            self.buttons = []
            self.main_count = 0
            self.h1_count = 0
            self.positive_tabindex = []

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if "id" in values:
                assert values["id"] not in self.ids
                self.ids.add(values["id"])
            if tag == "main":
                self.main_count += 1
            if tag == "h1":
                self.h1_count += 1
            if tag == "a" and values.get("href", "").startswith("#"):
                self.targets.append(values["href"][1:])
            if tag == "button":
                self.buttons.append(values)
            if values.get("tabindex", "").startswith("+"):
                self.positive_tabindex.append(values["tabindex"])
            elif values.get("tabindex", "").isdigit() and int(values["tabindex"]) > 0:
                self.positive_tabindex.append(values["tabindex"])

    parser = AccessibilityParser()
    parser.feed(html)
    assert parser.main_count == 1
    assert parser.h1_count == 1
    assert all(target in parser.ids for target in parser.targets)
    assert not parser.positive_tabindex
    assert all(
        button.get("aria-label") or button.get("title")
        or button.get("id") in {"menu-toggle", "simulate-risk-denial"}
        for button in parser.buttons
    )
    assert 'aria-expanded' in html and 'aria-controls="sidebar"' in html
    assert 'addEventListener("click"' in script
    assert 'setAttribute("aria-expanded"' in script
    assert 'aria-live="polite"' in html
