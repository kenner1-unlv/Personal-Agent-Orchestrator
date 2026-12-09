# Implementation status — 2026-12-09

## Resume here
Owner baseline: [PROJECT_SCOPE.md](../PROJECT_SCOPE.md). Governance:
[constitution](../.specify/memory/constitution.md). Current feature:
[foundation specification](../specs/001-foundation/spec.md). Next work:
[task backlog](../specs/001-foundation/tasks.md), starting with T008/T009/T013/T014.

## Delivered
- Existing Spec Kit initialized; constitution 1.0.0, architecture, ADR, security guidance,
  hardware/service gates, phased plan, data-model/interface definitions and dependency backlog.
- Public-safe ignore rules, placeholder configuration, Gitleaks hook and CI definitions.
  Pre-commit hook installed locally (Git shares its hook directory between worktrees).
- Python package and frozen uv lock, validated contracts, PostgreSQL task persistence and ordered
  atomic audit events, idempotent creation, optimistic concurrent transitions and completion guard.
- Fail-closed synthetic dispatcher, payload-free diagnostic events, external runtime-path guard.
- Executable synthetic review driver, clearly identified as mock behavior, not Outlook or inference.

## Executed evidence
Windows x86-64 / Python 3.14.7; Docker Linux PostgreSQL 17, synthetic disposable database:
- `uv run --frozen --extra dev pytest -q`: **23 passed** (18 core + 5 PostgreSQL tests), no skips.
- `uv run --frozen --extra dev ruff check .`: **passed**.
- `uv run --frozen --extra dev ruff format --check .`: **passed**.
- Gitleaks v8.24.3 directory scan, redacted output: **no leaks found**. This was a working-tree
  scan, not proof about every future commit or a private-document-content audit.
- Synthetic driver completed once, reran without duplicate work, then returned **already completed**
  from a new Python process after PostgreSQL container restart with data in its Docker volume.
- Ignore probes confirmed environment files, runtime data, browser state and virtual environment
  are excluded. Owner attachment snapshot was read only; repository scope copy was preserved.

Resolved validation issues: initial editable installation preceded package creation and needed
reinstallation; Docker reassigned the ephemeral host port on restart and tests needed rediscovery.
The first tmpfs-only test database was intentionally disposable; restart-persistence verification used
a Docker volume instead. Final tests above ran against the rediscovered live port and passed.
Semantic editor unavailable because PowerShell 7 was missing; no tool installation was required.

## CI activation and merge policy — 2026-12-09
Owner authorized activating CI and requiring Codex review before merges. The remote was already
public and empty; visibility was not changed. Published a minimal gate-only bootstrap to main,
then enabled branch protection requiring the three platform/Python test jobs, `secrets` and
`Codex review`, each bound to GitHub Actions (app ID 15368). Strict up-to-date checks,
resolved review conversations, admin enforcement, no force pushes and no branch deletion are enabled.
No extra human approval is required; the requested minimum is Codex review plus CI.
Foundation/application changes are submitted separately for review, not merged automatically.
See [merge gates](merge-gates.md) for exact-head requests and the reaction-only recheck procedure.

Additional local validation: six Node review-gate tests passed; Python/PostgreSQL tests remain
23 passed. The gate checks verified connector bot identity, exact head SHA and completed review;
stale/dismissed/spoofed/in-progress responses do not pass. Hosted PR results are tracked separately.
The connected Codex integration is already configured to review opened PRs; this was observed on
PR #1. Its live structured completion summary includes the full reviewed SHA and unresolved-finding
state; the gate supports that authenticated summary in addition to formal reviews and reactions.
Codex's review of a subsequent gate revision identified a P1 conflicting-evidence precedence bug.
A regression test reproduced failure before the fix and passed afterward: current blocking reviews
and unresolved summaries now take precedence over every clean summary regardless of order.
That correction is submitted for fresh Codex review; it is not self-certified as independently reviewed.

## Not completed / not verified
- Hosted CI passed on foundation PR #1 (both push and pull-request runs): three platform/Python
  jobs and secret scan. Codex completed the initial head review with no major findings; subsequent
  gate refinements require fresh review. Use PR #1's live statuses for the latest head rather than
  treating an earlier review as transferable. Branch protection is verified active.
- The bootstrap PR-open trigger was rejected by GitHub's public-repository policy. Working
  comment/review/manual paths enforce the gate; the PR replaces the rejected trigger with trusted
  CI-completion metadata handling. No platform policy was relaxed.
- ARM64 and Python 3.11 CI definitions exist but were not executed locally; no Orin contacted.
- No versioned migrations, job claiming/leases, automated crash reconciliation, scheduler,
  standing responsibilities, conversations, FastAPI, SvelteKit or phone UI.
- No local/cloud inference, Codex delegation, worker transport, Outlook, document archive,
  retrieval, attachment validation or real service access.
- No authenticated API boundary, per-resource authorization or usable approval issuance.
  Approval-required actions remain denied, not implicitly approved.
- Completion evidence is structurally checked; original artifact verification is not implemented.
- This is **Phase 0 plus the initial Phase 1 task core**, not Phase 1 completion and not the
  full 13-step administrative acceptance scenario. Dependency compatibility on Jetson remains gated.
- No production credentials requested, private data ingested, paid API inference, application
  deployment, merge or repository visibility change performed. CI workflows and public-safe
  foundation source are published under the owner's CI/review setup authorization.

## Environment cleanup
Disposable PostgreSQL test container and its anonymous data volume are removed after checks.
The downloaded PostgreSQL and Gitleaks images remain cached by Docker. Development virtual
environment remains ignored in the worktree. Recreate the test service using the
[quickstart](../specs/001-foundation/quickstart.md); rediscover its port after each restart.
