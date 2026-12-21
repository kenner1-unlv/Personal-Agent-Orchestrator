# Implementation plan: reviewed weekly Filebot

**Branch**: `feat/weekly-filebot` | **Date**: 2026-12-19 | **Issue**: [65](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/65)

## Summary and technical context

First deliver the missing bridge to the existing Filing session and an Orin-owned handoff outbox.
The complete workflow remains gated on Outlook, websites, verified receipts and supervised
acceptance in [tasks](tasks.md). No activation API or timer is included in this first slice.

Python3.11+, existing PostgreSQL17/Pydantic/psycopg modular monolith; replaceable Node24+ Windows
bridge using pinned official AHP SDK/WebSocket dependencies. Discover the published authenticated
local named pipe through `code agent endpoints`; never expose host TCP or invent a session ID.
Windows initiates bounded requests through a dedicated restricted SSH alias. Orin retains durable
state; Windows gains neither DB access nor a general scheduler or shell.

## Constitution check (before and after design)

Design passes: Orin authority, outside-tree private runtime, fixed operations, independent source
verification, durable write before dispatch, no automatic uncertain replay or tool approvals.
Native deployment remains gated on actual restrictive Filing tool/approval settings: prompt
instructions and model claims do not independently enforce the owner's review boundary.

## Structure and validation

First notification milestone: owner-only [receipt reporter](../../pao/ingestion_report.py) verifies
the stored intake notice under current authorization/checkpoint, renders fixed aggregate text,
and inserts once into the existing Telegram control queue. This avoids another delivery service
or ledger and works with the established sender. Test no-change, partial failures, wrong-owner,
pause, duplicate and uncertain restart behavior before one reviewed supervised live report.

- [Contracts](../../pao/filebot_contracts.py), [store](../../pao/filebot_store.py), restricted SSH wire.
- [Bridge](../../bridge/) local connection, bounded dispatch/reconciliation, private pipe protocol.
- [Research](research.md), [model](data-model.md), [wire](contracts/bridge.md), [guide](quickstart.md).
- Synthetic pytest/Node tests and explicitly disposable PostgreSQL. One active collection,
  one run-bound session, bounded files/bytes/time/output, no cloud fallback or copied Filebot ledger.

## Owner update: fresh agent and persistent authentication

Read-only processing now has an explicitly selected codex_exec transport, not an automatic AHP
fallback. See [packet/ledger/process/relay boundaries](../../docs/filebot-readonly-review.md).
The existing creation journal also fences staged CLI packets before process startup; model
acceptance still requires observed native lifecycle/result evidence. No business/write permissions
are inferred from the role, ledger history, source text or returned drafts.

The fixed-session bridge is retained for compatibility, but the new policy may instead enroll a
versioned AgentProfile. Orin derives a stable session URI and journals creation before the supported
AHP createSession request. Uncertain create/turn operations reconcile that same URI, never respawn.
Host identity, role bytes, workspace, provider config, ledger binding and permission-scope digest
are private enrollment inputs. Agent instructions are not a sandbox or permission boundary.

Private saved credentials and persistent browser profiles survive job/session turnover. Normal
reviewed sign-in/refresh is automatic, not repeated owner login. Actual MFA/CAPTCHA/rejected
credentials stop the source. Exact service grants and existing-ledger adapter receipts enforce
deduplication and authority. Concrete live account adapters, host/tool restrictions and existing
Filebot ledger binding must be verified before enabling dispatch; see
[permission provisioning](../../docs/job-scoped-filebot.md).

## Outstanding decisions

Owner clarified hourly checks Mon-Fri06:00 through before18:00 America/Los_Angeles, plus manual
Run now. Durable waiting intent and a fresh claim-time execution clock replace enqueue-time
expiry; no Bolt dependency. Windows console workers run hidden without focus changes. The queue
owner CLI accepts private runtime settings and is not a worker/model endpoint. Keep schedule
disabled until real supervised acceptance. Exact official export routes/control labels need
private runtime verification. AllMail sync proof and final-ready incremental receipt resolution
are explicit later tasks, not inferred from Inbox snapshots or accepted prefix batches.

## Finite filing/recovery candidate

[Issue80](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/80) and
[contract](../../docs/filebot-finite-filing.md) add namespaced durable retry state in the existing
filing index, not another ledger/outbox. Official credentialed Trello upload/readback is a
forced-SSH broker with current private grants. Fresh no-tools workers propose bounded matches;
deterministic code owns authority, uncertainty fencing and commit evidence. Existing legacy
metadata is preserved during mirror repair. Safe intake precedes access probing; same-transition
reports must use the existing owner outbox. No historical script replay or review-boundary advance.
The supported hourly_cycle entry point and separate forced-SSH owner-report bridge now pass
actual disposable-PostgreSQL same-run and lost-finish-ack integration. Current leases/source
eligibility and original filename provenance are checked before actions. Routine financial
material remains held until trusted prior-document comparison exists. Synthetic integration
does not satisfy native installed route/recovery acceptance; all schedules remain disabled.
