# Security Policy

## Disclaimer

Community-maintained open-source project. **Not affiliated with, endorsed by, or
sponsored by Veeam Software.** "Veeam" is a trademark of its owner. Source is
publicly auditable under the MIT license.

## Reporting Vulnerabilities

Report privately via a GitHub Security Advisory on
[github.com/AIops-tools/Veeam-AIops](https://github.com/AIops-tools/Veeam-AIops/security/advisories)
or email zhouwei008@gmail.com. Please do not open public issues for security
reports.

## Security Design

### Credential Management
- `init` / `secret set` store target passwords encrypted in
  `~/.veeam-aiops/secrets.enc` (Fernet + scrypt, mode 600). The package persists
  salt/ciphertext, not the master password. Legacy plaintext environment/.env
  input remains supported for migration and is outside that storage guarantee.
- Supply the master password through the deployment's supported runtime secret
  injection. Do not embed it in MCP client JSON, tracked files or shared logs;
  client configs/backups can persist plaintext independently of the encrypted store.
- Target login uses a short-lived OAuth bearer held by the HTTP client in memory.
  Config YAML stores connection metadata, not target passwords or master keys.

### Governed Operations
Every MCP tool runs through the bundled `@governed_tool` harness
(`veeam_aiops.governance`):
- **Audit** — calls logged to a local SQLite DB when storage is available under `~/.veeam-aiops/`
  (relocatable via `VEEAM_AIOPS_HOME`), agent-attributed, secret-redacted.
- **Token/runaway budget** — hard ceilings (`VEEAM_MAX_TOOL_CALLS` /
  `VEEAM_MAX_TOOL_SECONDS`) plus an on-by-default guard that trips a tight
  poll/retry loop, preventing unbounded API consumption (e.g. polling a slow
  session).
- **Risk tier** — a descriptive label on each audit row derived from
  `risk_level`; it gates nothing. `VEEAM_AUDIT_APPROVED_BY` /
  `VEEAM_AUDIT_RATIONALE` are optional annotations recorded on the row, never
  required and never blocking.
- **Undo-token recording** — reversible writes (job start/stop, enable/disable)
  record an inverse descriptor so a change can be rolled back.

### Destructive Operations
`job stop` and `restore start` require double confirmation at the CLI layer and
support `--dry-run`. The VM restore is irreversible (overwrites/creates a VM),
tagged `risk_level=high`, and records no undo token.

### SSL/TLS Verification
`verify_ssl` defaults to true; disable only for self-signed lab certificates.

### Prompt-Injection Protection
All Veeam-API-returned text (job names, session results, descriptions) is passed
through a `sanitize()` truncate + control-character strip before reaching the
agent.

### Network Scope
Runtime REST calls target configured VBR endpoints. Installation resolves packages
from package registries. No webhooks, post-install scripts or installed background
services. Optional metadata-only local logging is described below.

## Static Analysis

```bash
uvx bandit -r veeam_aiops/
uv run ruff check .
```

## Supported Versions

The latest released version receives security fixes. This is a preview (0.x);
pin a version in production.

## Audit availability and telemetry

Real writes first commit a `pending` audit intent. If audit storage is unavailable,
the upstream write does not start. If finalization fails after an upstream call,
the intent stays visible and further writes in that process are blocked. Check
that the process is no longer executing and verify server state before calling
`AuditEngine.reconcile_pending(audit_id)` to mark the intent `unknown`.

Reads and dry-run previews continue when audit storage fails, with a warning
rather than a durable row. New audit rows store outcome summaries instead of
full business responses; older rows and rotated archives are not rewritten
automatically. Parameter redaction still follows each tool's
`sensitive_params`. `AIOPS_WORKFLOW_ID` supplies a correlation ID, and optional
`AIOPS_TELEMETRY=1` emits metadata-only JSON logs. `AuditEngine.health()`
reports availability, write blocking, failure count, and pending intent count.
On POSIX the rotation lock spans processes; on Windows it is process-local.
