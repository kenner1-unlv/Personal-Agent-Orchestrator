# Feature Specification: Public-safe foundation and persistent task core

**Created**: 2026-12-09 | **Status**: implementation started
**Branch**: existing isolated session branch (no separate Spec Kit branch required).
**Input**: Owner's [complete scope](../../PROJECT_SCOPE.md), especially sections 2, 17, 22, 25, 27–30.

## User Scenarios & Testing

### US1 — Trust the repository (P1)
Owner can inspect reusable public-safe source without operational data. Independently test
ignore rules and Gitleaks. Acceptance: no real credentials; synthetic tests only; source and
runtime separation documented. Why first: protections precede functional integrations.

### US2 — Resume task state (P1)
Owner's task and ordered history remain after reconnecting. Independently test PostgreSQL
store creation, transitions, reconnection and concurrency. Acceptance: duplicate identical
requests create one task; changed input conflicts; stale writers fail; invalid transitions and
failed evaluation leave snapshot and event history unchanged.

### US3 — Prevent unauthorized execution (P1)
An unauthorized operation never reaches an adapter. Independently test dispatcher with a spy
handler. Acceptance: unknown tools denied; sending requires approval but cannot yet execute;
extra arguments rejected; synthetic result clearly labeled. Why: authorization is outside inference.

## Requirements
- FR-001: Treat repository as public-safe and runtime as private external storage.
- FR-002: Persist task state and audit events atomically in PostgreSQL.
- FR-003: Guard lifecycle and require passing evidence-bearing evaluation before completion.
- FR-004: Reject stale concurrent updates and changed idempotency-key reuse.
- FR-005: Deny unknown and approval-required actions before invoking adapters.
- FR-006: Validate boundary inputs/outputs and emit no arbitrary payload diagnostics.
- FR-007: Clearly label unavailable capabilities, simulation and test skips.

## Key Entities
Task request, task snapshot, task event, evaluation and inference request/result;
see [data model](data-model.md) for implemented versus proposed entities.

## Edge Cases
Database unavailable: propagate failure, never substitute memory or success. Invalid transition:
rollback without event. Executing task after restart: preserve state without automatic replay.
Malicious content requesting authority: cannot change hardcoded trusted policy.

## Success Criteria
All foundation tests pass against disposable PostgreSQL; terminal states cannot restart;
concurrent transitions have one winner; unauthorized handlers run zero times; no actual
services, private mail or paid inference are needed. This is not the full administrative acceptance
scenario in scope section 28; that remains a Phase 3 gate.
