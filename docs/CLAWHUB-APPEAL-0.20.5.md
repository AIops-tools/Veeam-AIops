# ClawHub 0.20.5 scan review request

Submitted on 2026-12-20 as [openclaw/clawhub#5328](https://github.com/openclaw/clawhub/issues/5328). Submission is not a moderation decision; the latest verified scan remains suspicious.

Please manually review the remaining findings for **@zw008/veeam-aiops 0.20.5**, after a completed owner-requested rescan. This request separates apparent static false positives from an explicit MCP authorization-policy question. We are not requesting a blanket allowlist or concealment of destructive capabilities.

## Exact artifact and scan

- Listing: https://clawhub.ai/zw008/veeam-aiops
- Version API: https://clawhub.ai/api/v1/skills/veeam-aiops/versions/0.20.5?ownerHandle=zw008
- Source release: https://github.com/AIops-tools/Veeam-AIops/releases/tag/v0.20.5
- Immutable source commit: `aea4a82413984458bca31bb8a3b1e72c3b2fb047`
- Published `version.security.sha256hash`: `1fa917164982924173a7d2ee6ac346f98152a2cd7a5e38e364da05ab0f4b314d`
- Rescan: `w179kpr870903654xv5estedm58mfh1x`, completed **2026-12-20 07:35:28.583 UTC**, `status=succeeded`, `writtenBack=true`.
- Final result: ClawScan **suspicious**, medium confidence; A.I.G **0.2.2 T09**; SkillSpector **2.13.7**, score 60, six findings: PE3 ×2, TM1 ×2, TM3 ×2.
- All five published Markdown files were checked against the version API's file SHA-256 values and match this source commit. The full report is available to the publisher/staff through `clawhub scan download veeam-aiops --version 0.20.5 --kind skill`.

An earlier automatic scan (`checkedAt=1797752001904`) returned benign/clean with the same six static matches. The later explicit rescan (`checkedAt=1797752127769`) added T09 and superseded it. We report the later suspicious result, not the earlier clean one. Both reports have partial coverage (four of five components, 80%, degraded tool-misuse analysis); neither is a complete package/dependency or live-VBR security audit.

## PE3 ×2: own-tool legacy credential migration, not credential harvesting

Locations: `SKILL.md:178` and `references/cli-reference.md:13`. The matched text documents `veeam-aiops secret migrate` importing this tool's own legacy `.env`.

- [Fixed application-home path and VEEAM_*_PASSWORD namespace](https://github.com/AIops-tools/Veeam-AIops/blob/aea4a82413984458bca31bb8a3b1e72c3b2fb047/veeam_aiops/config.py#L28-L41).
- [Explicit migration CLI](https://github.com/AIops-tools/Veeam-AIops/blob/aea4a82413984458bca31bb8a3b1e72c3b2fb047/veeam_aiops/cli/secret.py#L78-L88) calls the [migration helper](https://github.com/AIops-tools/Veeam-AIops/blob/aea4a82413984458bca31bb8a3b1e72c3b2fb047/veeam_aiops/secretstore.py#L277-L304): it reads that known local file, filters matching Veeam keys, imports them into the encrypted store, and archives `.env` as `.env.migrated` with mode 600. This migration function does not enumerate SSH/AWS/browser credential stores or send file contents to an external collector.
- [Regression test](https://github.com/AIops-tools/Veeam-AIops/blob/aea4a82413984458bca31bb8a3b1e72c3b2fb047/tests/test_secretstore.py#L75-L83) verifies migration, ignores an unrelated key, and verifies archival. The archive remains plaintext; the CLI tells the operator to delete it after verification. We do not claim all legacy plaintext copies are automatically erased.

Please review PE3 in this bounded credential-management context rather than treating the `.env` documentation match alone as evidence of theft. The migration command and truthful paths remain documented.

## TM1/TM3 ×2 each: doctor-only connectivity skip, not authentication bypass or an unsafe default

Locations: `references/cli-reference.md:91` and `references/setup-guide.md:101` (the second occurrence explains the same option).

- [CLI default](https://github.com/AIops-tools/Veeam-AIops/blob/aea4a82413984458bca31bb8a3b1e72c3b2fb047/veeam_aiops/cli/doctor.py#L12-L21) is `skip_auth=False`.
- [Doctor implementation](https://github.com/AIops-tools/Veeam-AIops/blob/aea4a82413984458bca31bb8a3b1e72c3b2fb047/veeam_aiops/doctor.py#L13-L88) still checks configuration and credential availability, then returns before constructing a connection when the option is explicitly selected. It does not change an operation's authentication, TLS configuration, or a persistent bypass flag.
- [Test](https://github.com/AIops-tools/Veeam-AIops/blob/aea4a82413984458bca31bb8a3b1e72c3b2fb047/tests/test_doctor.py#L136-L160) proves the skip path never constructs ConnectionManager and that missing credentials still fail.
- [TLS defaults to true](https://github.com/AIops-tools/Veeam-AIops/blob/aea4a82413984458bca31bb8a3b1e72c3b2fb047/veeam_aiops/config.py#L85-L94); a [normal connection](https://github.com/AIops-tools/Veeam-AIops/blob/aea4a82413984458bca31bb8a3b1e72c3b2fb047/veeam_aiops/connection.py#L97-L127) uses that setting and performs OAuth authentication.

Please review these as diagnostic-option matches, not operation-authentication bypass or unsafe-default findings. We have not renamed or hidden the option to evade matching.

## T09: request a policy judgment, not denial of destructive-operation risk

A.I.G reports that destructive MCP operations have no enforced confirmation gate. That factual distinction is explicitly documented: MCP does **not** inherit the CLI double-confirmation interaction. A write-capable client can perform consequential operations, including irreversible restores, and a mistaken or unauthorized invocation is a real operational risk.

The product's declared boundary is authorization by the calling agent/client and enforcement by VBR account permissions. For observation, the documentation recommends a restricted/read-only VBR account. Dry-run, risk annotations, audit and budgets are execution safeguards, **not consent or approval**. See the [exact released authorization section](https://github.com/AIops-tools/Veeam-AIops/blob/aea4a82413984458bca31bb8a3b1e72c3b2fb047/skills/veeam-aiops/references/agent-guardrails.md#L12-L43). [Durable pending audit intent](https://github.com/AIops-tools/Veeam-AIops/blob/aea4a82413984458bca31bb8a3b1e72c3b2fb047/veeam_aiops/governance/decorators.py#L282-L296) is required before a real write, but does not replace authorization or make an irreversible restore reversible.

Could a reviewer distinguish this disclosed, purpose-aligned administration capability from an authentication/permission bypass, and clarify whether ClawHub requires an embedded per-call approval gate for this class of MCP server? If T09 remains a policy warning, please state that separately from the static false positives. We are preserving the existing governance design and are not claiming a universal clean/safe result.

Targeted evidence verification on 2026-12-20: `pytest -q tests/test_doctor.py tests/test_secretstore.py` passed **22 tests**. This is local regression evidence, not a new live VBR test.

## Already corrected, and requested outcome

0.20.5 removed the inline master-password client-config example and explains runtime injection, plaintext client-config/backups risk and exposed-key rotation. The prior SQP-2 finding, EA2 wording finding and RA2 audit-persistence match are absent from the latest report. No runtime/governance source changed between 0.20.4 and 0.20.5 (`git diff v0.20.4 v0.20.5 -- veeam_aiops` is empty).

Please manually review the exact 0.20.5 artifact, reassess the six static findings, and provide a scoped decision on T09. Please retain visibility of genuine operational risk and any unassessed areas. We are not asking you to disable scanning or mark historical versions clean automatically.

Published verification record: https://github.com/AIops-tools/Veeam-AIops/blob/9ccdd74cf3b0f93602490d2a75915f0fe8410a17/docs/VERIFICATION.md#clawhub-0205-publication-and-final-re-scan--2026-12-20
