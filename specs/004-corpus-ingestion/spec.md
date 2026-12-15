# Existing-export corpus and local retrieval

Owner direction, 2026-12-14. Tracks [T027/#37](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/37).
Baseline: [owner scope](../../PROJECT_SCOPE.md), [constitution](../../.specify/memory/constitution.md),
and merged [supervised worker evidence](../../docs/windows-worker-live-validation.md).

## User stories / acceptance

1. Preserve the existing completed export folder without rerunning Outlook or creating another
   download directory. Inventory original messages, bodies, completion metadata and declared
   attachments; reject links, missing/nonregular files, malformed markers, hash changes and races.
2. Pin that inventory by SHA-256 in trusted configuration on both machines. Every job identifies
   one deterministic batch. Ordinary files up to32MiB precede oversized singleton batches; all
   originals remain intact. A raised64MiB batch cap includes metadata. Files too large for that
   bounded cap fail explicitly; never silently split, omit or truncate original files.
3. Resume interrupted transfer using durable receipts and exact pinned bytes. At most three
   attempts per batch, with owner-only explicit replacement of expired/cancelled attempts.
   Accepted batches are not resent; partial archives never satisfy complete coverage.
4. Independently verify every accepted artifact and complete batch coverage on the Orin before
   indexing. Preserve originals/provenance even if later parsing/indexing fails.
5. Establish bounded PostgreSQL lexical retrieval over exported email body/metadata, source
   citations and untrusted-source context fragments. Mark body/metadata truncation and decode
   failures explicitly. Keep attachment extraction and semantic embeddings visibly incomplete.
6. Keep source/fixtures/public diagnostics synthetic. Actual application ingestion may consume
   owner-authorized private data only outside source; never display its contents in coding-agent
   context, public issues, tests, CI or logs. No cloud, Telegram disclosure or model tool permission.

## Non-goals

No mailbox API/synchronization, new download folder, document execution, background scheduler,
expanded worker permissions, new services or automatic embedding-model installation. Text may
later be split into embedding passages while the archived originals remain intact. The parallel
Bolt context task is separate, with its own issue/worktree/PR and deployment-review gate.

## Required negative cases

Incomplete/changed marker; missing/corrupt attachment; FIFO/link/path escape; changed inventory;
oversized-last ordering; changed source during read; interrupted transfer before/after commit;
expired lease and bounded replacement; missing/conflicting receipt; corrupt published file;
partial corpus denied indexing; immutable index revision conflict; SQL/prompt injection retained
as untrusted data; no results distinguished from unindexed/failed retrieval; DB restore preserves
index revision/citations but does not claim to recreate external original files.
