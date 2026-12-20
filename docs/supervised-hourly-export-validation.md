# Supervised hourly export and raw-intake validation

Owner-supervised native trial,2026-12-19 Pacific time. Refs issue65, PR69-71. Private identities,
message/file names, corpus identifiers, credentials, source text and diagnostic output remain
outside Git. This report deliberately does not claim a complete automated filing loop.

## Verified on actual PC and ARM64 Orin

- Reviewed Windows package installed into a private runtime environment. Expected business
  account uniquely matched; profile/store captured privately; populated export directory reused.
- Exporter/adapter/scope pins and unlocked interactive session verified. A package-cache hardlink
  was replaced with identical private bytes, not accepted by weakening link checks.
- Dedicated restricted SSH key enrolled for the fixed worker protocol. Isolated automation
  database/schema initialized. No general PC shell endpoint or hourly timer installed.
- Native job claimed once under current policy/fence. After at least60s online profile observation,
  stable downloaded local snapshots passed. Pinned one-shot AllMail exporter ran, exactly one
  zero-failure completion counter accepted, and post-export snapshot matched.
- Expected complete-message membership and original file hashes verified. Hashed local proof,
  scoped inventory and journal retained. Local result: export_pending_intake, not filed/sent.
- Existing raw-intake enrollment matched the same export directory. Its finite transfer returned
  intake_ready/accepted. A separate Orin connection reopened the durable receipt and independently
  rehashed accepted archive manifests and original bytes. No optional RAG-processing hook requested;
  existing raw intake retains its normal lightweight indexing behavior.

## Stopped attempts and correction

The first attempt passed readiness but produced no accepted final export proof. It was stopped,
fenced and preserved without replay. Reviewed PR70 added run/fence-bound fixed-enum diagnostics;
the separate diagnostic attempt identified export_completion_unverified. Static inspection of
the pinned exporter's summary template (not mail content) showed an explanatory suffix rejected
by the adapter's bare-line parser. PR71 supports that sentence while requiring exactly one anchored
counter, rejecting nonzero/missing/malformed/duplicate/multiline markers. A new supervised job
then passed local export acceptance. No failed attempt was represented as successful.

## Limits / current state

This is bounded downloaded-local coverage, not exhaustive server mailbox freshness. Previously
completed exporter entries are reused; in-place mutation refresh is not proven. Existing originals
and every trial journal/proof are preserved. Successful export evidence remains pending downstream
retirement, not permission to export again. The overall test workflow is incomplete; its expired
collection lease was conservatively fenced after the component trial, not reset to fabricate success.

Schedule, worker execution/dispatch and Filebot dispatch are off. No Filebot/Trello job, inventory
posting, external reply or owner Telegram result was triggered. Existing chat/database services
were not restarted, and no Bolt configuration changed.

## Next integration work

Compose raw transfer into the same fenced Windows run, maintaining leases through scans/transfer;
bind verified archive receipts to the job and retire journals only against durable acceptance.
Then connect scoped approved Filebot ledger/filing and validated result return to the paired owner's
Telegram outbox. Full supervised export/transfer/handoff/filing/summary/delivery/restart acceptance
must precede the hourly timer. Hourly checks remain Mon-Fri05:00 through before18:00 Pacific;
offline work coalesces and manual requests do not duplicate pending/uncertain actions.
