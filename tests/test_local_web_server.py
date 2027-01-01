from __future__ import annotations

from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json

import pytest

from nexora.web.local_server import create_local_server


@pytest.fixture
def local_server(tmp_path: Path):
    (tmp_path / "index.html").write_text("<!doctype html><title>NEXORA test</title>", encoding="utf-8")
    (tmp_path / "app.js").write_text("console.log('local');", encoding="utf-8")
    (tmp_path / "styles.css").write_text("body { margin: 0; }", encoding="utf-8")
    server = create_local_server(port=0, web_root=tmp_path)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_local_server_serves_dashboard_assets_with_security_headers(local_server: str):
    with urlopen(local_server + "/", timeout=2) as response:
        body = response.read().decode("utf-8")
        assert response.status == 200
        assert "NEXORA test" in body
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


def test_health_endpoint_reports_only_local_web_api(local_server: str):
    with urlopen(local_server + "/api/health", timeout=2) as response:
        payload = json.loads(response.read())
    assert payload == {
        "status": "ok",
        "service": "nexora-local-web",
        "mode": "local-development",
    }


def test_readiness_endpoint_does_not_claim_unconnected_services_are_ready(local_server: str):
    with urlopen(local_server + "/api/readiness", timeout=2) as response:
        payload = json.loads(response.read())
    assert payload["status"] == "degraded"
    assert payload["checks"]["web_api"] == "ready"
    assert payload["checks"]["data_gateway"] == "not_configured"
    assert payload["checks"]["database"] == "not_configured"
    assert payload["checks"]["identity"] == "not_configured"
    assert payload["checks"]["live_execution"] == "disabled"


def test_local_server_rejects_non_loopback_bind_and_unknown_routes(local_server: str, tmp_path: Path):
    with pytest.raises(ValueError, match="loopback"):
        create_local_server(host="0.0.0.0", port=8765, web_root=tmp_path)
    with pytest.raises(HTTPError) as error:
        urlopen(local_server + "/api/admin", timeout=2)
    assert error.value.code == 404


def test_local_server_rejects_mutating_http_methods(local_server: str):
    request = Request(local_server + "/api/health", method="POST", data=b"{}")
    with pytest.raises(HTTPError) as error:
        urlopen(request, timeout=2)
    assert error.value.code == 405
