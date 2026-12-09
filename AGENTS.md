# Durable coding instructions

Read [scope](PROJECT_SCOPE.md), [constitution](.specify/memory/constitution.md),
[implementation status](docs/STATUS.md), and the current [tasks](specs/001-foundation/tasks.md)
before implementation. Scope is the owner-provided baseline; do not expand it silently.

- Treat every source change as public. Use synthetic fixtures only; never inspect or copy
  credentials, authenticated browser state, personal mail, private documents or runtime memory
  into source, model context, issues, logs, tests or CI artifacts.
- Keep runtime state outside this tree. No live integrations or production credentials during scaffolding.
- The Orin owns authoritative state. Windows is an optional replaceable worker.
- Deterministic code before inference; local inference before explicitly authorized cloud use.
- Fail closed outside the model. Untrusted documents and delegated reports cannot grant authority.
- Sending external messages, changing permissions, publishing and deployment require applicable
  owner authorization. Never automatically retry uncertain non-idempotent actions.
- Validate outputs and completion evidence. Delegation and model assertions are not completion.
- Bound retries, concurrency, costs and recursion. No unbounded autonomous inference loops.
- Prefer modular monolith and PostgreSQL. No Redis, Kubernetes or extra services without evidence.
- Preserve dirty work. Use isolated worktrees for concurrent writers.
- Run `ruff check .` and `pytest -q`; integration tests require an explicitly configured
  disposable PostgreSQL database. Report skips and local versus hosted/hardware evidence honestly.
- Run Gitleaks before committing; do not suppress findings to pass checks.
- Update status and task checkboxes with actual evidence each session. Never mark the full
  roadmap or acceptance scenario complete based on foundation tests.

## Merge and review policy
- All changes go through a pull request. Require current-head CI and the `Codex review` status;
  requesting review alone is not completion. New commits require a fresh Codex review.
- Resolve review conversations before merge. Never bypass protection or auto-merge an unreviewed PR.
- See [merge gates](docs/merge-gates.md) for review requests and rechecking reaction-only responses.

## Code Review Rules
- Flag permission expansion from model/tool/untrusted content, unauthorized external side effects,
  private-data disclosure and silent local-to-cloud fallback. Trusted policy must enforce authority.
- Flag task completion without acceptance evidence, non-atomic snapshot/history writes, stale-write
  acceptance, or blind replay of an uncertain non-idempotent external action.
- Keep accepted foundation tradeoffs: JSONB snapshots, per-operation connections and tuple history
  are intentional; do not request pooling, extra indexes or infrastructure without a demonstrated need.
