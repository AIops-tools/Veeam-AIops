"""Protocol-level results after governance has recorded a dictionary outcome."""
import asyncio
import json
import sqlite3

import httpx
import pytest

from veeam_aiops.governance.audit import reset_engine
from veeam_aiops.governance.budget import reset_budget
from veeam_aiops.mcp_server.server import mcp
from veeam_aiops.mcp_server.tools import backups


@pytest.mark.parametrize("mode", [
    "failure", "unknown", "unknown-result", "success", "nested-error", "null-error"])
def test_governed_dictionary_result_and_audit_agree(monkeypatch, tmp_path, mode):
    monkeypatch.setenv("VEEAM_AIOPS_HOME", str(tmp_path))
    reset_engine()
    reset_budget()
    def ranking(*args, **kwargs):
        if mode == "failure":
            raise ValueError("two valid empty catalog reads; no ranking calculated")
        if mode == "unknown":
            raise httpx.ReadTimeout("synthetic timeout")
        if mode == "unknown-result":
            return {"outcomeUnknown": True}
        return {"items": [{"error": "per-item observation"}]} if mode == "nested-error" else {
            "items": [], "error": None}
    monkeypatch.setattr(backups, "_get_connection", lambda target=None: object())
    monkeypatch.setattr(backups.ranking, "storage_ranking", ranking)
    try:
        result = asyncio.run(mcp.call_tool("backup_storage_ranking", {}))
        failure = mode in ("failure", "unknown", "unknown-result")
        assert result.is_error is failure
        assert result.model_dump(by_alias=True)["isError"] is failure
        payload = json.loads(result.content[0].text)
        if mode in ("unknown", "unknown-result"):
            assert payload["outcomeUnknown"] is True
        with sqlite3.connect(tmp_path / "audit.db") as db:
            statuses = db.execute("SELECT status FROM audit_log").fetchall()
        expected = "unknown" if mode in ("unknown", "unknown-result") else (
            "error" if failure else "ok")
        assert statuses == [(expected,)]
    finally:
        reset_engine()
        reset_budget()


@pytest.mark.parametrize("mode", ["failure", "success"])
def test_stdio_client_receives_failure_flag(monkeypatch, tmp_path, mode):
    import os
    import sys

    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    program = '''
import sys
from veeam_aiops.mcp_server.server import mcp
from veeam_aiops.mcp_server.tools import backups
backups._get_connection = lambda target=None: object()
def ranking(*args, **kwargs):
    if sys.argv[1] == "failure":
        raise ValueError("two valid empty catalog reads; no ranking calculated")
    return {"items": []}
backups.ranking.storage_ranking = ranking
mcp.run(transport="stdio")
'''
    async def call():
        params = StdioServerParameters(command=sys.executable, args=["-c", program, mode],
                                       env={**os.environ, "VEEAM_AIOPS_HOME": str(tmp_path)})
        with open(os.devnull, "w") as log:
            async with stdio_client(params, errlog=log) as (reader, writer):
                async with ClientSession(reader, writer) as client:
                    await client.initialize()
                    return await client.call_tool("backup_storage_ranking", {})
    result = asyncio.run(call())
    assert result.is_error is (mode == "failure")
    payload = json.loads(result.content[0].text)
    assert ("error" in payload) is (mode == "failure")
    with sqlite3.connect(tmp_path / "audit.db") as db:
        assert db.execute("SELECT status FROM audit_log").fetchall() == [(
            "error" if mode == "failure" else "ok",)]
