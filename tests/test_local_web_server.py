from __future__ import annotations

import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from ops.local_web.server import create_server


@pytest.fixture
def local_server():
    server = create_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_web_health_is_explicitly_ui_only(local_server):
    with urlopen(f"{local_server}/api/health", timeout=3) as response:
        payload = json.loads(response.read())
        assert response.status == 200
        assert payload["status"] == "ok"
        assert payload["mode"] == "local-static-shell"
        assert payload["api_ready"] is False
        assert payload["data_gateway_ready"] is False
        assert payload["live_execution"] is False
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Frame-Options"] == "DENY"


def test_local_web_serves_dashboard_and_local_assets(local_server):
    for path, expected in (
        ("/", b"NEXORA"),
        ("/styles.css", b":root"),
        ("/app.js", b"use strict"),
    ):
        with urlopen(f"{local_server}{path}", timeout=3) as response:
            assert response.status == 200
            assert expected in response.read()
            assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_local_web_rejects_unsupported_methods(local_server):
    request = Request(f"{local_server}/", method="POST", data=b"{}")
    with pytest.raises(HTTPError) as error:
        urlopen(request, timeout=3)
    assert error.value.code == 405
    assert error.value.headers["Allow"] == "GET, HEAD"


def test_local_web_does_not_serve_paths_outside_web_root(local_server):
    with pytest.raises(HTTPError) as error:
        urlopen(f"{local_server}/%2e%2e/pyproject.toml", timeout=3)
    assert error.value.code in {400, 404}
