from pathlib import Path


def test_live_dashboard_uses_same_origin_authenticated_read_only_api():
    client = Path("apps/demo-web/api-client.js").read_text(encoding="utf-8")
    page = Path("apps/demo-web/pages.js").read_text(encoding="utf-8")
    html = Path("apps/demo-web/index.html").read_text(encoding="utf-8")

    assert 'runtime.mode === "live"' in client
    assert 'fetch("/v1/portfolios?page_size=50"' in client
    assert '"Authorization": "Bearer " + token' in client
    assert '"X-Tenant-ID": tenantId' in client
    assert 'credentials: "same-origin"' in client
    assert 'cache: "no-store"' in client
    assert 'redirect: "error"' in client
    assert 'referrerPolicy: "no-referrer"' in client
    assert "localStorage" not in client
    assert "sessionStorage" not in client
    assert "nexora:live-portfolios" in page
    assert "nexora:live-unavailable" in page
    assert "No synthetic data is ever substituted in live mode." in page
    assert html.index('src="./pages.js"') < html.index('src="./api-client.js"')


def test_live_dashboard_does_not_claim_unavailable_modules_are_connected():
    client = Path("apps/demo-web/api-client.js").read_text(encoding="utf-8")
    page = Path("apps/demo-web/pages.js").read_text(encoding="utf-8")

    assert 'page === "portfolio"' in client
    assert 'reason: "این بخش تا آماده‌شدن API و سرویس تأییدشده، دادهٔ زنده ندارد."' in client
    assert "holdings are not yet exposed by the API" in page
