# Quickstart validation

1. Run Ruff/format and pytest using the configured project interpreter. Configure a disposable
   PAO_TEST_DATABASE_URL for the full PostgreSQL/SELECT-only integrity tests; never use production.
2. In synthetic Conversation tests verify supported fact -> one local provider call + cited output;
   absent corpus -> fixed missing response + zero calls; corruption/stale/revocation -> no answer.
3. Verify pause/cancel/uncertain-send and ordinary unconfigured-chat regressions remain unchanged.
4. Require Gitleaks, hosted CI and completed current-head Codex review before separate installation.
5. Follow [operator rollout](../../docs/telegram-rag.md), preserving the prior image/settings.
6. Use synthetic device/model evidence only in tool reports. The owner asks their business question
   in the paired Telegram chat; never paste its corpus evidence/model response into coding tools.
7. Record deployment flags and API acceptance separately from owner receipt and answer quality.
