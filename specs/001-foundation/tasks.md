# Prioritized tasks and dependencies

## Setup / public-safe foundation (US1, P1)
- [x] T001 Establish owner scope, constitution, durable agent instructions and architecture.
- [x] T002 Add ignore rules, placeholder env, secrets/incident guidance, scanner hook and CI.
- [x] T003 Initialize existing Spec Kit and capture plan, contracts, assumptions and status.
- [x] T004 Configure remote required checks/branch protections after owner authorization.

## Foundational task core (US2, P1; depends T001–T003)
- [x] T005 Implement strict task/evaluation contracts and completion state guard.
- [x] T006 Implement PostgreSQL idempotency, transactional history and versioned updates.
- [x] T007 Test reconnect persistence, duplicate requests, stale/concurrent updates and rollback.
- [x] T008 Add versioned migrations, durable backups/restore tests and schema compatibility checks.
  - Draft [contracts and acceptance cases](../002-durable-persistence/contracts/README.md) exist;
    issue [#9](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/9) is complete;
    [recovery/live validation evidence](../../docs/live-chat-validation.md) records actual deployment.
- [ ] T009 Add lease/fencing-based job claiming, restart reconciliation and bounded retries.

## Authorized synthetic review (US3, P1; depends T005–T007)
- [x] T010 Implement fail-closed mock dispatcher and strict argument/result validation.
- [x] T011 Add allowlisted safe diagnostics and outside-source runtime path guard.
- [x] T012 Add synthetic review driver and rerun-idempotency integration test.
- [ ] T013 Add tool metadata registry and objective-specific artifact/evidence verification.
- [ ] T014 Add resource-scoped policies and exact-action expiring approval lifecycle.

## Complete Phase 1 (P1; depends T008–T014)
- [ ] T015 Persist conversations, responsibility proposals, schedules, pause controls and cursors.
- [ ] T016 Implement authenticated private FastAPI endpoints and owner identity boundary.
- [ ] T017 Implement bounded local inference with official compatibility/licensing research and mocks.
  - [Qwen/Devstral synthetic smoke trial](../../docs/qwen-trial-2026-12-14.md) verified local
    GPU execution; provider implementation and broader evaluation are still outstanding.
  - [Bolt E4B trial](../../docs/bolt-trial-2026-12-14.md) passed the same five cases on an
    isolated newer runtime; persistent provider routing remains unimplemented.
- [ ] T018 Test scheduled synthetic task across process/database restart; no cloud fallback.

## Later slices

- [ ] T038 Locate original business documents from owner chat; see [document lookup](../../docs/document-lookup.md).
  - [x] Local material vocabulary, ranked bottle/glass matches, supplier-scoped units
    and original-marker rechecks. No packaging-state inference.
  - [x] Local-only archive lookup and original verification, with no board or filing dependency.
  - [x] Bounded content index, local OCR and page/sheet/row locators with synthetic tests.
  - [ ] Reviewed Orin installation, private archive backfill, coverage and owner acceptance.
  - [ ] Refresh after accepted intake, independently of filing; verify original before delivery.
  - [ ] Expand related email passages within existing budgets. No model training here.
- [ ] T037 Reviewed weekly Filebot workflow with Orin authority and supported existing-session bridge.
  - [Issue65](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/65) /
    [feature014](../014-weekly-filebot/tasks.md). Bridge candidate is not weekly acceptance;
    schedule stays disabled pending verified source access, AllMail/readiness, six official exports,
    restrictive Filebot permissions, reviewed deployment and supervised end-to-end evidence.

### Early Phase 1 messaging (owner reprioritization)
- [x] T025 Deliver owner-only Telegram messaging with bounded local Bolt, durable conversation
  receipt/cursors, deterministic /status and /pause, and mocked transport tests.
  - Issue [#27](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/27).
    Depends on T008/T017 and conversation/identity subsets of T015/T016, not the entire Phase 5 UI.
    Real tool actions still require T013/T014. See [next slices](../../docs/next-roadmap-slice.md).
  - Local implementation and mocked tests exist; [provisioning/rollout](../../docs/telegram-setup.md)
    passed reviewed deployment and actual owner/control/restart acceptance. Chat/database startup
    is enabled; no tool execution or cloud fallback was enabled. See [live validation](../../docs/live-chat-validation.md).

### Remaining later phases
- [ ] T036 Conversational answers, verified sources on demand and component-aware follow-ups.
  - [Issue63](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/63) /
    [feature013](../013-conversational-evidence/tasks.md). Preserve internal proof; remove technical
    display burden. Native word-match audit is not intended-fact acceptance. No new permissions,
    attachment parsing, cloud/tools or uncertain-send recovery (separate issue62).
- [ ] T035 Source-verified email sender/subject/time metadata in natural-language retrieval.
  - [Issue60](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/60) /
    [feature012](../012-email-metadata/tasks.md). Default-off derived metadata candidate and
    original-verified evidence/citations; code/tests in progress on separate stacked branch.
    Sent/received/event times remain distinct; missing SMTP identity is not guessed. No attachments,
    cost calculation, latest-mailbox guarantee or new live metadata access is implied.
- [ ] T034 Natural-language hybrid retrieval using local embeddings plus PostgreSQL full-text search.
  - [Issue58](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/58) /
    [concrete component and validation plan](../../docs/hybrid-retrieval-plan.md). Candidate
    EmbeddingGemma via Ollama, pgvector in PostgreSQL17, versioned incremental backfill and rank
    fusion; evaluate natural questions without exact identifiers. [Feature011](../011-hybrid-retrieval/tasks.md)
    implements candidate code/math on PR59; real quality/hardware/promotion gates remain, no runtime change;
    sender/date recovery, latest-email ordering, attachments and living documents remain separate.
- [ ] T033 Connect normal Telegram/Bolt chat to bounded current source-cited read-only RAG.
  - [Issue56](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/56),
    [feature010 tasks](../010-telegram-rag/tasks.md). Implementation/tests in progress; current-head
    review, separate target/model validation and owner question/receipt remain gates. No new tools,
    cloud, attachment extraction, latest-sender proof or original/index mutation.
- [ ] T031 Incremental accepted-data canonical/dedup processing and checkpoint-current RAG views.
  - [Issue52](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/52),
    [feature008 tasks](../008-incremental-rag-processing/tasks.md). Raw legitimate delta accepted/
    rehashed; downstream metadata-only no-copy/currentness processing is tested locally but not
    installed or claimed current yet. Same folder scope, no model/bot/permission bypass.
- [ ] T030 Bounded candidate email passage retrieval and synthetic local Bolt evaluation.
  - [Issue #50](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/50),
    [feature007 tasks](../007-bounded-passage-retrieval/tasks.md). Full-body passages and finite
    evidence packets are implemented/tested locally; current-head review and actual model/device
    measurements remain gates. No index promotion, embedding, attachment extraction or bot change.
- [x] T029 Canonical evidence cleanup and separate source-linked attachment identity.
  - [Issue #46](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/46),
    [feature006 tasks](../006-canonical-evidence/tasks.md). Reviewed PR47/49, actual private
    generation/validation and independent persisted readback passed. Originals and active index
    remain unchanged; extraction and index promotion remain separate future work.
- [ ] T028 One-shot completed-folder observations and authorized Orin intake/analysis.
  - [Feature 005](../005-folder-check-intake/spec.md) / [delivery tasks](../005-folder-check-intake/tasks.md).
    Producer exists; authenticated notices, standing-scope intake and processing are not yet deployed.
- [x] T027 Ingest pinned existing-export corpus intact and establish local source-cited retrieval.
  - [Issue #37](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/37),
    [scoped spec/tasks](../004-corpus-ingestion/tasks.md). Normal files first, oversized intact
    files last; no new mail-download directory. Full RAG/attachment extraction is not implied.
    [Live baseline acceptance](../../docs/corpus-live-validation.md) verifies private archival,
    finalized lexical index and original-resolving citations; no generated-answer claim.
- [ ] T026 Automate the existing classic-Outlook export via a scoped Windows worker.
  - Owner confirmed the Filebot reuse direction; [issue #34](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/34)
    and [draft contract](../../docs/outlook-worker-contract.md) record the local-spool to Orin path.
    Deliver T013/T014 and T009/T019 authorization/worker subsets before any live action;
    use T020 for archive/retrieval. No worker or unattended export enabled.
  - [x] Pure exact-binding export policy and byte-manifest integrity gate; 39 synthetic tests.
  - [x] Synthetic one-job lease/receipt/archive and outbound SSH worker implementation;
        PostgreSQL crash/backup/restore tests and Windows adapter parsing verified locally.
  - [x] Runtime commit c9a59c7 passed CI/Codex review, restricted enrollment and separate installation.
  - [x] Supervised live SSH worker, lost-ack/process-restart reconciliation and one existing-export
        read-only import. See [live evidence](../../docs/windows-worker-live-validation.md).
  - [ ] Automatic server synchronization, incremental/full-corpus ingestion, retrieval and scheduling;
        these are not implied by the supervised trial. See [trial gates](../../docs/export-worker-trial.md).
- [ ] T019 Phase 2 worker enrollment/heartbeat/cancellation, transfers and interactive locks; depends T018.
- [ ] T020 Phase 3 mock email/attachment archive and original retrieval; depends T013/T018.
- [ ] T021 Demonstrate every section-28 scenario step including distinct incomplete/failure states;
  depends T020. Only then authorize a real-service integration separately.
- [ ] T022 Phase 4 official Codex adapter, budgets, isolation and independent verification; depends T019.
- [ ] T023 Phase 5 responsive SvelteKit/phone UI and controlled procedural learning; depends T014/T016.
- [ ] T024 Phase 6 MCP/additional nodes/providers and public release gates; depends prior slice evidence.

Independent work after the core: deployment research and CI review can proceed independently;
frontend and worker work must not bypass API identity/permission prerequisites. These are task
dependencies, not an instruction to launch parallel agents. Checkboxes reflect implemented local
artifacts, not hosted CI, deployment or full roadmap completion.
