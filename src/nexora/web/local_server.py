"""Loopback-only local web shell for NEXORA.

This first milestone serves the existing static dashboard and truthful health
states. It deliberately exposes no portfolio, tenant, data-provider or execution
mutation endpoints.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
_ALLOWED_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}


def _json_bytes(payload: dict[str, object]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def make_handler(web_root: Path) -> type[BaseHTTPRequestHandler]:
    """Create a handler bound to one explicit static asset directory."""
    root = web_root.resolve()

    class NEXORAHandler(BaseHTTPRequestHandler):
        server_version = "NEXORA-Local/0.1"
        sys_version = ""

        def log_message(self, format: str, *args: object) -> None:
            # Avoid writing request paths, query strings or user-supplied values to logs.
            return

        def _send(self, status: int, body: bytes, content_type: str, *, no_store: bool = False) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.send_header("Cache-Control", "no-store" if no_store else "no-cache")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/api/health":
                self._send(200, _json_bytes({
                    "status": "ok",
                    "service": "nexora-local-web",
                    "mode": "local-development",
                }), "application/json; charset=utf-8", no_store=True)
                return
            if path == "/api/readiness":
                self._send(200, _json_bytes({
                    "status": "degraded",
                    "checks": {
                        "web_api": "ready",
                        "data_gateway": "not_configured",
                        "database": "not_configured",
                        "identity": "not_configured",
                        "live_execution": "disabled",
                    },
                    "message": "Only the local web shell is available; platform services are not connected.",
                }), "application/json; charset=utf-8", no_store=True)
                return
            asset = _ALLOWED_ASSETS.get(path)
            if asset is None:
                self._send(404, b'{"error":"not_found"}', "application/json; charset=utf-8", no_store=True)
                return
            filename, content_type = asset
            target = (root / filename).resolve()
            if target.parent != root or not target.is_file():
                self._send(503, b'{"error":"asset_unavailable"}', "application/json; charset=utf-8", no_store=True)
                return
            self._send(200, target.read_bytes(), content_type)

        def do_HEAD(self) -> None:  # noqa: N802
            self.do_GET()

        def _method_not_allowed(self) -> None:
            self._send(405, b'{"error":"method_not_allowed"}', "application/json; charset=utf-8", no_store=True)

        do_POST = _method_not_allowed
        do_PUT = _method_not_allowed
        do_PATCH = _method_not_allowed
        do_DELETE = _method_not_allowed

    return NEXORAHandler


def create_local_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    web_root: Path | None = None,
) -> ThreadingHTTPServer:
    """Create a server that refuses non-loopback bind addresses."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ValueError("host must be a numeric loopback IP address") from exc
    if not address.is_loopback:
        raise ValueError("NEXORA local web server may bind only to a loopback address")
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("port must be an integer between 0 and 65535")
    root = (web_root or Path(__file__).resolve().parents[4] / "web").resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"web asset directory does not exist: {root}")
    return ThreadingHTTPServer((host, port), make_handler(root))


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Run the NEXORA local-only web dashboard.")
    parser.add_argument("--host", default=DEFAULT_HOST, help="loopback IP only (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    try:
        server = create_local_server(args.host, args.port)
    except (ValueError, OSError, FileNotFoundError) as exc:
        parser.error(str(exc))
    print(f"NEXORA local dashboard: http://{args.host}:{server.server_port}/")
    print("Local web shell only. Platform services are not connected; live execution is disabled.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping NEXORA local dashboard.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
