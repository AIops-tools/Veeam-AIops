# Live verification status

## Reporter follow-up on storage ranking — v0.20.8 (2026-12-29 UTC)

The [operator's report](https://github.com/AIops-tools/Veeam-AIops/issues/2#issuecomment-8196419701)
covers bounded read-only checks. The operator verified the persistent MCP
server version through initialization and ran the installed CLI outside the
checkout with the same service identity, environment and target configuration.

| Pass | CLI at concurrency 1 and 2 | HTTPS MCP | What this establishes |
|---|---|---|---|
| First | Each run withheld ranking totals after two well-formed but empty catalog responses. | A separate call succeeded. | The calls cannot establish parity or explain the empty responses. |
| Second | Both runs succeeded with JSON on stdout and progress on stderr. | Succeeded. | The selected scope, complete object results, accounting and negotiated REST revision matched across all three calls. No truncation, unreadable backups or timeouts were reported. |

Every successful ranking reported `catalogRead.attempts=1`,
`initiallyEmpty=false` and `warning=null`. A controlled read against a
nonexistent target returned `isError=true` through the deployed MCP server.
Two live cases remain unverified.

- A ranking that encounters two empty catalog reads on MCP should return
  `isError=true` and the diagnostic without totals.
- A ranking that recovers on the second read should report
  `attempts=2`, `initiallyEmpty=true` and a warning.

The intermittent empty response remains unexplained. These separate
observations do not establish an atomic snapshot, full-estate coverage,
benchmark results or a current VBR build. The operator did not inject faults,
force timeouts or restart services during the ranking checks.

## Response integrity — v0.20.8 (2026-12-29)

Reject empty, null or undecodable JSON reads with an explicit API error. Keep legitimate empty write acknowledgements. Route malformed nonempty write responses through the existing uncertain-outcome path.

Local regressions in `tests/test_response_integrity.py` exercise HTTPX response decoding with a mock transport. The operator's ranking checks above did not exercise malformed JSON or lost write responses. The local checks cover the tested paths and do not validate every upstream response schema.

References include [HTTP 204 semantics](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.3.5), [JSON syntax](https://www.rfc-editor.org/rfc/rfc8259.html#section-2). The decision to require data for a JSON read is a client contract.

This document records what has and has not been validated against a real Veeam
Backup & Replication server, so the maturity claim is auditable.

## Current status: partial live validation

The automated test suite remains mock-based. An independent operator ran the
**CLI → REST API** path against a production Veeam Backup & Replication
**13.1.1.18** server on **2026-09-12–13**, using `veeam-aiops` **0.13.1** and
then **0.15.2**. The observations below come from
[issue #2](https://github.com/AIops-tools/Veeam-AIops/issues/2); they do not
validate every tool, the MCP + LLM path, writes, restore safety, or later
releases. Later reports in issue #2 cover selected ranking paths through
0.20.8. Their scope and limitations are recorded separately from the original
storage checks and the authentication follow-up in issue #3.

### What the live run established

- Authentication, `doctor`, repository list/state/capacity diagnosis, proxy and
  server inventory, and one VM's `backup usage` completed. That VM reported
  7 restore points, 38,416.9 GiB stored, 0 shared and 0 unattributed; its
  derived average incremental change rate was about 9.39%. The reporter did
  **not** establish that every byte value matched the VBR console.
- `/backupFiles` pagination reached at least `skip=1800` with HTTP 200. With a
  per-target timeout of 300 seconds, a full ranking scan completed for all
  **123 backups visible to that API account**, reporting 4,246 objects and
  0 unreadable backups. It took **21m 10s**. A 100-backup scan was explicitly
  partial and changed the ranking materially.
- That scan reported 3,214 ownerless files and **one 5 MiB unmatched-owner
  file**. The ownerless bytes were kept separate from per-VM charges. The
  unmatched owner was investigated but its cause and the 0.16.0 lookup-based
  resolution have **not** been confirmed on the live server.
- `/jobs?skip=0&limit=1` and `/sessions?skip=0&limit=1` each timed out after
  120 seconds in a direct authenticated HTTPX test. `job list`, `session list`,
  `diagnose job-failures`, and the corresponding parts of `overview` therefore
  did **not** pass in that environment. Other endpoints on the same server
  responded, so this observation does not establish a general connection
  failure.

Separately, [issue #3](https://github.com/AIops-tools/Veeam-AIops/issues/3)
reported an expired OAuth token in a persistent MCP server. On **2026-11-30
(Asia/Shanghai)**, [the reporter tested installed 0.20.0 directly from Python](https://github.com/AIops-tools/Veeam-AIops/issues/3#issuecomment-7263752469)
against a real VBR endpoint, bypassing the MCP/LLM presentation layer. Forced
proactive renewal passed. Forced reactive renewal (no local expiry deadline,
deliberately invalid bearer) failed twice: the inherited bearer reached
`/api/oauth2/token`, which returned 401. A diagnostic subclass stripping the
header completed GET 401 → login 200 → retry 200. This did not test natural
token expiry or deploy a production fix; the VBR version was not stated in
that follow-up.

The 0.20.1 fix strips Authorization only from the token request via
HTTPX request authentication, preserving shared headers during renewal. Four
regression cases use real HTTPX header merging with a rejecting MockTransport:
reactive/proactive renewal crossed with successful/refused login. All four
fail on the pre-fix code. Existing barrier-based concurrent renewal tests cover
single-login deduplication. Two additional regression cases use a real local HTTP server and verify the
absence of Authorization on token requests and the new bearer on retries.
Initial status before the December 4 reporter validation below: this fix was
**not yet live-verified**;
persistent MCP operation through natural token expiry remains unverified.

## What the mock suite guarantees

Every module imports; the CLI builds; every MCP tool carries the
`@governed_tool` harness marker; write tools record the correct inverse undo
descriptor against a mocked REST client; the RCA heuristics
(`job_failure_rca`, `repository_capacity_rca`) are unit-tested against synthetic
session and repository telemetry.

On its own, the mock suite does **not** prove that the VBR REST API's field
names, enum values (session results, job states), or pagination behave as
modelled. The live observations above cover only the named paths and build.

## Prerequisites for a live run

A reachable Veeam Backup & Replication server with the REST API enabled, and a
**non-production** backup job you may run and inspect. Create a least-privilege
API account. Never verify restore operations against production data.

```bash
uv tool install veeam-aiops
veeam-aiops init      # encrypted secret store, TLS verify on by default
```

## Checklist

### 1. Connectivity
- [x] `veeam-aiops doctor` → authenticates against the live REST endpoint
      (VBR 13.1.1.18, package 0.13.1; issue #2).

### 2. Reads return real, well-shaped data
- [x] Repository list/state and `diagnose repo-capacity` complete; proxies
      and servers return inventory (VBR 13.1.1.18, package 0.13.1; issue #2).
- [x] `backup usage` returns one VM's storage breakdown and `/backupFiles`
      pagination reaches at least `skip=1800` (same run; issue #2). This does
      not establish console-level byte reconciliation.
- [x] `backup ranking` scans 123/123 API-visible backups with 0 unreadable
      backups after raising the per-target timeout to 300 seconds (package
      0.15.2; issue #2). One unmatched-owner file remains unresolved.
- [ ] Job / session / repository listings match what the VBR console shows.
- [ ] `veeam-aiops diagnose job-failures` → against a job you deliberately
      failed, confirm the session is flagged and the cause category matches the
      real failure reason (repository full / source unreachable / credential or
      VSS failure / retry exhaustion).
- [ ] `veeam-aiops diagnose repo-capacity` → the reported free% matches the
      console's repository free space.
- [ ] **Paging** (needs a collection over 200 items — restore points get there
      fastest): `restore list-points --limit 300` returns 300 with `truncated`
      true, newest first, matching the console's order; `job list` /
      `repository list` on an estate with more than 200 of either returns all of
      them. Record what the server does under the pinned `x-api-version:
      1.1-rev1` with no `limit` — that default is undocumented.
- [ ] `backup objects <id>` on a job with more than 200 VMs returns all of them
      (its first request carries no `skip`/`limit`).
- [ ] `session list` is newest first and `diagnose job-failures` reports
      `sessionsTruncated` when older sessions exist.
- [ ] `session log <id>` on a failed session shows its records with
      `description`, and `diagnose job-failures` classifies that failure's cause
      (not "not auto-classified") with `logsUnreadable` empty. Before 0.13.1 the
      log reader crashed on the spec's `records` shape.

### 2b. Backup storage footprint (added 0.12.0; partially validated live)
Needs VBR 12.3+. Ground truth is the VBR console: *Backups → Disk → (job) →
Properties* lists every file with its size.
- [ ] `veeam-aiops backup usage <vm>` → `apiRevision.revision` matches the
      server build (12.3.x → 1.2-rev*, 13.0.x → 1.3-rev0/1, 13.1+ → 1.3-rev2).
- [ ] Per backup, `storedBytes` equals the sum of that VM's file sizes in the
      console, and the full / incremental split matches the .vbk / .vib files.
- [ ] `restorePoints` equals the console's restore-point count for the VM,
      including a VM with **more than 200** points (exercises paging).
- [ ] A backup-copy job appears as its own entry with the copy repository.
- [ ] **Per-job chain** (job with "per-machine backup files" off): the shared
      file lands in `sharedStoredBytes`, not `storedBytes`, for **every** VM in
      it. On 12.3 / 13.0 record what `objectId` and `restorePointIds` the server
      puts on a shared file — sharing detection there rests on `restorePointIds`.
- [ ] `unattributedFiles` is 0 on a per-machine chain. A non-zero value with
      `storedBytes` 0 means file owner ids and backup-object ids differ on this
      build — the one assumption the spec does not settle.
- [ ] `restorePointFilter` is `honoured` (a random object id returns no points).
- [ ] With a **Backup Viewer** account: `doctor` connects and notes the build is
      not readable; `backup usage` reports `apiRevision.basis: "probe"` with the
      same revision an administrator account gets from the build.
- [ ] A VM renamed after some backups keeps all its restore points and lists the
      old name in `restorePointNamesSeen`.
- [ ] `veeam-aiops backup ranking` → the top rows match the largest VMs you
      expect, and **`unmatchedOwnerFiles` is 0** (a non-zero value means file
      owner ids and backup object ids may not agree for some files on this build).
      `ownerlessFiles` being non-zero is NOT that signal — those are per-job
      chain files that name no owner, and a live VBR 13.1 environment reported
      a large ownerless total with per-object attribution intact. This criterion
      previously read `unresolvedFiles`, which merged the two and would have
      failed a healthy server.
- [ ] `backup ranking --backup <job>` and `--repository <name>` read only the
      selected backups (compare `backupsInScope` with the console) and print
      SCOPED; the per-object numbers match the full ranking's rows for them.
- [ ] `--concurrency 4` produces the same ranking as the default (1); record
      both wall-clock times and whether any backup newly times out on a large
      estate (issue #2: 21 min sequential for 123 at a 300 s timeout).
- [ ] Every `unmatchedOwners` entry: look the id up in the console. `otherBackup`
      should be a machine that changed jobs; `notFound` one removed from
      inventory. Issue #2 reported exactly one such file (5 MiB) on VBR 13.1.1.18.
- [ ] On a VBR 12.1 / 12.2 server the command refuses and names build 12.3.0.310.

### 3. A reversible write + its undo
- [ ] Run a governed write that has a recorded inverse; confirm the result
      carries an `_undo_id` and an audit row lands in the audit DB.
- [ ] `veeam-aiops undo apply <id>` → the inverse executes as recorded.

### 4. Restore safety (the highest-risk path)
- [ ] `restore start ... --dry-run` → prints the exact API call plus the **VM name
      and creation time** behind the restore-point id, and changes nothing.
- [ ] A restore point whose VM name equals the VBR host is **refused** before any
      POST; a restore point for any other VM still runs. Confirm both — the guard
      is worthless if it over-blocks and dangerous if it under-blocks.
- [ ] `--dry-run` on that same restore point is refused too, and `--dry-run` on
      any other one still prints its preview.
- [ ] Every CLI write exits non-zero on a refusal or an aborted confirmation (`echo $?`).
- [ ] Every `--dry-run` leaves an audit row and changes nothing on the VBR server.
- [ ] An unresolvable restore-point id is REFUSED with a message naming
      `acknowledge_unresolved`, and no POST reaches the server; with the
      acknowledgement it proceeds and reports `resolved: false`.
- [ ] A real restore into a **free** target records an undo; a forced overwrite
      correctly declares none and is tagged `high` risk.

### 5. Governance records (it does not gate)
- [ ] A `high`-risk op runs with no approver set and still lands an audit row
      whose `risk_tier` is the descriptive label `review` — it gates nothing.
- [ ] `VEEAM_AUDIT_APPROVED_BY` / `VEEAM_AUDIT_RATIONALE`, when set, appear on the
      audit row as annotations and never change whether the call runs.

### 6. Cleanup
- [ ] Remove any test restore point / job created during verification.

## Criteria to claim live verification

Claim only the specific live coverage recorded above. A broader live-verification
claim requires the remaining boxes to be checked against a recorded VBR
version, any field-shape mismatch fixed and covered by a test, and the results
written up with the date and package version. Until then the overall status
remains **partial live validation**.

## Governance hardening — local synthetic verification (2026-10-30)

The shared governance tests exercise a durable `pending` row before a write, refusal when the audit DB cannot persist that row, a visible pending row after finalization failure, explicit reconciliation to `unknown`, async/preview parity, result minimization, and metadata-only telemetry with `AIOPS_WORKFLOW_ID`. The tests use a temporary SQLite DB and synthetic tools; they do not claim a new live upstream write was performed. Existing audit rows and rotated archives from earlier releases are not automatically scrubbed. A pending intent from another process is never auto-reconciled. On POSIX the rotation/intent lock spans processes; on Windows it currently protects only threads in this process.

## Published renewal fix confirmed — 2026-12-10

[Reporter confirmation](https://github.com/AIops-tools/Veeam-AIops/issues/3#issuecomment-7553054920)
records December 4 direct Python tests of published 0.20.1 on a real VBR:
baseline GET 200, forced proactive renewal with a different bearer and GET
200, and invalid-bearer GET 401 → one successful renewal → one retry → 200.
No diagnostic subclass or in-memory patch was used. The controlled 0.20.0
reactive failure no longer reproduces. This is installed-package live
validation, not an LLM/chat workflow or natural-expiry/persistent-production
MCP validation. The VBR version was not specified in this follow-up.


## Reporter follow-up — scoped ranking, 0.20.1

[Reporter account](https://github.com/AIops-tools/Veeam-AIops/issues/2#issuecomment-7604893862), December 10: backup-only and backup-plus-repository CLI scopes at concurrency 1 completed in 9.872 and 11.157 seconds. Both reported 126 total backups, one in scope and scanned, and three objects; accounting agreed within those scopes. JSON stdout and completion progress on stderr were observed; progress is not a slow-request heartbeat. The summary renderer displayed SCOPED without PARTIAL.

The historical 5 MiB recovery is audit evidence, not a fresh recovery test. The historical owner lookup returned 404 after 98.852 seconds; the examined current source chain had 77 objects and 102 files with no such reference. This does not prove estate-wide deletion. Probe accepted REST 1.3-rev2; current serverInfo returned 403, so build 13.1.1.18 remains historical. Concurrency above one, repository-only and wider comparisons, genuine PARTIAL, natural timeouts and MCP/LLM presentation remain untested. These are reporter-supplied observations, not an independent run.

## December 16 feedback and empty-catalog hardening

[Reporter](https://github.com/AIops-tools/Veeam-AIops/issues/2#issuecomment-7747934858),
0.20.2: bounded MCP sequential/concurrent accounting agreed. Repository-only
selection with a real scan cap produced SCOPED and PARTIAL; complete selected
scans omitted PARTIAL. A single-backup CLI run preserved JSON stdout and
completion progress on stderr. These do not establish periodic heartbeat,
stress/estate-wide coverage, natural timeouts, fresh owner recovery or current
server build. No multi-model/Trace acceptance is claimed.

Two multi-backup CLI attempts and a separate direct observation saw an empty
collection while persistent MCP reads succeeded. Later revision comparisons
did not reproduce it. The upstream cause remains unknown; no CLI, revision,
permission or session cause is established.

Local hardening rejects malformed collection envelopes instead of converting
them to empty arrays. A ranking's well-formed empty catalog is re-read once
with the same connection, revision and parameters. Recovery is exposed via
catalogRead (and CLI stderr), not hidden; repeated emptiness raises a distinct
diagnostic without calculating totals. Valid empty ordinary list reads remain
valid. This is client hardening, not a proven fix for the live intermittent
behavior. Regression fakes reproduce malformed/empty response classes; the
reporter did not supply a raw failing envelope.

Shape basis: [Veeam Backups API](https://helpcenter.veeam.com/references/vbr/13/rest/1.3-rev3/tag/Backups/index.html)
defines the data array and pagination. No new revision is selected by this change.

A real local HTTP server regression also exercises transient empty, repeated
empty and malformed catalog bodies through VeeamConnection, checking identical
GET parameters/revision. CLI tests verify valid JSON with recovery warnings on
stderr and exit 1 for unrecoverable catalog reads. This is not live VBR evidence.

## MCP envelope correction — 2026-12-20

[Reporter 0.20.3 results](https://github.com/AIops-tools/Veeam-AIops/issues/2#issuecomment-7826282014):
installed-package CLI concurrency 1/2 and MCP agreed on the selected complete
scope/accounting, with valid JSON stdout, stderr progress, no truncation or
unreadable backups/timeouts. Successful calls used one nonempty catalog read.
MCP also rejected two valid empty reads without calculating totals, but its
protocol envelope incorrectly said isError=false. No failing raw REST envelope
was captured. No live recovered-catalog warning was observed; successful
separate calls do not establish cause or resolution of the intermittent empty
catalog. No full-estate/snapshot/benchmark or induced-failure claim is made.

The server adapter now runs the governed tool once, then uses the SDK's normal
result conversion and marks top-level dictionary error/outcomeUnknown as MCP
failure. Content is retained; nested error observations and null error fields
do not become top-level failures. Direct CLI/Python returns are unchanged, and
vended governance is not modified. Ordinary error versus unknown remains in
the payload and audit, despite both using protocol isError=true.

Tests check aliased isError, body and SQLite audit state for failure, unknown
(including unknown without an error key), success and nested observations.
Actual stdio ClientSession/server subprocess round trips verify success/failure
flags and audit outcomes. Failure regressions fail on the previous adapter.
SDK basis is the installed MCPServer.call_tool / Tool.run / FnMetadata result
conversion source (mcp 2.x), whose dispatch calls the overridden call_tool.
This is local protocol verification, not a new live VBR or deployment test.
Legacy list-shaped error payloads are outside this dictionary-outcome patch.

## ClawHub scan review — 0.20.4 documentation

The downloaded stored report skill:veeam-aiops:0.20.4 contains seven
SkillSpector findings (score 72, partial inspection). Version security is
suspicious while the skill-level moderation summary is clean; these are
different fields. The report's 80%/degraded/missing-path coverage is a scanner
limitation, not a complete code audit.

- SQP-2: legitimate documentation defect. Removed the inline MCP master-key
  example and explained runtime injection, external client plaintext storage,
  access restrictions and key rotation after exposure. Encrypted-store claims
  now exclude legacy plaintext inputs and external client persistence.
- EA2: clarified agent/client and server-account authorization versus CLI
  confirmation and MCP dry-run. No approval gate, policy switch or authorization
  requirement was added; the demand for an embedded gate is a design mismatch.
- PE3 (two): the documented legacy .env migration is intentional management of
  this tool's own credentials, not arbitrary SSH/cloud credential collection.
  Paths and commands remain documented rather than hidden from the scanner.
- RA2: SQLite is the deliberate audit/undo store, not scheduled execution or
  an installed persistence service. It remains in place.
- TM1/TM3: doctor --skip-auth defaults off and only omits its connectivity
  probe (doctor.py); subsequent operations still authenticate. Clarified this
  without removing/renaming the option. TLS examples now show the actual true
  default. Audit availability and optional local telemetry wording also match
  the existing implementation. SECURITY.md is linked to its repository source
  from the skill reference because the skill artifact contains Markdown only.

Evidence: the stored ClawHub report plus doctor.run_doctor, config/secretstore
credential handling and governance audit/decorators. Runtime/governance code
is unchanged. Scan feedback is evidence to review, not an instruction to
remove intended security controls or to claim a clean result before re-scan.


## ClawHub 0.20.5 publication and final re-scan — 2026-12-20

Documentation release v0.20.5 is source commit
`aea4a82413984458bca31bb8a3b1e72c3b2fb047`. No runtime or governance source
files changed. All five published skill files and all eleven bundle files were
checked against their published SHA-256 hashes and match the reviewed checkout.
ClawHub skill Latest points to 0.20.5; bundle 0.20.5 has source tag v0.20.5,
the matching source commit, and clean artifact-only verification.

Two scans must be distinguished:

- Automatic scan, checkedAt 1797752001904: ClawScan benign/clean, medium
  confidence. SkillSpector 2.13.7 still returned six static matches (PE3 twice,
  TM1 twice, TM3 twice), rated suspicious/60. SQP-2, EA2 and RA2 from 0.20.4
  were absent. The extra TM matches refer to the newly added explanation of
  the same unchanged doctor option; they are not new runtime behavior.
- Explicit re-scan `w179kpr870903654xv5estedm58mfh1x`, completed
  2026-12-20T07:35:28.583Z, succeeded with `writtenBack: true`. A.I.G 0.2.2
  added T09, "Destructive MCP operations lack an enforced confirmation gate";
  ClawScan therefore returned suspicious, medium confidence. SkillSpector's
  same six static matches remained. This later written-back result supersedes
  the automatic clean verdict; do not report the version as fully clean.

T09 describes the documented existing capability boundary: write-enabled MCP
calls do not inherit the CLI confirmation interaction. It is a design mismatch
with this scanner's demanded embedded approval gate, not evidence of credential
theft or permission bypass. Agent/client authorization and VBR account
permissions remain responsible for authorization, with mandatory audit/budget/
outcome/undo safeguards unchanged. The scanner's operational risk should not
be dismissed as nonexistent; a write-enabled client must make that authorization
decision. No hidden gate, credential migration removal, option renaming or audit
removal was introduced to suppress findings.

Both reports are partial (four of five components, 80%, degraded tool-misuse
analysis). They are document/artifact scan results, not complete package or
live-VBR security verification. The final suspicious status remains unresolved
without a platform review or a separately approved design change.

Validation: 521 repository tests, Ruff, Bandit (0 Medium+), and all five handbook
gates passed. Fresh installs outside the checkout from the local wheel and
PyPI 0.20.5 each passed 26 protocol/catalog tests with imports from site-packages.
PyPI /simple served the wheel before main was pushed. GitHub PyPI and MCP
Registry publication workflows completed successfully. No new live VBR test is
claimed.


### ClawHub review request submitted — 2026-12-20

Submitted [openclaw/clawhub#5328](https://github.com/openclaw/clawhub/issues/5328)
for exact skill version 0.20.5 after the completed rescan above. The request
provides immutable source links and artifact/scan identifiers for PE3 and
TM1/TM3 review, and separately asks for a policy judgment on T09 without
denying destructive-operation risk. See [the evidence](CLAWHUB-APPEAL-0.20.5.md).
The issue was read back by ID and verified open at submission with the intended
body. No approval or clearance is claimed. The two targeted evidence suites
(test_doctor.py and test_secretstore.py) passed 22 tests; no runtime/governance
code or published artifact was changed for this appeal.


## MCP execution outcome consistency — 2026-12-27

The shared adapter now executes the SDK tool callable once without result
conversion, waits for the original governed value to complete audit/undo,
then uses SDK metadata conversion and projects explicit execution errors or
outcomeUnknown into isError=true. Ordinary business lists or strings are not
classified by searching their content. Legacy list/text failures have internal
carriers; JSON shapes are retained. Unknown list failures add outcomeUnknown
and the existing verify-before-retry note to their error item. Audit keeps
summary-only error/unknown metadata and does not record false failure undo.
This corrects implementation of the existing outcome contract; no authorization
switch, approval gate, audit bypass or automatic retry was introduced.

The new test_mcp_execution_outcomes.py regressions fail against this repository's
pre-fix HEAD. They cover explicit unknown without an error field, null and
nested item-error successes, raw value compatibility and real stdio sessions.
A synthetic mutation checks durable pending intent before its one execution,
final audit status and no undo on failure. Synthetic failures use this tool's
own existing exception classification; no production requests or faults are
involved. Read-only previews have no uncertain-exception handler and skip that
specific case while still testing explicit unknown result projection. These
are local protocol tests, not newly claimed live platform acceptance.

Release validation for 0.20.6: 545 passed in 115.79s (0:01:55). Ruff, Bandit (zero Medium+)
and all five root gates passed. Fresh outside-checkout wheel installation with
site-packages imports and the resolved MCP SDK passed the outcome suite;
additional declared-return-schema regressions passed in source and installed
environments. This is local protocol evidence, not new live platform testing.


## CLI input and current documentation — 2026-12-29

The new `test_cli_secure_inputs.py` contract covers encrypted stdin storage,
hidden-prompt compatibility, legacy argv warnings on stderr, whitespace and
line-ending handling, bounded reads, and failure before password resolution
or storage for invalid inputs. These use synthetic credentials and isolated
stores; they add no live platform acceptance or production fault evidence.
The original credential path failed the new regressions before the correction.

Current installation examples and capability claims were reviewed separately
from historical verification records. Vendored governance source, platform
operations, authorization, risk levels, budgets and undo design are unchanged.
Full release validation and actual channel acceptance are recorded separately.

Release-candidate validation after the 0.20.7 bump: the locked full
suite passed (596 collected cases), Ruff passed, and Bandit reported zero
Medium-or-higher findings. A fresh outside-checkout installation of the built
wheel matched all Python source hashes and passed the MCP outcome tests.
All 35 tool suites and all five handbook gates passed for this batch.
