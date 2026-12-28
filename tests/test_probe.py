"""Unit tests for the live remote MCP compliance probe (`doctor --url`)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from typer.testing import CliRunner

from remote_mcp.cli import app
from remote_mcp.sources.probe import probe_remote_server

runner = CliRunner()


def _serve(handler_cls):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _make_handler(*, compliant: bool):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path == "/health":
                body = json.dumps({"status": "ok", "version": "1.0.0"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/.well-known/oauth-protected-resource":
                payload = (
                    {
                        "resource": "http://127.0.0.1/mcp",
                        "authorization_servers": ["https://auth.example.com"],
                        "scopes_supported": ["demo:example:read"],
                    }
                    if compliant
                    else {"resource": "http://127.0.0.1/mcp"}
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length:
                self.rfile.read(length)
            if compliant:
                self.send_response(401)
                self.send_header(
                    "WWW-Authenticate",
                    'Bearer resource_metadata="http://127.0.0.1/.well-known/oauth-protected-resource"',
                )
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

        def do_OPTIONS(self):
            if compliant:
                self.send_response(400)
                self.end_headers()
            else:
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()

    return Handler


def test_probe_compliant_server_passes():
    server, url = _serve(_make_handler(compliant=True))
    try:
        checks = probe_remote_server(f"{url}/mcp")
        assert all(c.status == "PASS" for c in checks), checks
        res = runner.invoke(app, ["doctor", "--url", url, "--json"])
        assert res.exit_code == 0, res.output
        data = json.loads(res.output)
        assert data["ok"] is True
        assert len(data["checks"]) == 4
    finally:
        server.shutdown()
        server.server_close()


def test_probe_noncompliant_server_fails():
    server, url = _serve(_make_handler(compliant=False))
    try:
        checks = {c.name: c for c in probe_remote_server(url)}
        assert checks["health"].status == "PASS"
        assert checks["rfc9728_metadata"].status == "FAIL"
        assert checks["mcp_auth_fail_closed"].status == "FAIL"
        assert checks["cors_origin_denied"].status == "FAIL"
        res = runner.invoke(app, ["doctor", "--url", url])
        assert res.exit_code == 1
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("bad_url", ["ftp://example.com", "not-a-url", ""])
def test_probe_rejects_invalid_url(bad_url):
    with pytest.raises(ValueError):
        probe_remote_server(bad_url)
    res = runner.invoke(app, ["doctor", "--url", bad_url])
    assert res.exit_code == 2
