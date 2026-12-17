# Tasks: Telegram RAG answers (issue56 / T033)

## Setup and foundation
- [x] T001 Confirm bounded read-only owner scope in spec.md and checklists/requirements.md.
- [x] T002 Document architecture, contracts and rollout gates in plan.md/research.md/data-model.md.
- [x] T003 Implement owner-bound private standing policy in pao/chat_rag_config.py and tests/test_chat_rag_config.py.

## US1 — Cited document answers
- [x] T004 [P] [US1] Implement original-verified SELECT-only reader in pao/chat_retrieval.py and tests/test_chat_retrieval.py.
- [x] T005 [P] [US1] Implement bounded local-model packet/citation wrapper in pao/chat_evidence.py and tests/test_chat_evidence.py.
- [x] T006 [US1] Wire optional trusted retrieval in pao/chat_config.py and pao/chat_runner.py.
- [x] T007 [US1] Prove full existing Conversation path with synthetic store/model/transport in tests/test_chat_rag_config.py.

## US2 — Missing/limited evidence
- [x] T008 [US2] Test no-evidence zero-call, stale/corrupt data and unsupported/latest limits in tests/test_chat_evidence.py.

## US3 — Controls and deployment
- [x] T009 [US3] Test binding changes, disabled policy, pause/cancel and no generic fallback in tests/test_chat_rag_config.py.
- [x] T010 [US3] Run Ruff/format/full pytest/disposable PG/Gitleaks; executable519cd7e completed current-head CI/Codex on PR57.
- [x] T011 [US3] Separately install reviewed image/private read-only mounts/settings and synthetic target/model validation; docs/telegram-rag.md.
- [ ] T012 [US3] Owner supervised Telegram question and separate receipt/answer-quality confirmation; docs/telegram-rag.md.

## Dependencies and parallel work
T001-T003 precede integration. T004 and T005 have distinct modules and can proceed in parallel.
T006-T009 require both implementations. T010 precedes any deployment. T011 precedes T012.
No sender enrichment, attachment extraction, cloud, actions, new schema or model replacement.

Actual ARM90 synthetic tests and 2 finite real Bolt fact checks passed; missing evidence made zero
additional calls. Default-disabled refusal, readonly role/current source access, controlled restart,
single-poller lock and atomic policy replacement visibility passed. Normal chat retrieval is enabled;
owner private-question confirmation remains pending. This evidence-only head requires fresh review;
installed executable remains519cd7e. No full corpus/attachment/latest-sender claim is implied.
