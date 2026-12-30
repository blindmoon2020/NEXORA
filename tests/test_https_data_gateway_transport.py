from __future__ import annotations

import json
import shutil
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nexora.data.https_transport import HttpsJsonTransport
from nexora.data.provider_contracts import ProviderRequestError


@pytest.fixture
def tls_server(tmp_path):
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.fail("OpenSSL is required for the CI TLS integration probe")
    cert = tmp_path / "server.crt"
    key = tmp_path / "server.key"
    subprocess.run(
        [
            openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(cert), "-days", "1",
            "-subj", "/CN=localhost",
            "-addext", "subjectAltName=DNS:localhost",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "http://localhost/plaintext")
                self.end_headers()
                return
            if self.path == "/large":
                payload = b'{"payload":"' + (b"x" * 2048) + b'"}'
                content_type = "application/json"
            elif self.path == "/text":
                payload = b"not-json"
                content_type = "text/plain"
            elif self.path in {"/rate-limit", "/unavailable", "/bad-request"}:
                self.send_response(
                    429 if self.path == "/rate-limit"
                    else 503 if self.path == "/unavailable" else 400
                )
                if self.path == "/rate-limit":
                    self.send_header("Retry-After", "2")
                self.end_headers()
                return
            else:
                payload = json.dumps({"ok": True, "path": self.path}).encode()
                content_type = "application/json"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, _format, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(certfile=str(cert), keyfile=str(key))
    server.socket = server_context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"https://localhost:{server.server_port}", cert
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_allowlisted_https_json_request_validates_ca_and_hostname(tls_server):
    base_url, cert = tls_server
    context = ssl.create_default_context(cafile=str(cert))
    transport = HttpsJsonTransport(
        allowed_hosts={"localhost"}, ssl_context=context,
    )
    result = transport.get_json(f"{base_url}/market?symbol=EURUSD")
    assert result == {"ok": True, "path": "/market?symbol=EURUSD"}


def test_https_transport_rejects_untrusted_certificate(tls_server):
    base_url, _cert = tls_server
    transport = HttpsJsonTransport(allowed_hosts={"localhost"})
    with pytest.raises(ValueError, match="HTTPS request failed"):
        transport.get_json(f"{base_url}/market")


def test_https_transport_rejects_plaintext_unallowlisted_hosts_and_url_credentials(tls_server):
    base_url, _cert = tls_server
    transport = HttpsJsonTransport(allowed_hosts={"localhost"})
    with pytest.raises(ValueError, match="HTTPS"):
        transport.get_json(base_url.replace("https://", "http://"))
    with pytest.raises(ValueError, match="HTTPS"):
        transport.get_json("https://not-allowlisted.invalid/data")
    with pytest.raises(ValueError, match="HTTPS"):
        transport.get_json(base_url.replace("https://", "https://user:pass@"))


def test_https_transport_does_not_follow_redirects(tls_server):
    base_url, cert = tls_server
    context = ssl.create_default_context(cafile=str(cert))
    transport = HttpsJsonTransport(allowed_hosts={"localhost"}, ssl_context=context)
    with pytest.raises(ValueError, match="redirects are not followed"):
        transport.get_json(f"{base_url}/redirect")


def test_https_transport_enforces_response_size_and_json_content_type(tls_server):
    base_url, cert = tls_server
    context = ssl.create_default_context(cafile=str(cert))
    small = HttpsJsonTransport(
        allowed_hosts={"localhost"}, ssl_context=context, max_response_bytes=128,
    )
    with pytest.raises(ValueError, match="size limit"):
        small.get_json(f"{base_url}/large")


def test_https_transport_rejects_insecure_tls_context():
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with pytest.raises(ValueError, match="certificate and hostname"):
        HttpsJsonTransport(allowed_hosts={"localhost"}, ssl_context=context)


def test_https_transport_rejects_hostname_mismatch_and_non_json_content_type(tls_server):
    base_url, cert = tls_server
    context = ssl.create_default_context(cafile=str(cert))
    wrong_host = HttpsJsonTransport(allowed_hosts={"127.0.0.1"}, ssl_context=context)
    with pytest.raises(ValueError, match="HTTPS request failed"):
        wrong_host.get_json(base_url.replace("localhost", "127.0.0.1"))

    transport = HttpsJsonTransport(allowed_hosts={"localhost"}, ssl_context=context)
    with pytest.raises(ValueError, match="application/json"):
        transport.get_json(f"{base_url}/text")


@pytest.mark.parametrize("timeout", [float("nan"), float("inf"), float("-inf")])
def test_https_transport_rejects_nonfinite_timeout(timeout):
    with pytest.raises(ValueError, match="finite and positive"):
        HttpsJsonTransport(allowed_hosts={"localhost"}, timeout_seconds=timeout)



def test_https_transport_classifies_rate_limit_and_service_unavailable_as_retryable(tls_server):
    base_url, cert = tls_server
    context = ssl.create_default_context(cafile=str(cert))
    transport = HttpsJsonTransport(allowed_hosts={"localhost"}, ssl_context=context)

    with pytest.raises(ProviderRequestError) as rate_limited:
        transport.get_json(f"{base_url}/rate-limit")
    assert rate_limited.value.retryable is True
    assert rate_limited.value.status_code == 429
    assert rate_limited.value.retry_after_seconds == 2.0

    with pytest.raises(ProviderRequestError) as unavailable:
        transport.get_json(f"{base_url}/unavailable")
    assert unavailable.value.retryable is True
    assert unavailable.value.status_code == 503
    assert unavailable.value.retry_after_seconds is None


def test_https_transport_keeps_permanent_client_errors_non_retryable(tls_server):
    base_url, cert = tls_server
    context = ssl.create_default_context(cafile=str(cert))
    transport = HttpsJsonTransport(allowed_hosts={"localhost"}, ssl_context=context)
    with pytest.raises(ValueError, match="status 400"):
        transport.get_json(f"{base_url}/bad-request")
