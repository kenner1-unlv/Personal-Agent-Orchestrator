# Existing-export corpus acceptance — 2026-12-14

## Reviewed application and deployment

[PR #38](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/pull/38) merged as
`1ec7dae7ebaae4fa10976e0cc1a98300fd71f511` after required CI and completed current-head Codex
review. Installed executable source is the reviewed `e744750f3eec14af09542a6f3bd32bca70f75806`.
Hash-locked dependencies and built wheel were installed into separate Windows and ARM64 Orin
environments; all25 installed application/module resources matched the reviewed source hashes.
The prior chat image, model service and live inference configuration were not replaced.

## Actual private-data application evidence

The owner-authorized completed export snapshot was inventoried read-only and pinned by SHA-256.
Private inventory, operational counts, keys, connection files, source names/content and validation
records remained outside source. Only deterministic application code consumed private data;
operator/model output contained aggregate statuses/counts, not mail contents or filenames.

- Every pinned file crossed the restricted authenticated outbound SSH worker and passed receiver
  size/hash/membership validation. Normal files preceded oversized singleton batches. All originals
  remained intact; no new download folder, Outlook launch or exporter invocation occurred.
- Every expected batch has exactly one claim and acceptance event. No failed/duplicate acceptance
  was observed. After transfer, authorization was disabled and remains disabled.
- The Orin independently checked complete receipt/manifest/provenance coverage and all archived
  hashes before indexing any message. The finished index matches the exact pinned message-ID set
  and reports `ready`, not a partial/no-result state. Body-read truncation and UTF-8 decode failures
  were zero; bounded body-index prefix truncation is separately reported in private statistics.
- Windows post-check found no size/timestamp changes across the pinned originals, with the same
  completed-export count. Original bytes had also been checked against the pinned SHA during read.
- Three bounded private lexical query/context checks returned citations whose original-message
  file hashes resolved correctly. Queries, snippets, subjects, bodies and original filenames were
  never printed into coding-agent/public output. Context framing remained explicitly untrusted.
- Operational receipt/index/citation evidence is stored only in the owner-only Orin runtime.
  No daemon, schedule, model tool permission, cloud fallback or Telegram document disclosure was
  enabled by this workflow.

## Verification and limits

Executable candidate local tools:230 passed, one Windows-only skip with Python3.11/disposable
PostgreSQL17. Hosted CI included Windows, ARM64, recovery and secrets checks; Codex findings were
fixed with regressions before deployment. This actual hardware/data acceptance is separate from
those synthetic test results. The benchmark context expansion merged separately as PR #39 but
has not been deployed; its tests/recommendation do not authorize a provider rollout here.

Retrieval is **lexical email text/metadata**, not semantic embeddings or generated RAG answers.
Body indexing has an explicitly flagged64,000-UTF8-byte prefix; originals are preserved. Attachment
text extraction/OCR, text passages/embedding models, generated-answer and Telegram integration
remain later reviewed work. No whole-host power-loss/reboot, live DB restart, archive filesystem
backup/restore or all-format extraction acceptance is claimed by this run. Retain both originals
and archive; database-only recovery tests do not recreate external files.

Use the [private owner commands and recovery boundaries](corpus-operations.md) to inspect counts
or search in your own SSH terminal. Full T026 automation and the broader roadmap remain open.
