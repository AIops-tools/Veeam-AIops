"""Wire-level renewal regression: the real HTTP server rejects bearer on login."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from veeam_aiops.config import TargetConfig
from veeam_aiops.connection import VeeamConnection


@pytest.mark.parametrize("proactive", [False, True])
def test_renewal_uses_bearer_free_login_over_http(monkeypatch, proactive):
    events = []
    tokens = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body):
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            assert self.path == "/api/oauth2/token"
            auth = self.headers.get("Authorization")
            events.append(("login", auth))
            if auth is not None:
                self.reply(401, {})
                return
            tokens.append(f"T{len(tokens) + 1}")
            self.reply(200, {"access_token": tokens[-1]})

        def do_GET(self):  # noqa: N802
            assert self.path == "/api/v1/serverTime"
            auth = self.headers.get("Authorization")
            events.append(("get", auth))
            self.reply(200 if auth == f"Bearer {tokens[-1]}" else 401, {"ok": True})

    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("VEEAM_LAB_PASSWORD", "synthetic-password")
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    conn = None
    try:
        conn = VeeamConnection(TargetConfig(name="lab", host="127.0.0.1", scheme="http",
                                           port=server.server_port, username="test"))
        assert conn.get("/api/v1/serverTime") == {"ok": True}
        conn._client.headers["Authorization"] = "Bearer invalid-test-token"
        conn._expires_at = 0.0 if proactive else None
        assert conn.get("/api/v1/serverTime") == {"ok": True}
        expected = [("login", None), ("get", "Bearer T1")]
        if not proactive:
            expected.append(("get", "Bearer invalid-test-token"))
        assert events == expected + [("login", None), ("get", "Bearer T2")]
    finally:
        if conn:
            conn.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
