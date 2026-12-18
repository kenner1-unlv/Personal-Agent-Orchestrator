# Tasks: Email metadata — issue60

## Setup
- [x] T001 Establish spec/checklist/plan/contracts and separate issue60/branch.

## Foundational evidence
- [x] T002 Implement bounded normalization/original marker proof in pao/email_metadata.py with synthetic tests.
- [x] T003 Implement scoped immutable candidate/readiness/search in pao/email_metadata_store.py; disposable PG corruption/atomicity tests.
- [x] T004 Add finite default-off private operator build/status/finalize in pao/email_metadata_cli.py; exact coverage/source CAS tests.

## US1 — Source attribution
- [x] T005 Integrate verified metadata into whole-budgeted packet and readable citation footer; unknown/time semantics tests.

## US2 — Meaning and metadata search
- [x] T006 Add opt-in metadata candidate leg to bounded retrieval without body/vector ID changes; sender/subject-only/mixed-parent tests.
- [x] T007 Test paraphrases, missing/ambiguous metadata, quoted headers, conflicting ETAs, stale/currentness and delivery policy.

## Delivery
- [ ] T008 Update status/roadmap, run Ruff/full pytest/Gitleaks, publish issue-linked stacked PR and fresh CI/Codex.
  - Local full disposable PG/vector suite1158 passed/1 platform skip; Windows873 passed/286 skips.
    Reviewed2eef8a0 passed CI/Codex with all three findings resolved. A native pilot exposed empty
    structured missing-result classification; safe handling and five regressions now need fresh review.
- [ ] T009 Separately validate native coverage/grants/performance/rollback and owner Telegram receipt/usefulness; no automatic merge.
  - [x] Native current DB backup/disposable restore, complete original-marker metadata coverage and
    SELECT-only role verification; staged settings/image, existing bot remains unchanged.
  - [ ] Install reviewed final classifier, complete direct-provider/owner Telegram acceptance.

T002 precedes T003/T004/T005; T006 depends T003/T005; T007 precedes T008; T009 requires reviewed
executable. Fixture preparation may be independent; this is not authorization for concurrent writers.
