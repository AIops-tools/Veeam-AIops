"""Connection management for Veeam Backup & Replication REST API.

Thin httpx wrapper with per-target session reuse and OAuth2 bearer auth:

  * ``POST /api/oauth2/token`` with form body
    ``grant_type=password&username=<u>&password=<p>`` yields an
    ``access_token``; we cache it per target.
  * Every request carries ``x-api-version: 1.1-rev1`` and (after login) the
    ``Authorization: Bearer <token>`` header.

Per-connection metadata (the bearer token) is kept in a module-level dict
keyed by ``id(client)`` rather than set as an attribute on the httpx client.
Third-party SDK objects must not be monkey-patched (same discipline as the
pyVmomi 8.x ManagedObject lesson); we apply it pre-emptively to keep the
harness pattern consistent.

All non-2xx responses are translated centrally into ``VeeamApiError`` with a
teaching message — REST-wrapper skills should translate HTTP errors at the
connection layer from the first version, not let users hit raw tracebacks.
"""

from __future__ import annotations

import threading
import time
from typing import Any
from urllib.parse import quote

import httpx

from veeam_aiops.config import AppConfig, TargetConfig, load_config

API_VERSION = "1.1-rev1"


class _TokenEndpointAuth(httpx.Auth):
    """Strip bearer auth from this login request without changing shared headers."""

    def auth_flow(self, request: httpx.Request):
        request.headers.pop("Authorization", None)
        yield request


def _seg(value: Any) -> str:
    """Percent-encode one URL *path segment* (agent-supplied ids).

    Prevents path traversal / smuggling when an id like ``../jobs`` is
    interpolated into an f-string REST path. Query-string params passed via
    httpx ``params=`` must NOT go through this (httpx encodes those itself).
    """
    return quote(str(value), safe="")


class VeeamApiError(Exception):
    """A Veeam REST API call failed; carries a teaching message + status code."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        path: str = "",
        timed_out: bool = False,
    ) -> None:
        self.status_code = status_code
        self.path = path
        # Callers branch on this (the ranking tells the operator to raise
        # 'timeout') instead of parsing the message.
        self.timed_out = timed_out
        super().__init__(message)


def _teaching_message(status: int, path: str, body: str) -> str:
    """Map a non-2xx status to an actionable, teaching error message."""
    snippet = body[:200].strip()
    if status in (401, 403):
        return (
            f"Authentication/authorization failed ({status}) on {path}. "
            f"Check the username/password env var and the account's Veeam role. {snippet}"
        )
    if status == 404:
        return (
            f"Resource not found (404) on {path}. The id may be stale — list the "
            f"parent collection first to get a current id. {snippet}"
        )
    if status in (502, 503, 504):
        return (
            f"Veeam server transient error ({status}) on {path}. The VBR service "
            f"may be starting or busy; retry shortly. {snippet}"
        )
    return f"Veeam API error ({status}) on {path}. {snippet}"


class VeeamConnection:
    """A single authenticated session against one Veeam VBR REST API target."""

    def __init__(self, target: TargetConfig) -> None:
        self._target = target
        self._client = httpx.Client(
            base_url=target.base_url,
            verify=target.verify_ssl,
            timeout=target.timeout,
            headers={"x-api-version": API_VERSION, "Accept": "application/json"},
        )
        self._expires_at: float | None = None
        # Reads may run in parallel (the storage ranking scans backups
        # concurrently); renewal is serialised so an expired token is replaced
        # once, not once per thread.
        self._auth_lock = threading.Lock()
        self._login()

    @property
    def target(self) -> TargetConfig:
        return self._target

    def _login(self) -> None:
        """Obtain a bearer token via the OAuth2 password grant."""
        data = {
            "grant_type": "password",
            "username": self._target.username,
            "password": self._target.password,
        }
        try:
            resp = self._client.post(
                "/api/oauth2/token",
                data=data,
                auth=_TokenEndpointAuth(),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.TimeoutException as exc:
            # Before the generic branch (a subclass of HTTPError): a login that
            # times out is a slow server, not an unreachable one.
            raise VeeamApiError(
                f"Login to {self._target.base_url} timed out after "
                f"{self._target.timeout:g}s. The server accepted the connection "
                f"and did not answer in time; raise 'timeout' for this target in "
                f"config.yaml if the VBR REST service is busy.",
                path="/api/oauth2/token",
                timed_out=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise VeeamApiError(
                f"Could not reach Veeam server at {self._target.base_url}: {exc}. "
                f"Check the host/port and that the VBR REST service is running.",
                path="/api/oauth2/token",
            ) from exc
        if resp.status_code != 200:
            raise VeeamApiError(
                _teaching_message(resp.status_code, "/api/oauth2/token", resp.text),
                status_code=resp.status_code,
                path="/api/oauth2/token",
            )
        body = resp.json() or {}
        token = body.get("access_token", "")
        if not token:
            raise VeeamApiError(
                "Veeam token endpoint returned no access_token.",
                path="/api/oauth2/token",
            )
        self._client.headers["Authorization"] = f"Bearer {token}"
        # Veeam's TokenModel carries expires_in. Absent is NOT zero: a server
        # that does not report a lifetime leaves this None and we fall back to
        # renewing reactively on the first 401.
        lifetime = body.get("expires_in")
        if isinstance(lifetime, (int, float)) and not isinstance(lifetime, bool) and lifetime > 0:
            margin = min(60.0, float(lifetime) / 2)
            self._expires_at = time.monotonic() + float(lifetime) - margin
        else:
            self._expires_at = None

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Issue a request and return parsed JSON, translating errors centrally.

        Renews the bearer token when it expires. A ConnectionManager keeps one
        connection for the life of the process, so a long-running MCP server
        outlives its token and every tool starts returning 401 until the service
        is restarted; the CLI never sees it because each invocation logs in
        afresh. Renewal is reactive (retry once on 401, which also covers a
        token revoked server-side or a skewed clock) with a proactive refresh
        when the server told us the lifetime.
        """
        self._refresh_if_expired()
        seen = self._client.headers.get("Authorization")
        resp = self._send(method, path, **kwargs)
        if resp.status_code == 401 and not path.startswith("/api/oauth2/"):
            # A 401 is refused by the auth layer before the handler runs, so the
            # request had no effect and retrying it cannot apply a write twice.
            # Exactly one retry: looping against a disabled account would bury
            # the real answer under repeated logins.
            self._renew(seen)
            resp = self._send(method, path, **kwargs)
        return self._parse(resp, method, path)

    def _refresh_if_expired(self) -> None:
        if self._expires_at is None or time.monotonic() < self._expires_at:
            return
        with self._auth_lock:
            # Re-checked under the lock: another thread may have renewed already.
            if self._expires_at is not None and time.monotonic() >= self._expires_at:
                self._login()

    def _renew(self, seen: str | None) -> None:
        """Log in again unless another thread already replaced the token ``seen``."""
        with self._auth_lock:
            if self._client.headers.get("Authorization") == seen:
                self._login()

    def _send(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            resp = self._client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            # Checked BEFORE the generic branch: a timeout is a subclass of
            # httpx.HTTPError, and answering it with "check connectivity" sends
            # the operator to diagnose a network that is answering fine on every
            # other endpoint of the same session.
            raise VeeamApiError(
                f"{method} {path} timed out after {self._target.timeout:g}s. The "
                f"server accepted the connection and then did not answer in "
                f"time, so this is not a connectivity fault \u2014 other endpoints "
                f"on this session may still respond normally. On large "
                f"installations /jobs and /sessions can exceed any client budget "
                f"even when asked for a single record. Raise 'timeout' for this "
                f"target in config.yaml to allow longer; if that expires too, "
                f"the endpoint is the bottleneck, not this client.",
                path=path,
                timed_out=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise VeeamApiError(
                f"Transport error on {method} {path}: {exc}. Check connectivity.",
                path=path,
            ) from exc
        return resp

    def _parse(self, resp: Any, method: str, path: str) -> Any:
        if not (200 <= resp.status_code < 300):
            raise VeeamApiError(
                _teaching_message(resp.status_code, path, resp.text),
                status_code=resp.status_code,
                path=path,
            )
        read = method.upper() == "GET"
        if not resp.content and not read:
            return {}
        try:
            data = resp.json() if resp.content else None
        except (ValueError, RecursionError):
            if not read:
                raise httpx.RemoteProtocolError(
                    "Invalid write response. Verify the operation before retrying."
                ) from None
            raise VeeamApiError(
                "Invalid JSON response. Check the API endpoint and any proxy or login page.",
                status_code=resp.status_code, path=path,
            ) from None
        if data is None and read:
            raise VeeamApiError(
                "Expected JSON data, received an empty or null response.",
                status_code=resp.status_code, path=path,
            )
        return data

    def get(self, path: str, **kwargs: Any) -> Any:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        return self.request("POST", path, **kwargs)

    def close(self) -> None:
        self._client.headers.pop("Authorization", None)
        self._client.close()


class ConnectionManager:
    """Manages connections to multiple Veeam VBR targets with session reuse."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._connections: dict[str, VeeamConnection] = {}

    @classmethod
    def from_config(cls, config: AppConfig | None = None) -> ConnectionManager:
        cfg = config or load_config()
        return cls(cfg)

    def connect(self, target_name: str | None = None) -> VeeamConnection:
        """Connect to a target by name, or the default target."""
        target = (
            self._config.get_target(target_name)
            if target_name
            else self._config.default_target
        )
        cached = self._connections.get(target.name)
        if cached is not None:
            return cached
        conn = VeeamConnection(target)
        self._connections[target.name] = conn
        return conn

    def disconnect(self, target_name: str) -> None:
        conn = self._connections.pop(target_name, None)
        if conn is not None:
            conn.close()

    def disconnect_all(self) -> None:
        for name in list(self._connections):
            self.disconnect(name)

    def list_targets(self) -> list[str]:
        return [t.name for t in self._config.targets]

    def list_connected(self) -> list[str]:
        return list(self._connections.keys())
