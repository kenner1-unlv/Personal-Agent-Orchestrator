# Validation quickstart

For Spec Kit scripts, set SPECIFY_FEATURE_DIRECTORY to specs/003-bolt-context-expansion in this
isolated worktree. No global feature pointer is committed, so the main Outlook feature stays untouched.

1. Use an isolated worktree and `uv sync --frozen --extra dev`.
2. Run `uv run --frozen --extra dev ruff check .`, format check and `pytest -q`.
   PostgreSQL tests require an explicitly disposable configured database; never use live mail/chat DB.
3. Verify tests preserve exact system/current request/original rows, retain more than12 small messages,
   reject bad limits/role injection, share resident num_ctx and cannot expand Telegram output.
4. Run the benchmark only on the owner-authorized Orin with the existing local Bolt model. Output
   directory must be outside source; prompts are generated synthetic fixtures. Optional activity
   connection file is consumed locally only for aggregate busy counts, never emitted.
5. Inspect synthetic metrics/recommendation in the report. All required sizes/retrieval repeats and
   headroom/service checks must be reported, including failures/skips, cold versus warm differences.
6. Require current-head CI/Codex review. The owner reviews recommendation before editing private live
   settings or restarting the service. This change performs neither operation.

Rollback: omit the inference table or restore explicit4096/512 profiles/resident4096. Preserve the
previous reviewed chat image and private settings. No DB rollback/migration is needed.
