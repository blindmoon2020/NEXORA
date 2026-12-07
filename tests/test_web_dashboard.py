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
