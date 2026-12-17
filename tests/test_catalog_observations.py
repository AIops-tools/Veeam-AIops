"""Malformed collections and bounded re-observation of an empty ranking catalog."""
import pytest
from footprint_fixtures import RouteFake, ranking_routes

from veeam_aiops.ops._paging import IncompleteCollection, fetch_all
from veeam_aiops.ops.ranking import storage_ranking


@pytest.mark.parametrize("payload", [{}, {"data": None}, {"data": {}}, None, "html",
                                     {"data": [None]}])
def test_invalid_collection_does_not_become_empty(payload):
    class Conn:
        def get(self, path, **kwargs):
            return payload
    with pytest.raises(IncompleteCollection, match="collection"):
        fetch_all(Conn(), "/api/v1/backups")


def test_explicit_empty_collection_is_still_a_valid_list_read():
    assert fetch_all(RouteFake({"/api/v1/backups": []}), "/api/v1/backups") == []


def test_transient_empty_catalog_reobserved_with_same_revision_and_params():
    routes = ranking_routes()
    original = routes["/api/v1/backups"]
    calls = []
    def catalog(params, headers):
        calls.append((params, headers))
        return [] if len(calls) == 1 else original
    routes["/api/v1/backups"] = catalog
    out = storage_ranking(RouteFake(routes))
    assert out["backupsTotal"] == 2
    assert out["catalogRead"]["attempts"] == 2
    assert out["catalogRead"]["initiallyEmpty"] is True
    assert out["catalogRead"]["warning"]
    assert calls[0] == calls[1]


def test_repeated_empty_catalog_has_distinct_diagnostic_and_no_scan():
    conn = RouteFake({"/api/v1/backups": []})
    with pytest.raises(IncompleteCollection, match="two valid empty") as exc:
        storage_ranking(conn)
    assert "1.3-rev2" in str(exc.value)
    assert "cause is not established" in str(exc.value)
    assert len(conn.calls_to("/api/v1/backups")) == 2


def test_nonempty_catalog_does_not_gain_extra_read():
    conn = RouteFake(ranking_routes())
    out = storage_ranking(conn)
    assert out["catalogRead"] == {"attempts": 1, "initiallyEmpty": False, "warning": None}
    assert len(conn.calls_to("/api/v1/backups")) == 1


def test_malformed_catalog_is_not_retried_or_scanned():
    conn = RouteFake({"/api/v1/backups": {"unexpected": "body"}})
    with pytest.raises(IncompleteCollection):
        storage_ranking(conn)
    assert len(conn.calls_to("/api/v1/backups")) == 1


def test_malformed_negative_control_does_not_prove_filter_honoured():
    from veeam_aiops.ops import _backup_files as bf
    from veeam_aiops.ops.footprint import _filter_check
    session = bf.Session(RouteFake({"/api/v1/restorePoints": {}}), {"revision": "1.3-rev2"})
    assert _filter_check(session) == "unknown"


@pytest.mark.parametrize("mode", ["recover", "empty", "malformed"])
def test_cli_catalog_outcome_and_json_separation(monkeypatch, mode):
    import json

    from typer.testing import CliRunner

    from veeam_aiops.cli import app
    from veeam_aiops.cli import backup as cli

    routes = ranking_routes()
    original = routes["/api/v1/backups"]
    attempts = 0
    def catalog(params, headers):
        nonlocal attempts
        attempts += 1
        if mode == "malformed":
            return {"unexpected": "body"}
        return original if mode == "recover" and attempts == 2 else []
    routes["/api/v1/backups"] = catalog
    monkeypatch.setattr(cli, "get_connection", lambda target=None: (RouteFake(routes), None))
    result = CliRunner().invoke(app, ["backup", "ranking", "--json"])
    if mode == "recover":
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["catalogRead"]["initiallyEmpty"] is True
        assert "Initial catalog was empty" in result.stderr
    else:
        assert result.exit_code == 1
        assert "collection" in result.output or "two valid empty" in result.output
