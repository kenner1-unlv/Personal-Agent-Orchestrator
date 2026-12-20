# Implementation plan: standing-scope finite folder intake

Extends the merged observation producer without changing Outlook/exporter responsibilities.
Tracked by [issue #43](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/43),
under the existing [005 specification](spec.md). Runtime stays outside source; the Orin owns state.

## Architecture

- `intake_models`: immutable default-disabled owner grant, enrolled settings/identity and exact
  hash-pinned complete-inventory notice. Changes in grant scope invalidate pending authorization.
- `intake_worker`: one finite PC scan and authenticated notice; private pending/receipt evidence,
  assigned delta-only transfers and no source/acknowledgement changes without receiver evidence.
- `intake_wire`: bounded one-request SSH process, current settings loaded after stdin; wire actions
  cannot migrate/seed/cancel, select settings or grant broader authority.
- `intake_store`: optional PostgreSQL namespace for baseline catalog, historical snapshots, notices,
  immutable accepted-artifact pointers and batch receipts. Owner seed verifies existing originals
  and ready index first, avoiding another baseline copy.
- Existing corpus publication/hash/path guards preserve intact files and oversized-last ordering.
- Existing knowledge rows/vectors are reused for unchanged messages; changed messages are locally
  extracted/indexed. Exact-ID readiness and authoritative checkpoint commit share one transaction.
- Recovery recognizes the optional namespace and validates shape/constraints before fingerprinting.

## Boundaries and tradeoffs

No cloud/model, watcher, scheduler, Outlook invocation, extra queue/server, broad PC shell or
living-document/reporting permission. Observed removals retain accepted originals; accepted-catalog
coverage is explicit, not a server-mail freshness certificate. Attachments remain separate hash-
verified source pointers linked to their email, not automatically extracted/classified.

Copied lexical rows/vectors preserve immutable source revisions while avoiding re-extraction;
normalized cross-snapshot membership is a later metadata optimization if measured growth warrants.
Grant identity/source/config/limits remain owner-controlled. SSH identity is a transport boundary,
not authority conveyed by notice/document assertions. No schema takeover or runtime DDL.

## Delivery and verification

1. Synthetic contracts/scan/time/path/plan/authority tests.
2. Disposable PostgreSQL baseline seed, no-change reuse, new/changed deltas and immutable revisions.
3. Duplicate notices, lost acknowledgement at notice/batch/finalization, cancellation/expiry and
   pending evidence retention; no replay after receiver acceptance.
4. Scope revocation/budget mutation during publication/indexing; atomic rollback of readiness and
   checkpoint. Missing declared attachment and failed partial index remain explicit incomplete.
5. Oversized intact singleton last, source-preserving exact baseline restoration, catalogue reuse.
6. Real PostgreSQL backup/disposable restore of catalog, receipts and ready snapshot state.
7. Ruff/pytest/Gitleaks, hosted Windows/ARM/recovery CI, completed current-head Codex review.
8. Owner-controlled reviewed installation, restricted enrollment and zero-change real-baseline
   acceptance. Actual changed live intake waits for legitimate new/changed completed exports;
   never insert synthetic records into a private business dump to manufacture a live test.

See [operator setup/rollback](../../docs/incremental-folder-intake.md). Live validation/deployment
must be recorded independently of synthetic tests before checking the rollout task complete.
