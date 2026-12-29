<!-- mcp-name: io.github.AIops-tools/veeam-aiops -->

# Veeam AIops

> **Audit availability:** Real writes require a committed `pending` audit row and stop before contacting the platform if storage is unavailable. Reads and previews may continue with a warning; new audit rows store outcome summaries rather than full responses.

> **Disclaimer**: Community-maintained open-source project. **Not affiliated with, endorsed by, or sponsored by Veeam Software.** "Veeam" is a trademark of its owner. MIT licensed.

AI-powered Veeam Backup & Replication operations with a **built-in governance
harness** — unified audit log, policy engine, token/runaway budget guard,
undo-token recording, and descriptive risk tiers. Self-contained: no
external dependencies beyond `httpx` and the MCP SDK. Coverage is not yet full
coverage of every Veeam operation.

> **Verification status**: the test suite is mock-based; selected CLI/REST reads
> were validated against Veeam B&R 13.1.1.18; selected later CLI and MCP
> ranking cases also have scoped reporter live coverage. MCP lifecycle, writes,
> restore safety and the 0.20.4 protocol fix lack new live verification. See
> [docs/VERIFICATION.md](docs/VERIFICATION.md).

## What works

- **CLI** (`veeam-aiops ...`): `init`, `overview`, `job list/get/start/stop/retry/enable/disable`, `restore list-points/start`, `repository list/get/state`, `session list/get/log/stop`, `backup list/objects/usage/ranking`, `diagnose job-failures/repo-capacity`, `infra servers/proxies`, `secret set/list/rm/migrate/rotate-password`, `doctor`, `mcp`.
- **MCP server** (`veeam-aiops mcp` or `veeam-aiops-mcp`): **27 tools** (19 read, 8 write), every one wrapped with the bundled `@governed_tool` harness.
- **Diagnostics / RCA** (read-only): `diagnose job-failures` triages recent job sessions — flags every Failed/Warning run and categorizes the likely cause (repository full, source/guest unreachable, credential/VSS failure, retry exhaustion), citing the session result + matched error substring; `diagnose repo-capacity` flags repositories under the free-space thresholds (<15% warn, <10% critical). Both cite the measured number that tripped each finding, worst-first.
- **Encrypted credentials**: passwords live in an encrypted store `~/.veeam-aiops/secrets.enc` (Fernet + scrypt) for credentials created with `init` / `secret set`. Unlock with a master password from `VEEAM_AIOPS_MASTER_PASSWORD` (MCP/CI) or an interactive prompt (CLI).
- **Reversibility**: write ops with a clean inverse (job start/stop/retry, enable/disable) record an inverse undo descriptor; the irreversible VM restore declares none and is tagged `high` risk.
- **Async sessions**: Veeam jobs and restores run as sessions — poll progress with `session list` / `session get` / `session log` (the runaway budget guard prevents poll loops from running away).

## What this tool does, and does not, decide

It delivers Veeam Backup & Replication operations — reads and writes —
through the mandatory governance path. It does **not**
decide whether a write is allowed to happen. That is the agent's judgement, or
the permission of the Veeam account you connect it with: give that account a
read-only or restricted role on the VBR server and the writes fail at the
server — the place that actually owns the permission.

Authorization is decided by the calling agent/client and enforced by VBR account
permissions. The harness enforces audit intent, budgets and applicable undo; it
does not grant approval. MCP provides dry-run without the CLI's interactive
confirmation. Real writes need a durable pending audit intent before dispatch;
reads/previews warn if their audit cannot be persisted. Reversible writes
capture prior state and record an inverse where supported.

> Each tool declares a `risk_level`, kept in agreement with its `[READ]`/`[WRITE]`
> documentation tag by a test, and carried into the audit row as a descriptive
> tier — so a reviewer can see at a glance that a row was a high-risk restore. It
> is a label, not a gate.

Running a smaller / local model? See
[agent-guardrails.md](skills/veeam-aiops/references/agent-guardrails.md) — it lists
the guardrails this tool now enforces for you (so you don't spend prompt budget
restating them) and gives a ready-made system prompt for what's left.

## Quick start

### As a Claude Code plugin

One install gives an agent both the skill and the MCP server:

```
/plugin marketplace add AIops-tools/marketplace
/plugin install veeam-aiops@aiops-tools
```

The MCP server is fetched with [uv](https://docs.astral.sh/uv/) and pinned to the
package version this plugin declares, so an audit row can be traced back to the
code that wrote it. Credentials are still configured with `veeam-aiops init` — see below.

### As an OpenClaw plugin

The same bundle is published on [ClawHub](https://clawhub.ai/plugins), where one
install delivers the skill and its MCP server together:

```bash
openclaw plugins install clawhub:@zw008/veeam-aiops
openclaw skills info veeam-aiops          # expect: Visible to model: yes
```

Restart the OpenClaw gateway afterwards so it loads the plugin. The MCP server is
fetched with [uv](https://docs.astral.sh/uv/), pinned to this exact release, so
`uvx` has to be on `PATH` — without it the skill still installs but reports
`Visible to model: no`. Credentials are configured exactly as below.

### As a CLI or standalone MCP server

```bash
uv tool install veeam-aiops
veeam-aiops init        # interactive wizard: connection details + encrypted password
veeam-aiops doctor      # verify config, encrypted store, connectivity
```

`init` writes `~/.veeam-aiops/config.yaml` (non-secret connection details) and
stores the login password **encrypted** in `~/.veeam-aiops/secrets.enc`. Example
config it produces:

```yaml
targets:
  - name: vbr-lab
    host: 10.0.0.20
    username: "DOMAIN\\backup-admin"
    port: 9419
    verify_ssl: true           # verify the VBR certificate by default
    timeout: 30                # seconds per request; raise for large estates
```

> On a large VBR installation the `/jobs` and `/sessions` endpoints can take far
> longer than the rest of the API — a live 13.1 environment did not answer a
> single-record `/jobs` query inside 120 s while repositories answered in under
> 3 s. `timeout` lets you give those endpoints longer. It does not make a slow
> endpoint fast: if a raised budget also expires, the endpoint is the
> bottleneck, not this client. The same holds for `/backups/{id}/backupFiles`,
> which `backup ranking` reads once per backup: a 123-backup 13.1 estate needed
> `timeout: 300` for a complete ranking, and a backup that times out is flagged
> (`timedOut`) with this advice rather than silently left out. Scope the ranking
> (`--backup`, `--repository`) when you need part of the estate quickly.

For non-interactive use, supply `VEEAM_AIOPS_MASTER_PASSWORD` through your
client/deployment's supported runtime secret injection or process environment.
The package reads this value; it does not implement a secret-manager integration.
Avoid putting a literal master password in client JSON, shell history, tracked
files or logs. Client configs/backups may store it in plaintext independently
of the encrypted target-password store. See the
[setup guide](skills/veeam-aiops/references/setup-guide.md) for the launch example.

### Managing secrets

```bash
veeam-aiops secret set vbr-lab            # prompts hidden for the password
veeam-aiops secret list                   # names only, values never shown
veeam-aiops secret rm vbr-lab
veeam-aiops secret rotate-password        # re-encrypt under a new master password
veeam-aiops secret migrate                # import legacy plaintext .env, then archives it
```

Migrating from an old `~/.veeam-aiops/.env` (legacy `VEEAM_<TARGET>_PASSWORD`
vars)? Run `veeam-aiops secret migrate`; the old `.env` is renamed to
`.env.migrated`. The plaintext env var is still honoured as a fallback (with a
deprecation warning) for a smooth transition.

## Audit & safety

All operations enter the local governance/audit path under `~/.veeam-aiops/`
(relocatable via `VEEAM_AIOPS_HOME`). Real writes require durable pending intent;
reads/previews warn on audit failure. Authorization remains external; the
token/runaway budget guard is a safety backstop (not an authorization gate) that
stops a stuck agent from burning unbounded calls, and each row carries a
descriptive risk tier that gates nothing. Destructive CLI commands (`job stop`,
`session stop`, `restore start`) require double confirmation and support `--dry-run`.
API-returned text is run through a prompt-injection sanitizer.

## Contributing & feature requests

Coverage is intentionally focused. **Missing a device, action, or feature you need?** Open an issue or pull request at [github.com/AIops-tools/Veeam-AIops](https://github.com/AIops-tools/Veeam-AIops/issues) — feature requests, contributions, and comments are all welcome.

License: MIT.

An initially empty ranking catalog is read once more using the same connection
and REST revision. `catalogRead` exposes attempts, initiallyEmpty and warning;
a recovered result is a separate observation, not a consistent snapshot. Two
empty reads abort ranking with diagnostic guidance. Malformed collection bodies
are errors, never empty inventories. CLI warnings use stderr, preserving JSON
stdout. This does not establish why the live intermittent catalog was empty.

MCP top-level dictionary errors and outcomeUnknown=true now set isError=true.
Read the preserved payload to distinguish a confirmed error from an unknown
outcome; an unknown write is not safe to blindly retry. Nested per-item error
observations do not fail an otherwise successful envelope. The intermittent
upstream empty-catalog cause remains unconfirmed.

## Sensitive credential input

`veeam-aiops secret set <target>` keeps the existing hidden terminal prompt.
For automation, provide the credential through redirected standard input:

```bash
veeam-aiops secret set primary --stdin < /protected/path/credential.txt
```

Inject `VEEAM_AIOPS_MASTER_PASSWORD` through your existing runtime secret mechanism when
running noninteractively; stdin carries the target credential, not the master
password. Input is bounded to 65,536 characters and removes exactly one final
LF or CRLF, preserving all other whitespace. Protect and manage any source
file separately. Python text-stream decoding can normalize source line endings.
`--value` remains compatible but warns on stderr because a
command-line value can appear in shell history or process listings.

The store encrypts `secrets.enc`; this does not erase legacy `.env`/`.env.migrated`,
client-configuration files, backups, or other plaintext copies. Review and
remove those copies under your own retention procedure after verification.
