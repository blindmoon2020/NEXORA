"""Loopback-only static web shell for NEXORA local staging.

This server intentionally does not configure or bypass the authenticated NEXORA API.
"""
from __future__ import annotations

import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit


WEB_ROOT = Path(__file__).resolve().parents[2] / "web"
DEFAULT_PORT = 8765
SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
    ("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Cache-Control", "no-store"),
)


class LocalWebHandler(BaseHTTPRequestHandler):
    server_version = "NEXORA-Local-Web"
    sys_version = ""

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self) -> None:
        self._handle_get()

    def do_GET(self) -> None:
        self._handle_get()

    def _handle_get(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.query or parsed.fragment:
            self._send(400, b'{"error":"query_not_supported"}', "application/json; charset=utf-8")
            return
        if parsed.path == "/api/health":
            body = json.dumps({
                "service": "nexora-local-web",
                "status": "ok",
                "mode": "local-static-shell",
                "api_ready": False,
                "data_gateway_ready": False,
                "live_execution": False,
                "notice": "UI server only; authenticated API and data providers are not configured.",
            }, sort_keys=True, separators=(",", ":")).encode("utf-8")
            self._send(200, body, "application/json; charset=utf-8")
            return

        try:
            decoded = unquote(parsed.path, errors="strict")
        except (UnicodeDecodeError, ValueError):
            self._send(400, b"Bad request", "text/plain; charset=utf-8")
            return
        if "\x00" in decoded or "\\" in decoded:
            self._send(400, b"Bad request", "text/plain; charset=utf-8")
            return
        relative = "index.html" if decoded in ("", "/") else decoded.lstrip("/")
        candidate = (WEB_ROOT / relative).resolve()
        try:
            candidate.relative_to(WEB_ROOT.resolve())
        except ValueError:
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        if not candidate.is_file():
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        try:
            body = candidate.read_bytes()
        except OSError:
            self._send(503, b"Unavailable", "text/plain; charset=utf-8")
            return
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json"}:
            content_type += "; charset=utf-8"
        self._send(200, body, content_type)

    def do_POST(self) -> None:
        self._method_not_allowed()

    def do_PUT(self) -> None:
        self._method_not_allowed()

    def do_PATCH(self) -> None:
        self._method_not_allowed()

    def do_DELETE(self) -> None:
        self._method_not_allowed()

    def _method_not_allowed(self) -> None:
        self.send_response(405)
        self.send_header("Allow", "GET, HEAD")
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        # Keep logs minimal; never echo query strings or request headers.
        print(f"[nexora-local-web] {self.address_string()} {self.command} {urlsplit(self.path).path} {args[1] if len(args) > 1 else ''}")


def create_server(port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ValueError("port must be an integer between 1024 and 65535")
    if not WEB_ROOT.is_dir():
        raise RuntimeError("web asset directory is missing")
    return ThreadingHTTPServer(("127.0.0.1", port), LocalWebHandler)


def main() -> int:
    raw_port = os.environ.get("NEXORA_LOCAL_WEB_PORT", str(DEFAULT_PORT))
    if not raw_port.isascii() or not raw_port.isdigit():
        raise SystemExit("NEXORA_LOCAL_WEB_PORT must be an integer between 1024 and 65535")
    port = int(raw_port)
    server = create_server(port)
    print(f"NEXORA local web shell: http://127.0.0.1:{port}")
    print("Loopback only; API/data are not configured; live execution is disabled.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping NEXORA local web shell.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
