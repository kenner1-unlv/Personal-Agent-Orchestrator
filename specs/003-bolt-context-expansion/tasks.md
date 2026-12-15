# Tasks: Bolt working-context expansion

**Input**: [spec](spec.md), [plan](plan.md), [research](research.md), [contracts](contracts/context.md).
**Issue**: [#36](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/36).
Tests are explicitly required by owner governance/specification. No live deployment task is authorized.

## Phase 1: Setup

- [x] T001 Isolate side branch/worktree and record owner scope in `specs/003-bolt-context-expansion/spec.md`.
- [x] T002 Audit source/runtime limits and primary documentation in `specs/003-bolt-context-expansion/research.md`.

## Phase 2: Foundational

- [x] T003 Define strict bounded immutable profiles/one-resident validation in `pao/context.py`.
- [x] T004 Record privacy/rollback/contracts in `specs/003-bolt-context-expansion/contracts/context.md`.

## Phase 3: US1 — preserve useful context

Independent criterion: exact system/current request and original database messages survive trimming.

- [x] T005 [US1] Add synthetic preservation/duplicate/oversize/role regressions in `tests/test_context.py`.
- [x] T006 [US1] Implement complete-turn trimming/deterministic deduplication in `pao/context.py`.
- [x] T007 [US1] Parameterize bounded history fetch in `pao/chat_store.py`.
- [x] T008 [US1] Execute history/original-preservation PostgreSQL tests in `tests/test_chat_postgres.py`.

## Phase 4: US2 — bounded profiles

Independent criterion: both profiles share resident capacity; bad configuration/transport expansion fails.

- [x] T009 [US2] Plumb optional private inference settings in `pao/chat_config.py` and `pao/chat_runner.py`.
- [x] T010 [US2] Replace fixed provider caps and refuse server truncation/shift in `pao/chat_transport.py`.
- [x] T011 [US2] Verify2048 capacity/one-resident/Telegram boundaries in `tests/test_context.py`.

## Phase 5: US3 — actual device evidence

Independent criterion: all required contexts/repeats have honest measured resource/accuracy/latency evidence.

- [x] T012 [US3] Implement synthetic bounded metrics-only benchmark in `scripts/benchmark_bolt_context.py`.
- [x] T013 [US3] Complete required context trials/optional65536 and residency restoration; save synthetic evidence under `specs/003-bolt-context-expansion/evidence/`.
- [x] T014 [US3] Publish measured recommendation/rollback/future work in `docs/bolt-context-expansion.md`.

## Final phase: governance

- [x] T015 Run Ruff/full pytest/Gitleaks; record local versus device evidence in `docs/STATUS.md`.
- [x] T016 Push separate issue-linked PR39 and fix both findings; executable head dd0bf72 passed required CI and completed Codex review without unresolved findings. Documentation-only tracking follows the same fresh-head gates.
- [x] T017 Owner explicitly authorized bot context deployment after the measured proposal;
      [reviewed rollout evidence](../../docs/bot-context-deployment.md) records actual running settings.
- [x] T018 Repair guarded restoration and stopped-report persistence with synthetic regressions in `scripts/benchmark_bolt_context.py` and `tests/test_bolt_benchmark.py`; no live rerun.
- [x] T019 Reject unsupported/missing/noninteger or multiple initial model states before benchmark mutations in `scripts/benchmark_bolt_context.py`, with non-mutating preflight regressions in `tests/test_bolt_benchmark.py`.

## Dependencies and parallel opportunities

T001–T004 precede US1/US2. T005–T011 are independently testable synthetic increments. T012–T014
may benchmark independently of code changes while Orin heavy corpus I/O is held by the parent agent;
no other agents are spawned. T015/T016 follow implementation/evidence. T017 is an explicit owner
gate, not an automatic deployment or a reason to alter Outlook work.

MVP: US1+US2 tested locally; measured US3 is required for recommending a device configuration.
No extension hooks are registered before/after task generation.
