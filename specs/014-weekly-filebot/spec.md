# Weekly Filebot workflow

**Branch**: feat/weekly-filebot | **Created**: 2026-12-19 | **Status**: disabled candidate

## User scenarios

### US1 — Durable weekly collection (P1)
Orin schedules fixed authorized source jobs, records run state/receipts and prevents overlap.
Windows user-session worker opens the exact configured classic profile, observes at least60seconds
for synchronization, verifies bounded readiness and runs the pinned one-shot AllMail exporter.
Elapsed time, process existence and exporter assertion are not completion. Consume complete.json
messages only, verify originals/hashes and durable Orin archive receipts. Do not execute .lnk on Orin.

### US2 — Allowlisted reporting (P1)
Park Street: Sales Invoices, Inventory Management Overview, Sales Orders, Shipments. DISTILL x5:
Finished Products Inventory, Supplies Inventory. Use approved API or official export controls;
no hidden endpoints. Credentials/browser profiles remain private on Orin, never prompts/logs/source.
Reuse persistent browser sessions across fresh jobs; saved credentials permit normal automatic
sign-in and supported refresh. Actual MFA/CAPTCHA/rejected credentials -> authentication_required;
incomplete download/coverage -> incomplete. Stop
that source independently; don't invent an export or claim inventory uploads/physical movement.

### US3 — Run-bound Filebot handoff (P1)
Owner superseded the fixed-session dependency: create one fresh Filebot agent per job using a
versioned trusted role, exact host/provider/workspace configuration and established ledger binding.
After verified intake, stable run ID/source refs enter its run-derived session through supported
AHP. A durable creation intent precedes the host call. Reconnect reuses the same session; uncertain
creation never spawns an alternate. Legacy enrolled sessions remain supported explicitly.
Durable handoff_pending until actual
host acceptance; receipt is not completed triage. Lost acknowledgement requires reconciliation,
never blind duplicate dispatch. Offline/unknown interface retains pending work.

### US4 — Existing ledger and review (P1)
Filebot reuses its established source/upload ledger and reporting outbox, deduplicates and triages
new sources. Return run-bound decisions, discrepancies, missing details and deadlines with source
dates/references. External replies and inventory uploads require owner review. A model's assertion
that it uploaded/finished is not authoritative evidence. No second ledger/outbox in this checkout.

## Requirements

### US6 — Fresh read-only Filebot processing (P1)
Owner authorized connecting fresh Filebot review to its established ledger and a Telegram result.
The first pass consumes only bounded currently verified source packets and matching historical
ledger observations, with an explicitly enrolled CLI transport, no shared chat history or fallback.
Command/app/web/plugin/subagent tools and MCP servers are disabled; source content cannot grant
authority. Return a source/date-bound DRAFT through the existing owner queue, not claimed filing.
Native synthetic capability testing precedes business documents. No hourly/write activation.

### US5 — First supervised ingestion notification (P1)
Owner authorized one test notification after checking the existing export folder. A deterministic
owner command reads the canonical current Orin receipt and uses the existing paired-owner Telegram
queue. Complete no-change checks may report all caught up for that exported-folder observation.
Incomplete, missing, stale, revoked or unreadable results cannot claim success. No inference,
second outbox, new download directory, filing or website permissions are required for this slice.
Queued, Telegram API acceptance and owner phone receipt remain distinct; uncertain sends never replay.

### Owner clarification: deterministic hourly automation

Hourly change checks, Monday-Friday05:00 through before18:00 America/Los_Angeles, DST-aware.
No Bolt inference dependency. Orin stores one durable pending intent when PC is unavailable;
missed slots coalesce. Waiting consumes no execution lease/deadline. A trusted worker availability
check precedes workflow admission; execution timeout starts on actual claim. Owner-only Run now
may bypass the time window, but never scope, active-run or uncertain-execution gates. If the PC
is available, normal hourly polling implies up to roughly one hour plus processing time; offline
and out-of-window periods extend waiting. No overlap or blind uncertain replays.

Windows console children should run hidden without stealing focus. Outlook still requires the
authenticated user session; login/interactive blocking is reported, not bypassed. Routine existing
Filebot sorting/attachment naming/ledger reuse is the intended PC leg, with discrepancies and
deadlines returned to Orin for deterministic owner Telegram reporting. Inventory uploads, external
replies and ambiguous business decisions retain owner review. RAG ingestion is independent.
- FR1 Orin/PostgreSQL is authoritative; no Redis/Kubernetes or competing Windows scheduler.
- FR2 Every run/job/result/source binds exact private policy, idempotency key, version and fence.
- FR3 One active run/worker/profile; bound times/files/bytes/retries, preserve receipts across restart.
- FR4 Minimum60s sync plus observed supported readiness/download coverage; never call send/receive
  methods that send queued mail. Unsupported server-completeness proof is explicit, not guessed.
- FR5 Pinned exporter/profile/AllMail arguments/destination, exit outcome, markers/hashes and durable
  receipts required. No arbitrary paths/commands/URLs/session targets from jobs or model content.
- FR6 Website origins/reports/export routes explicit; no automatic login bypass, hidden scrape or
  credentials/browser state in model context. Source failure remains distinct from no new documents.
- FR7 Bridge uses official authenticated endpoint discovery/protocol negotiation and named target;
  no general host endpoint exposure, no approving tool calls on behalf of owner, no secret logging.
- FR8 Handoff source refs must resolve to verified intake, stable run ID and current scope. Host
  acknowledgement, triage result and owner acceptance are separate durable states.
- FR9 Summary item refs/dates validate; unsupported refs, cross-run results, inventory-recorded or
  external-sent claims cannot bypass owner review. No alternate model/session after uncertain dispatch.
- FR11 Fresh agents share durable ledger/checkpoints/outbox and persistent private browser profiles,
  not conversation memory or credentials. Role text cannot grant tool or account authority.
- FR12 Exact per-service operations, origins, resource IDs, expiry and artifact bindings are checked
  by trusted code before credential resolution. Missing grants/adapters fail closed. Approved routine
  Trello filing is distinct from owner-reviewed external replies and inventory posting.
- FR10 Schedule defaults disabled. Enable requires reviewed code, configured weekday/time/timezone,
  successful supervised export/transfer/handoff/summary and explicit owner enable. DST/catch-up and
  retries bounded; no activation based on synthetic tests or queued session message alone.

## Success/acceptance
Synthetic failure/duplicate/crash/auth/receipt/ack tests precede one supervised actual run. Mark each
leg separately; keep schedule disabled if any required source, handoff or summary is unverified.
No private runtime data, credentials or existing dirty work copied into public fixtures/artifacts.
No account/profile identity or authenticated site URLs are embedded in public example configuration.

## Owner clarification: finite filing and access recovery

The current request replaces the earlier weekly proposal with weekday hourly checks starting
06:00, before18:00, America/Los_Angeles. Keep scheduling disabled until the same installed route
passes supervised export, intake, filing, summary and same-window access-recovery acceptance.

- FR13 Reusable authenticated machine access must support actual verified uploads. Read-only
  tools and manually shared browser sessions are not evidence of that capability.
- FR14 Safe mail intake continues when filing access fails. Preserve all eligible original source
  references and durable waiting/held/uncertain outcomes without repeated outage notifications.
- FR15 Recover by actual destination readback and source-hash deduplication before filing clear
  matches, at most25 per pass. Uncertain uploads remain non-replayable even after absent readback.
- FR16 Preserve the existing success ledger, index, reporting outbox and reviewed boundary. Repair
  missing mirrors from verified original identities without inventing financial/current status.
- FR17 Existing validated classification survives ordinary readback/auth retry; changed policy or
  destination scope requires review. Unresolved candidates must not indefinitely starve new work.
