# Implementation tasks

## Research and contracts
- [x] W001 Read scope, constitution, status, Outlook contract and actual implementation.
- [x] W002 Create issue65, isolated branch and Spec Kit feature; establish six routine report names.
- [x] W003 Verify supported existing-session AHP discovery with a read-only native probe.
- [x] W004 Record design, model, bounded wire and acceptance gates.

## First reviewed bridge slice
- [x] W005 Strict policy/source/handoff/summary contracts; reject source/authority mismatch.
- [x] W006 Orin outbox, explicit migration, schema checks, fencing and overlap guard.
- [x] W007 Restricted SSH wire and bounded Windows AHP worker; host ack distinct from result.
- [x] W008 Crash/lost-ack reconciliation without replay; run-scoped output only; no tool approval.
- [x] W009 Synthetic Node/Python/disposable PG tests, Ruff, Gitleaks and current-head CI/Codex.
  - Local: latest Linux/disposable PG+vector suite1224 passed/1 platform skip; Windows suite1153
    passed/70 platform/vector skips before the final two synthetic regressions. All31 new Python
    contract/PG cases passed; Node Windows17 passed/1 POSIX permission skip. Ruff/format and Gitleaks
    directory/hook scans pass. Initial overlapping DB suites invalidated topology assertions;
    the full sequential Linux rerun passed. Executable27b92b2 passed all hosted push/PR CI jobs
    and current-head Codex review with no findings or unresolved threads. Later documentation heads
    still require fresh checks/review before merge; this does not satisfy W010-W017.

## Remaining weekly gates (not established by bridge)
- [ ] W018 Deterministic hourly queue, offline coalescing, owner Run now and quiet Windows children.
  - Core intent store and owner CLI candidate; collection clock moved to actual claim through
    explicit schema v2 migration. Unit/disposable PG tests cover window/DST, concurrency, restart,
    no offline deadline consumption, duplicate Run now and lost admission response. Fixed enrolled
    worker admission wire and optional owner-only /filebot_run control are implemented candidates.
    Windows client/enrollment, enabling private command settings, Telegram report wiring and
    supervised end-to-end remain open. No live timer or command was enabled.
- [ ] W010 Final-ready incremental receipt/original resolver and exact source access for Filing.
  - Candidate resolver verifies current ready snapshot, independent incremental batch receipts,
    exact manifest/request/group/object membership, original hashes, complete marker/attachments
    and current authorization. Six synthetic/disposable-PG cases pass. Baseline imports without
    incremental receipts fail closed. No live source tool or Filing permission grant is installed;
    W010 remains incomplete until reviewed source access is connected.
- [ ] W011 Pinned Windows AllMail job, exact profile/account and preserved destination.
  - Native owner-supervised export component passed after reviewed PR70/71 fixes. Private account/
    profile/store pins, expected markers and file hashes verified; no new download directory.
    Full automatic lifecycle/receipt retirement still unbuilt, so task stays open.
  - Disabled one-shot runner candidate pins exporter/adapter hashes, profile/store and existing
    export root. Atomic local journal blocks duplicate claims/exports after uncertainty. Awaiting
    current-head CI/review, private enrollment and actual supervised Windows export.
- [ ] W012 Minimum60s plus bounded sync readiness; process outcome and complete markers.
  - Native local readiness/export acceptance and separate raw Orin archive receipt/byte rehash passed;
    not global server freshness or a completed same-run automated workflow. [Evidence](../../docs/supervised-hourly-export-validation.md).
  - Adapter candidate observes60s after verified online profile, bounded stable downloaded local
    AllMail snapshots, exporter zero-failure summary and unchanged post-export snapshot. Python
    independently checks expected completed message IDs and file hashes. This is local coverage,
    not server mailbox freshness, Orin archive acceptance or filing completion.
- [ ] W013 Official controls: four Park Street and two DISTILL x5 reports.
- [ ] W014 Private Orin browser/auth storage; authentication_required/incomplete stop behavior.
- [ ] W015 Bounded approved Filebot/Trello filing, existing-ledger dedup and deterministic permissions.
  - [x] Local opt-in financial reference comparison, late ledger check and synthetic
    lost-response recovery. Externally marked successes without byte proof are review only.
  - [ ] Enroll supplier/card routes privately after review and verify the installed worker
    against an eligible document without independent writers or prior uncertain outcomes.
  - Owner clarified routine existing Trello sorting/descriptive attachment filing is intended;
    implement exact standing board/directory/action scope before enabling it. Existing AHP bridge
    remains triage-only until that grant exists. External replies, inventory uploads and ambiguous
    business changes still require owner review; do not replace the existing ledger/outbox.
- [ ] W016 Reviewed install, supervised export/transfer/handoff/summary and restart acceptance.
  - [x] Reproduce missing Outlook active-object registration and test guarded attachment
    without launching a second instance. First supervised attempt stopped before export.
  - [ ] Verify the new adapter pin and actual end-to-end result before activation.
- [ ] W017 Owner weekday/time, DST/catch-up design and explicit reviewed weekly activation.
  - Owner clarified hourly weekdays06:00 through17:00 America/Los_Angeles (18:00 exclusive).
    New private policy selects start_hour6; legacy5am policy serialization stays unchanged.

## Owner update: job-scoped agents and reusable authentication

- [x] W028 Implement candidate official upload transport/broker, fresh bounded attachment planner,
  existing-index retry states and existing-ledger verified commit/mirror repair with synthetic tests.
  [Issue80](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/80);
  [candidate boundary](../../docs/filebot-finite-filing.md). No live upload/grant or installed loop.
- [x] W029 Implement the same-run export/receipt/finite filing/existing-report route, authoritative
  Orin outcomes and pending retirement. The supported hourly_cycle entry point passes actual
  disposable-PostgreSQL integration, including lost finish acknowledgment without duplicate export,
  inference, upload or owner-queue insertion. Native reviewed installation/acceptance remains W030.
- [ ] W030 Reviewed install, reusable machine upload credential/grant enrollment, actual remote
  upload/readback, same-window outage/restart recovery and one verified owner summary. Scheduling
  remains disabled; component tests cannot mark W015/W016/W017 complete.
  - [x] Reviewed main staged on both nodes; private audit backup and additive candidate-state setup.
  - [x] Restricted SSH enrollment, native owner-notification readiness and approved Trello read.
  - [x] Native unavailable-Trello export/intake/wait/report/finish path; owner phone confirmation.
  - [x] Approved access restored and native read-only recovery verified.
  - [ ] Preserve/canonicalize legacy connector ARIs at REST boundary; current strict check stops safely.
  - [ ] Actual clear upload/readback, restart/duplicate acceptance, then scheduler activation.
- [x] W024 Implement deterministic current-receipt ingestion reports using existing owner Telegram
  queue, with duplicate/uncertain-write fencing and explicit incomplete/no-change distinctions.
  Candidate tests only; [issue74](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/74).
- [x] W025 Merge reviewed report slice to main, install, run one actual exported-folder check and
  verify a single Telegram report. API acceptance is separate from owner phone receipt.
  - PR75 merged to main before install. Native unchanged-folder receipt revalidated, canonical
    warning checks clean; Telegram accepted exactly one send and owner confirmed phone receipt.
- [x] W026 Implement explicit packet-only CLI transport, current-source material verification,
  established-ledger read-only projection and draft relay with synthetic/disposable-PG tests.
  Candidate only; [issue76](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/76).
- [ ] W027 Reviewed main merge/install, native synthetic worker/capability trial and one draft
  notification; then eligible business-source usefulness/restart acceptance before activation.
- [x] W019 Implement versioned roles/profiles, deterministic per-run session identity and durable
  create intent; bounded supported AHP creation/reconciliation with no uncertain respawn.
  Candidate only: synthetic host and disposable database tests, not native job completion.
- [x] W020 Define exact service grants, deny-before-credential broker and existing-ledger injection;
  private one-time credential provisioning and saved-session/automatic-login helper with fixtures.
  No real website credentials, account actions or browser state used in implementation.
- [ ] W021 Connect and verify the established Filebot ledger/checkpoint/outbox adapter, restrictive
  native provider/tool configuration and reviewed source access. Do not substitute role text.
- [ ] W022 Provision exact service resources/operations and credentials privately; implement/verify
  concrete Trello, Park Street, DISTILL x5 and Tower adapters before authorizing their actions.
- [ ] W023 Supervised fresh-job export/archive/triage/report/restart acceptance, then owner activation.
  - PR73 CI/Codex passed and reviewed executable bd7e1f9 is installed side-by-side on both nodes.
    Native status/import and Windows bridge fixture checks pass; grants/dispatch/schedule remain
    disabled. This partial installation does not establish W021-W023 or full-loop completion.
