# Tasks: hybrid retrieval — issue58 / PR59

## Setup
- [x] T001 Confirm owner scope, spec quality and explicit scoring math in spec.md/checklists/requirements.md and docs/hybrid-scoring.md.
- [x] T002 Capture plan/research/data/contracts/quickstart in this directory, keeping live promotion separate.

## US1 — Meaning-based candidates
- [x] T003 [P] [US1] Add pinned local embedding boundary/math in pao/embedding_provider.py and pao/hybrid_math.py with synthetic tests.
- [x] T004 [P] [US1] Add versioned exact scoped pgvector store and image in pao/hybrid_store.py and Dockerfile.pgvector with actual disposable PG tests.
- [x] T005 [US1] Add20-candidate provisional/selected original proof in pao/chat_retrieval.py and hybrid fusion in pao/hybrid_reader.py with scope/original tests.

## US2 — Incremental intact evidence
- [x] T006 [US2] Add bounded exact windows/cache-aware finite steps and private CLI in pao/hybrid_build.py and pao/hybrid_cli.py.
- [x] T007 [US2] Test resumption, full current coverage, source/window/vector corruption, whitespace eligibility, model/dimension versioning and short source CAS in tests/test_hybrid_*.py.

## US3 — Safe composition and quality
- [x] T008 [US3] Wire optional default-off calibrated hybrid policy in pao/chat_rag_config.py, close/grace/delivery lifecycle in pao/chat_evidence.py, test unchanged lexical mode and no silent fallback.
- [x] T009 [US3] Add36-answerable/6-absent fact-span oracle and finite synthetic benchmark in pao/hybrid_eval.py and pao/hybrid_benchmark.py.
- [x] T010 [US3] Add Linux/ARM vector CI and disposable recovery evidence in .github/workflows/ci.yml; executable cda836c passed full checks/current-head CI and clean completed Codex for PR59.
- [x] T011 [US3] Update issue58 and docs/STATUS.md with actual code/test evidence; do not claim mock scores are real semantic/model accuracy.

## Later adoption gates (not this code-only task)
- [x] T015 Implement measured bounded bulk backfill transactions and operator-only pinned metadata reuse, retaining per-batch original proof; fresh review required before installation.
- [ ] T012 Benchmark real pinned EmbeddingGemma/Bolt on Orin: held-out quality, latency, memory/residency and service impact; reviewed report.
- [ ] T013 Separately review/install PG image/extension, candidate private incremental backfill/complete coverage and rollback; integrate bounded source-update processing before unattended semantic operation.
- [ ] T014 Owner supervised Telegram natural question, useful cited answer and receipt acceptance.

Owner authorized these adoption gates before merge. Real synthetic held-out recall/packet recall
12/12 (lexical4/12), and four end-to-end Bolt cases passed. Backup/disposable restore and the
same-version vector-capable PostgreSQL image are staged. Backfill is incomplete; the bot remains
lexical. T012/T013 remain open for remaining performance/coverage checks; T014 is not yet run.
Earlier no-live-change statements below describe the initial code-only stage, not current staging.

T003/T004 independent;T005/T006 depend APIs;T008 follows reader/build;T009 follows actual pipeline;
T010 precedes publishing final readiness;T012-T014 remain explicit future gates. No new live model,
DB image/schema, backfill or bot change during this task. No sender/chronology/attachment/living-doc scope.

Code cda836c passed all hosted jobs (including x86/ARM vector suites) and completed clean Codex
review with both first-review findings fixed/resolved. Local vector full1055 passed/1 skip;
Windows802 passed/254 database/platform skips. This task-checkbox evidence-only follow-up needs
its own current-head checks before merge; no executable or live state changed.
