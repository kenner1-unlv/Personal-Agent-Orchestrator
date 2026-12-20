# Hourly Filebot automation candidate

Orin owns deterministic scheduling, persistence and dispatch. Bolt/RAG are not dependencies.
Check hourly Mon-Fri05:00 through before18:00 America/Los_Angeles (DST-aware). An unavailable PC
is a normal waiting condition. Missed slots become one pending check, not a burst of exports.

The new queue stores intents separately from executable workflows. It creates no export request
or lease while waiting. A trusted availability observation precedes workflow admission with a
stable idempotency key. A lost admission response reconciles that key without another workflow.
Cancelling a waiting intent also reconciles that stable key first; admitted work is linked back
and cancellation refused, so the workflow stays visible to the worker rather than becoming orphaned.
Collection timeouts start at actual claim; creation timestamps/audit are preserved. Manual Run
now bypasses the calendar only and coalesces with pending/active work. Uncertain external actions
remain blocked for explicit reconciliation, never automatically replayed.

The owner CLI is `python -m pao.automation_admin --settings PRIVATE_SETTINGS COMMAND`, with init,
tick, run-now and status. Private settings contain filebot_settings_file and schedule_enabled.
An optional worker_dispatch_enabled flag defaults false; keep both flags false pending complete
supervised acceptance. Init explicitly migrates
the workflow schema to v2 and creates the optional queue schema; reads/worker calls cannot migrate.
This CLI is not exposed on the Windows worker SSH key or as a Telegram/model tool.

An optional private chat setting automation_settings_file connects the paired owner's exact
`/filebot_run` control command to the durable queue without an inference request. A persisted
command ID prevents replay after receipt rollback, cancellation or completion; different manual
requests coalesce while work is pending/running. It bypasses the calendar, not authorization,
worker availability, no-overlap or uncertain-execution gates. Without that private configuration,
the command reports not configured and creates no job. No live chat settings are changed here.

The separate `pao.automation_wire` entry point is designed for a dedicated restricted SSH key,
with fixed poll/claim/heartbeat operations, exact policy/worker binding and a4096-byte request
limit. Poll receipt is an enrolled-worker availability observation, not proof of Outlook login
or sync. Repeated polls return the same queued job; stale/duplicate claims do not execute again.
It accepts no paths, shell commands, executable names, migrations or tool approvals. No such key
or Windows polling client is installed by this candidate. In-flight work uses existing fenced
workflow/receipt gates; unavailable or uncertain execution must not be silently called successful.

Windows SSH/PowerShell console children use CREATE_NO_WINDOW. This does not hide the owner's
Outlook GUI, unlock Windows, answer login prompts or manipulate desktop focus. Physical foreground
behavior remains a supervised Windows acceptance check.

**Remaining loop work:** Windows polling client/enrollment for the fixed admission wire; fixed profile/AllMail
sync/readiness/export; existing Filebot approved filing/ledger and discrepancy review; returning
validated results to an owner-only Telegram outbox. No native timer or enabled Telegram run-now command,
live Filebot permission expansion, source processing or unattended schedule is installed here.
The earlier AHP bridge prompt is deliberately triage-only; approved routine Trello filing needs
its own exact standing board/directory/action grant, not a blanket permission change. Owner
clarification does not authorize external replies or inventory posting without review.

## Windows export-stage candidate

`python -m pao.hourly_worker --settings PRIVATE_WINDOWS_SETTINGS` makes one bounded attempt and
defaults execute_enabled false. Enrolled worker binding covers private profile/store/paths and
exporter/adapter hashes. The only execution action is the packaged AllMail adapter; job messages
use a verified sealed private exporter copy, with a read-sharing lock/hash check during invocation,
so an update to the original script during readiness cannot change the executed bytes. Control
and export directories must be disjoint; no journals/proofs are written into the source export tree.
Inventory hashing, including retained messages, renews the execution lease through bounded
progress callbacks. Existing intake/RAG callers retain unchanged default behavior.
Job messages
cannot choose commands or paths. An unavailable/locked desktop waits without polling/claiming.
The server supplies approved sync/readiness/export budgets; incompatible local settings fail
before claim. Deploy the corresponding updated wire with this client, not an older unbudgeted wire.
Pending local journal state prevents another claim/export after a lost response or interruption.

The adapter uses the exact selected profile/store, preserves the populated export destination,
waits at least60s after profile verification, samples complete downloaded local mail up to three
times, and requires stable pre/post snapshots plus an explicit exporter zero-failure summary.
No SendAndReceive/SyncObject.Start/Send/Quit, UI input, lock bypass or .lnk execution is used.
If Outlook is absent it launches only the configured Microsoft-signed classic executable for
the pinned profile, initially hidden. Actual focus/profile behavior still requires owner trial.
Search-view duplicates are canonicalized by underlying message identity. Authentication/session
failure stops rather than guessing. Console output is discarded, not put into model context.

Python verifies expected complete markers and original file hashes after export. Its result is
export_pending_intake, NOT archived/filed/sent. Local proof, separately hashed profile-scoped
inventory and private journal are retained until the later archive/filing/return-receipt
integration can authorize retirement. Previously completed
exporter entries are reused; in-place source mutation refresh and global server freshness are
not established by this adapter. No live enrollment or execution is enabled by this candidate.

Native supervised enrollment subsequently verified the paired account, private scope/hash pins,
unlocked session and restricted SSH wire. One real manual export attempt passed readiness but
did not produce final proof and was NOT accepted. Its journal is preserved, local execution and
server dispatch were disabled, and no automatic retry, filing or Telegram delivery was claimed.
The next diagnostic candidate adds run/fence-bound, fixed-enum stage failures only; arbitrary COM
errors, source names, paths and exporter output are never serialized. This is not recovery evidence
or permission to replay the prior attempt. Full workflow and hourly activation remain unverified.
The hourly admission policy must have no website sources; mixing weekly site reports into this
fixed Outlook worker's coverage is rejected rather than silently running them at hourly cadence.
