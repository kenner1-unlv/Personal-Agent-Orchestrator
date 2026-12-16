# Supervised canonical evidence trial

Tracks [issue #48](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/48), after
merged [#47](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/pull/47). Owner authorized
separate cleanup generation and validation, not index build/promotion or model integration.

## Reviewed operator sequence

1. Require current-head CI, Gitleaks and completed Codex review of the finite runner before
   installation. Retain the current chat/intake environments, image and knowledge index.
2. Install public reviewed code separately, not over a running environment. Run synthetic
   tests on actual ARM hardware with a disposable database and no private runtime mounts.
3. Use the existing owner intake settings only through deterministic code. Pin the accepted
   checkpoint with a read-only repeatable-read transaction; require matching scope, inventory,
   exact source membership and exact ready knowledge message-ID set. Save a new mode600 manifest
   in an owner-only runtime directory. Never output settings, source paths or connection values.
4. Run the finite cleanup trial over that SHA-pinned manifest and explicit archive root. Use
   a new owner-only output directory; do not overwrite a previous run. Impose an OS process
   timeout in addition to application message/byte/time limits. Do not auto-retry a partial run.
5. Independently verify every archived artifact against its pinned hash/size, required message
   files and marker-declared attachment coverage. Persist private full-body canonical evidence,
   metadata and content-addressed attachment/email delivery records separately. No original is
   modified, split, deleted or made expendable.
6. Validate full-body reconstruction, original identity, critical lexical-evidence retention,
   source and attachment coverage. Explicitly report over-limit, invalid or missing evidence as
   partial/not-ready. Preserve private per-message failures without printing private content.
7. Recheck aggregate existing index readiness/checkpoint and archive integrity. Record only
   aggregate statuses/counts in operator/model/public output. Keep all private details on Orin.

The first pass deliberately supplies no inferred independent message/signature references.
Repeated quotations and ambiguous footers therefore remain, even when the cleanup library can
deduplicate proven exact independent sources. This trial must not claim whole-corpus quote
deduplication, semantic extraction accuracy or verified business facts based on lexical tests.

## Stop, recovery and scope

The runner has no model/cloud/network action, no source write, no intake/checkpoint update,
no database migration or runtime-role grants and no existing index mutation. Outputs are
candidate files, not a promoted retrieval source. Filesystem backup and original retention are
still required; a database-only restore does not recreate these artifacts.

On failure/timeout, retain the private incomplete run and inspect its fixed-schema aggregate
status. Correct any source/limit issue through review before a separately selected new run;
never mark partial evidence complete or delete originals to make a retry pass. Rollback is to
stop using the new operator command and retain the unchanged prior runtime/index. No running
service restart is needed for this one-shot operation.

Attachment extraction/OCR, source-ranked quote matching, chunking/embeddings/labels, a candidate
index and reviewed promotion, living documents, cloud delegation and reporting-site writes remain
separate work. No owner Telegram/business-content disclosure occurs in this trial.

## Evidence

Implementation, review and live acceptance are separate gates. Synthetic and actual hardware/
private-corpus results will be recorded here only when observed; no live completion is implied
by the operator sequence above.

Local combined Python3.11/PostgreSQL17 tools suite:474 passed/1 Windows-only skip, including
seven read-only checkpoint/pointer/readiness/bounds tests and23 finite-runner regressions.
Windows3.14 full suite:333 passed/142 dependency/platform skips; the source-link symlink
regression is exercised on Linux. Ruff/format and Gitleaks passed. Independent review caught
and corrected report quota accounting, attempted-file bounds and empty-reference view ordering;
historical extras are explicitly unsupported/partial, not ignored or given invented ordinals.

Hosted current-head CI/Codex and on-device synthetic/live acceptance remain pending at this
source preparation checkpoint. No new runtime or corpus result is claimed by these local tests.
