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

- [Contracts](../../pao/filebot_contracts.py), [store](../../pao/filebot_store.py), restricted SSH wire.
- [Bridge](../../bridge/) local connection, bounded dispatch/reconciliation, private pipe protocol.
- [Research](research.md), [model](data-model.md), [wire](contracts/bridge.md), [guide](quickstart.md).
- Synthetic pytest/Node tests and explicitly disposable PostgreSQL. One active collection,
  fixed session, bounded files/bytes/time/output, no cloud fallback or copied Filebot ledger.

## Outstanding decisions

Owner selected hourly checks Mon-Fri05:00 through before18:00 America/Los_Angeles, plus manual
Run now. Durable waiting intent and a fresh claim-time execution clock replace enqueue-time
expiry; no Bolt dependency. Windows console workers run hidden without focus changes. The queue
owner CLI accepts private runtime settings and is not a worker/model endpoint. Keep schedule
disabled until real supervised acceptance. Exact official export routes/control labels need
private runtime verification. AllMail sync proof and final-ready incremental receipt resolution
are explicit later tasks, not inferred from Inbox snapshots or accepted prefix batches.
