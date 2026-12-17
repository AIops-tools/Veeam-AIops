"""Real HTTP path for malformed and transiently empty catalog observations."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from veeam_aiops.config import TargetConfig
from veeam_aiops.connection import VeeamConnection
from veeam_aiops.ops._paging import IncompleteCollection
from veeam_aiops.ops.ranking import storage_ranking


@pytest.mark.parametrize("mode", ["recover", "empty", "malformed"])
def test_catalog_over_http(monkeypatch, mode):
    catalogs = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, payload):
            raw = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            assert self.path == "/api/oauth2/token"
            self.send({"access_token": "synthetic"})

        def do_GET(self):  # noqa: N802
            path = self.path.split("?")[0]
            if path == "/api/v1/serverInfo":
                self.send({"buildVersion": "13.1.0.411"})
            elif path == "/api/v1/backups":
                catalogs.append((self.path, self.headers.get("x-api-version")))
                if mode == "malformed":
                    self.send({"unexpected": "body"})
                else:
                    items = [{"id": "b1", "name": "test"}] if (
                        mode == "recover" and len(catalogs) == 2) else []
                    self.send({"data": items, "pagination": {"total": len(items)}})
            elif path in ("/api/v1/backups/b1/objects", "/api/v1/backups/b1/backupFiles"):
                self.send({"data": [], "pagination": {"total": 0}})
            else:
                self.send_error(500)

    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("VEEAM_LAB_PASSWORD", "synthetic-password")
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    conn = None
    try:
        conn = VeeamConnection(TargetConfig(name="lab", host="127.0.0.1", scheme="http",
                                           port=server.server_port, username="synthetic"))
        if mode == "recover":
            out = storage_ranking(conn)
            assert out["backupsScanned"] == 1 and out["catalogRead"]["warning"]
        else:
            with pytest.raises(IncompleteCollection):
                storage_ranking(conn)
        assert len(catalogs) == (1 if mode == "malformed" else 2)
        assert all(c == catalogs[0] for c in catalogs)
    finally:
        if conn:
            conn.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
