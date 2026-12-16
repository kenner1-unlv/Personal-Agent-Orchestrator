# Canonical evidence candidate

Tracks [T029 / issue #46](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/46)
and [feature 006](../specs/006-canonical-evidence/spec.md). This is library implementation,
not a deployed backfill or a change to the existing ready lexical index.

## Email representation

`pao.evidence_cleanup.derive_email(source_id, text, sender=..., known_sources=...)` creates
a versioned `CanonicalEmail`. The caller must supply already authorized original text and
independent `KnownEvidence` references. Text inside an email cannot authorize access to another
source. This module performs no file, database, model or network operation.

- `original_text` and `original_sha256` preserve the exact input. Unicode character offsets
  partition every original character into auditable spans; these are not byte offsets.
- `cleaned_text` is only the derived body. Complete top envelopes move to structured metadata.
  Only exact, uniquely attributed multi-line quotes and narrowly recognized, independently
  known same-sender contact signatures can leave the body. Unknown, edited, repeated-source,
  short and otherwise ambiguous content stays. Names, organizations and free-form clauses
  remain ambiguous regardless of capitalization; only contact-format lines can move. HTML
  is retained, not interpreted.
- `search_text` includes original header/contact-signature metadata and the derived body.
- `fact_text` additionally contains source-framed supporting message evidence. It is a bounded
  evidence union, **not verified facts**. Consumers must preserve source roles, dates, negations
  and current reply context. Never use the derived body alone as a complete factual packet.

Original input is limited to 4 MiB / 20,000 lines. At most 64 independent references with 8 MiB
combined text are accepted. Distinct quote scans have a 32 MiB aggregate budget, repeated
blocks reuse cached lookups, and two source occurrences immediately establish ambiguity.
Limits reject explicitly; no truncation or guessed removal occurs.
Caller-owned original archive and persisted messages remain unchanged. Serializing the result
is optional caller work; this slice adds no email database schema or live pipeline hook.

## Attachments

`pao.attachment_evidence.AttachmentCatalog` is an opt-in PostgreSQL catalog. Only an explicitly
authorized schema owner calls `initialize()`; ordinary operations never migrate. No current
worker, grant or service automatically invokes this new catalog.

`register(content, SourceLink)` independently checks byte size and SHA256 against the accepted
`knowledge.Source` reference. It stores identity and provenance, **not content bytes**. The
caller remains responsible for authorization and verifying the original archived artifact.

- Document identity is SHA256 of bytes, independent of filename.
- Immutable delivery identity is inventory SHA256 + email ID + attachment ordinal.
- Identical bytes in several emails retain every delivery edge and original name.
- A changed immutable slot fails atomically; new inventory revisions preserve prior links.
- Extraction status remains `not_attempted`. No file parsing, OCR or executable opening occurs.
- Duplicate evidence never implies duplicate receipts, payments or inventory movements.
- Reads are bounded and reject excess results instead of silently omitting evidence.

The optional schema participates in existing database recovery fingerprints. A partial or
drifted schema fails closed. Database restore does not recreate original archived files;
original-file backup/retention remains a separate obligation. Runtime roles need only schema
USAGE, SELECT on the ledger, and SELECT/INSERT on document/link tables; no role or permission
is provisioned by this delivery.

## Validation and remaining gates

Synthetic local Python 3.11/PostgreSQL 17 tools suite: **444 passed, 1 Windows-only skip**,
including actual pg_dump/pg_restore of attachment identity, all delivery links and retry state.
Local Windows Python 3.14 suite: **311 passed, 134 dependency/platform skips**; PostgreSQL and
recovery coverage comes from the disposable container, not those skips. Ruff and format pass.

The 67 cleanup/independent retention cases assert prices/currencies, units, dates, identifiers,
conditions, corrections, negations, quoted-only facts, attribution and lossless reconstruction.
Independent adversarial cases exposed four substantive footers initially treated as signatures;
the positive contact-only rule fixes them and keeps those statements in the body. Codex then
found title-case ambiguity and quadratic quote matching; six more regressions cover title-case
retention, 8,000 repeated source occurrences against 4,000 current blocks (one cached lookup,
two matches maximum), and aggregate scan-budget rejection. The 52
attachment cases include concurrency, exact retry, conflicting edges, name preservation,
source validation, bounds, corruption and schema drift.

Current-head hosted CI, Gitleaks and completed Codex review are required PR gates. Any later
backfill requires a separately authorized bounded operator plan, original-resolving citations,
before/after evidence retention checks, a candidate index and reviewed promotion/rollback.
No live corpus acceptance is implied by synthetic tests.

Next work remains attachment text extraction/OCR with parent provenance, semantic chunks and
labels, source-ranked retrieval, and verified business facts/living-document proposals. None
of those, or cloud delegation/reporting-site writes, are enabled here.
