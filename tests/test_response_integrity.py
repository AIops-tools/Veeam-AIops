"""Exercise the public read path with real HTTPX response decoding."""

import httpx
import pytest

from veeam_aiops.config import TargetConfig
from veeam_aiops.connection import VeeamApiError, VeeamConnection

_CLIENT = httpx.Client
PATH = "/api/v1/jobs"


def _connection(monkeypatch, response, method="GET", path=PATH):
    def handler(request):
        if request.method == "POST" and request.url.path == "/api/oauth2/token":
            return httpx.Response(200, json={"access_token": "fixture", "expires_in": 3600})
        assert request.method == method and request.url.path.endswith(path)
        return response

    monkeypatch.setattr(TargetConfig, "password", property(lambda self: "fixture"))
    target = TargetConfig(name="lab", host="api.test", username="user")
    client = _CLIENT(transport=httpx.MockTransport(handler), base_url="https://api.test")
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client)
    return VeeamConnection(target)


@pytest.mark.parametrize(
    "status, body",
    [
        (200, b""),
        (204, b""),
        (200, b"   "),
        (200, b"null"),
        (200, b"<html>private-marker</html>"),
        (200, b'{"items":['),
        (200, b"\xff"),
    ],
)
def test_invalid_read_is_not_an_empty_inventory(monkeypatch, status, body):
    conn = _connection(monkeypatch, httpx.Response(status, content=body))
    with pytest.raises(VeeamApiError) as raised:
        conn.get(PATH)
    assert raised.value.status_code == status
    assert raised.value.path == PATH
    assert "private-marker" not in str(raised.value)


def test_valid_json_still_passes_through(monkeypatch):
    payload = []
    conn = _connection(monkeypatch, httpx.Response(200, json=payload))
    assert conn.get(PATH) == payload


def test_empty_write_ack_and_unreadable_write_response(monkeypatch):
    from veeam_aiops.mcp_server._shared import tool_errors

    conn = _connection(monkeypatch, httpx.Response(204), "POST", "/api/v1/jobs/abc/start")
    assert conn.post("/api/v1/jobs/abc/start") == {}

    # The write was sent. Losing the response is not confirmation either way.
    conn = _connection(
        monkeypatch,
        httpx.Response(200, text="<html>private-marker</html>"),
        "POST",
        "/api/v1/jobs/abc/start",
    )

    @tool_errors()
    def perform():
        return conn.post("/api/v1/jobs/abc/start")

    outcome = perform()
    assert outcome["outcomeUnknown"] is True
    assert "private-marker" not in str(outcome)
