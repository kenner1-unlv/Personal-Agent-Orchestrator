# Supervised Windows worker acceptance — 2026-12-14

## Reviewed source and scope

Installed application source: `c9a59c7e279c9158c6a289e8f0a4122433b9df64` from
[PR #35](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/pull/35). That exact head passed
all hosted CI checks (including Windows, ARM64 and PostgreSQL recovery) and completed Codex
review with no unresolved findings before installation. Both earlier review findings were fixed:
policy reload after delayed wire input, and root fsync for recovered file publication.

Installation used a built wheel and hash-locked dependencies in separate Windows and ARM64 Orin
virtual environments. Existing chat image/service and model service were not replaced. Runtime
settings, keys, source exports, archive bytes and database credentials remained outside source;
only deterministic application code consumed them. No mailbox contents entered coding-agent
context, source, public issues, CI fixtures or artifacts.

Owner explicitly requested reuse of the existing populated export directory, not another download.
The selected mode was `existing_exports`, with a one-message cap. No Outlook launch, shortcut
execution, exporter invocation, mailbox resynchronization or new mail-download folder occurred.

## Executed evidence

- Dedicated outbound SSH key enrolled with a fixed forced command and forwarding/PTY restrictions.
  Actual shell-escape and direct forwarding attempts were rejected. Host-key verification stayed on.
- Separate trial database in the existing PostgreSQL service, preserving chat recovery compatibility.
  Runtime role verified non-superuser/non-role-creator/non-database-creator, unable to read task
  tables; only export namespace/table privileges were granted.
- A synthetic Windows job crossed actual SSH, acquired its Orin lease, transferred bytes and
  received a durable archive receipt. All archived byte/hash checks were independently repeated.
- A second synthetic job injected a lost acknowledgement **after** actual receiver commit. A new
  worker process reconciled the existing receipt without claiming or exporting again. This is an
  injected acknowledgement-loss/process-restart test, not a physical network or host power-loss test.
- One owner-authorized completed legacy export crossed actual Windows-to-Orin SSH. Its original,
  body, completion metadata and private provenance mapping were independently hash-verified.
  Deterministic before/after reads confirmed the selected source bytes were unchanged. No new
  download tree was created and the existing completed-message count was unchanged.
- Exactly three jobs accepted (two synthetic, one existing-export trial), each with exactly one
  claim and one acceptance event. No pending local acknowledgement remained afterward.
- Trial policy was disabled after validation. No worker daemon, scheduled task, broad desktop
  execution, model tool permission or cloud fallback was enabled. Existing chat remained running
  on its prior reviewed image. Dedicated worker key remains constrained by the disabled policy.

Local candidate verification: 175 passed, one Windows-only skip in the Python 3.11/PostgreSQL-17
tools container. Windows targeted tests: 63 passed, one symlink-privilege skip; the junction test
passed. PowerShell parsed without execution; packaged non-root isolated imports passed. Ruff,
format, compilation, Gitleaks staged scans and commit hooks passed. Hosted evidence and actual
hardware acceptance above are separate from those local test results.

## Not completed / not claimed

- The entire existing corpus was not imported or indexed. There is no live RAG answer/original
  retrieval acceptance yet. The existing folder remains the owner's source, unmodified.
- No claim of server freshness or missing-email recovery. Coverage is `existing_export_subset`
  inside a `local_snapshot_only` archive receipt, never “no new mail” or responsibility completion.
- No autonomous Outlook sync, periodic export, durable incremental cursor/deduplication, broad
  mailbox backfill, general worker registry or interactive approval UX.
- No physical power-loss test, whole-host reboot, live PostgreSQL restart during this trial, or
  archive filesystem backup/restore acceptance. PostgreSQL recovery tests cover job/receipt state,
  not replacement of the retained Windows originals or archive byte backups.
- This validates the supervised one-job transport/import subset of T026, not full T026 or a roadmap
  phase. Continue through [remaining trial/ingestion gates](export-worker-trial.md) before scheduling.
