"""``veeam-aiops backup ...`` sub-commands."""

from __future__ import annotations

import json

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from veeam_aiops.cli._common import TargetOption, audited, cli_errors, get_connection
from veeam_aiops.ops import backups, footprint, ranking

backup_app = typer.Typer(help="Stored backup operations.", no_args_is_help=True)
console = Console()


@backup_app.command("list")
@cli_errors
@audited
def backup_list(target: TargetOption = None) -> None:
    """List stored backups (id, name, type, creationTime)."""
    conn, _ = get_connection(target)
    rows = backups.list_backups(conn)
    table = Table(title="Veeam Backups")
    for col in ("id", "name", "type", "creationTime"):
        table.add_column(col)
    for r in rows:
        table.add_row(r["id"], r["name"], r["type"], r["creationTime"])
    console.print(table)


@backup_app.command("objects")
@cli_errors
@audited
def backup_objects(backup_id: str, target: TargetOption = None) -> None:
    """List the protected objects (VMs/agents) inside a stored backup."""
    conn, _ = get_connection(target)
    rows = backups.list_backup_objects(conn, backup_id)
    table = Table(title=f"Backup objects ({backup_id})")
    for col in ("id", "name", "type", "objectId"):
        table.add_column(col)
    for r in rows:
        table.add_row(r["id"], r["name"], r["type"], r["objectId"])
    console.print(table)


def _gib(value: int | None) -> str:
    return "-" if value is None else f"{value / 1024**3:,.1f}"


@backup_app.command("usage")
@cli_errors
@audited
def backup_usage(
    name: str = typer.Argument(..., help="Protected object name as Veeam shows it."),
    as_json: bool = typer.Option(False, "--json", help="Print the full payload as JSON."),
    target: TargetOption = None,
) -> None:
    """Backup storage one VM/agent consumes, per backup (needs VBR 12.3+)."""
    conn, _ = get_connection(target)
    out = footprint.object_storage_usage(conn, name)
    if as_json:
        console.print_json(json.dumps(out))
        return
    if not out["found"]:
        console.print(f"[yellow]No protected object named '{name}'.[/] "
                      f"Candidates: {', '.join(out['candidates']) or 'none'}")
        raise typer.Exit(1)
    table = Table(title=f"Backup storage for '{name}' (GiB)")
    for col in ("machine", "backup", "repository", "points", "stored", "full", "incr",
                "shared", "unattr.", "retention"):
        table.add_column(col, overflow="fold")
    for m in out["machines"]:
        for b in m["backups"]:
            ret = b["retention"]
            table.add_row(
                m["identity"], b["backupName"] or b["backupId"],
                b["repositoryName"] or b["repositoryId"] or "-", str(b["restorePoints"]),
                _gib(b["storedBytes"]), _gib(b["fullBytes"]), _gib(b["incrementalBytes"]),
                _gib(b["sharedStoredBytes"]), _gib(b["unattributedStoredBytes"]),
                f"{ret['quantity']} {ret['type']}" if ret["quantity"] is not None else "-",
            )
        for bad in m["unreadableBackups"]:
            console.print(f"[yellow]Unreadable backup {bad['backupId']}: {bad['error']}[/]")
    console.print(table)
    if out["totals"] is None:
        console.print("[yellow]Totals withheld — restore points could not be attributed "
                      "to one machine (see caveats).[/]")
    else:
        console.print(f"Total stored: {_gib(out['totals']['storedBytes'])} GiB "
                      f"(REST {out['apiRevision']['revision']})")
    for caveat in out["caveats"]:
        console.print(f"[dim]• {caveat}[/]")


@backup_app.command("ranking")
@cli_errors
@audited
def backup_ranking(
    limit: int = typer.Option(20, "--limit", help="Rows to show (1-500)."),
    max_backups: int = typer.Option(100, "--max-backups", help="Backups to scan (1-1000)."),
    backup: list[str] | None = typer.Option(
        None, "--backup",
        help="Rank only this backup (id or name; a backup is named after its job). Repeatable."),
    repository: str | None = typer.Option(
        None, "--repository", help="Rank only backups stored in this repository (id or name)."),
    concurrency: int = typer.Option(
        ranking.DEFAULT_CONCURRENCY, "--concurrency",
        help="Backups read in parallel (1-8, default 1). Unmeasured on a real VBR: "
             "parallel reads load the same server and can push reads past 'timeout'."),
    as_json: bool = typer.Option(False, "--json", help="Print the full payload as JSON."),
    target: TargetOption = None,
) -> None:
    """Protected objects ranked by backup storage consumed, largest first."""
    conn, _ = get_connection(target)
    # Progress goes to stderr: a long scan must not look hung, and --json output
    # on stdout must stay parseable.
    err = Console(stderr=True)
    out = ranking.storage_ranking(
        conn, limit=limit, max_backups=max_backups, backups=backup, repository=repository,
        concurrency=concurrency,
        progress=lambda done, total, label: err.print(
            f"[dim]scanned {done}/{total} backups ({escape(label)})[/]", highlight=False),
    )
    if out.get("catalogRead", {}).get("warning"):
        err.print(out["catalogRead"]["warning"], markup=False)
    if as_json:
        console.print_json(json.dumps(out))
        return
    table = Table(title="Backup storage ranking (GiB)")
    for col in ("rank", "name", "stored", "files", "backups"):
        table.add_column(col, overflow="fold")
    for row in out["objects"]:
        table.add_row(str(row["rank"]), row["name"] or row["identity"], _gib(row["storedBytes"]),
                      str(row["files"]), ", ".join(row["backups"]))
    console.print(table)
    _ranking_summary(out)


def _ranking_summary(out: dict) -> None:
    console.print(
        f"{out['returned']} of {out['objectsTotal']} objects; scanned "
        f"{out['backupsScanned']} of {out['backupsInScope']} backups in scope "
        f"({out['backupsTotal']} on the server). Shared: "
        f"{_gib(out['sharedStoredBytes'])} GiB, ownerless (per-job chain files): "
        f"{_gib(out['ownerlessStoredBytes'])} GiB, owner not found: "
        f"{_gib(out['unmatchedOwnerStoredBytes'])} GiB (none charged). Owner resolved "
        f"by lookup: {_gib(out['recoveredOwnerStoredBytes'])} GiB (charged)."
    )
    if out["scoped"]:
        console.print(f"[yellow]SCOPED: ranks the {out['backupsInScope']} selected "
                      f"backups only, not the environment.[/]")
    if out["backupsTruncated"]:
        # A ranking of a subset is a valid ranking of that subset and nothing
        # more. Reported on issue #2: raising the scan from 5 to 10 backups put
        # a 38 TiB object at the top that the smaller scan never saw.
        console.print(
            f"[yellow]PARTIAL: ranks only the {out['backupsScanned']} backups "
            f"scanned, not all {out['backupsInScope']} in scope. Raise --max-backups "
            f"to {out['backupsInScope']} for a complete ranking.[/]"
        )
    for bad in out["unreadableBackups"]:
        console.print(f"[yellow]Unreadable backup {escape(bad['backupName'])}: "
                      f"{escape(bad['error'])}[/]")
    timed_out = sum(1 for bad in out["unreadableBackups"] if bad["timedOut"])
    if timed_out:
        console.print(
            f"[yellow]{timed_out} backup(s) timed out and are missing from every total. "
            f"Raise 'timeout' for this target in config.yaml (a 123-backup VBR 13.1 "
            f"estate needed 300 s where the default is 30 s), or lower --concurrency "
            f"if reads ran in parallel, and rerun.[/]"
        )
    for owner in out["unmatchedOwners"]:
        where = owner["objectName"] or "-"
        console.print(f"[dim]Owner {escape(owner['ownerId'] or '-')} "
                      f"({_gib(owner['storedBytes'])} GiB in "
                      f"{escape(', '.join(owner['backupNames']))}): "
                      f"{escape(owner['resolution'])}, object {escape(where)}[/]")
    if out["unmatchedOwnersTruncated"]:
        console.print(f"[dim]… {out['unmatchedOwnersTotal'] - len(out['unmatchedOwners'])} "
                      f"more owner ids not shown (largest first); see --json.[/]")
    for caveat in out["caveats"]:
        console.print(f"[dim]• {caveat}[/]")
