# Validation guide

1. `npm ci --ignore-scripts` then `npm test` in bridge; repository `ruff check .`,
   `ruff format --check .`, `pytest -q`. DB tests require an explicitly disposable DSN.
2. Read-only probe: `node bridge/probe.mjs <pinned-code-executable> <existing-ahp-session>`.
   Output contains fixed status/protocol only, never endpoint credentials/history.
3. After current-head CI/Codex review: explicit optional migration, private runtime settings,
   dedicated forced-command SSH and synthetic restart/disconnect validation. Wire cannot migrate.
4. Complete final-ready receipt resolver, verified source access and restrictive Filing execution
   policy before real handoff. Validate one supervised intake, actual host ack and source-linked
   summary. Keep business data private.
5. Complete AllMail/readiness and six official report controls. Stop auth/MFA/incomplete sources.
   Verify export, transfer, existing-ledger dedup, handoff, summary and restart separately.
6. Owner selects weekday/time; separately review DST/catch-up and activation. This slice cannot
   enable the weekly schedule.
