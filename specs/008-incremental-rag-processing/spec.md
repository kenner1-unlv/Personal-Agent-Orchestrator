# Feature Specification: Incremental accepted-data RAG processing

**Feature Branch**: `feat/incremental-rag-processing`

**Created**: 2026-12-16

**Status**: Implementation candidate; no bot connection

**Input**: Owner points out newly completed exports and requires canonical cleanup,
deduplication and RAG processing after intake. Tracks [issue52](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/52).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Process accepted changes without rebuilding old content (Priority: P1)

The owner adds completed exports to the enrolled folder. Accepted new/changed records undergo
the same conservative cleanup, content identity and provenance checks before RAG becomes current.
Unchanged evidence and prior processing results are reused without copying the entire text index.

**Why this priority**: Successful transfer alone does not make derived retrieval current.

**Independent Test**: A synthetic new/changed batch produces only delta canonical/passages,
preserves originals and all email/attachment relationships, and reuses unchanged existing data.

**Acceptance Scenarios**:

1. **Given** unchanged old messages and completed new input, **When** accepted and processed,
   **Then** only changed source content is processed and the new view covers the exact accepted set.
2. **Given** duplicate attachment bytes, **When** delivered in another email, **Then** content
   identity is reused while every distinct originating relationship remains.
3. **Given** changed attachment metadata but unchanged body/source, **When** processed, **Then**
   body passages are reused without losing new canonical metadata/attachment relationships.

### User Story 2 - Never label stale retrieval as current (Priority: P1)

The owner can distinguish completed raw intake from pending, failed or current RAG processing.
Older ready retrieval remains historical rather than silently answering as the current dataset.

**Why this priority**: Counts alone cannot detect same-count content revisions or failed processing.

**Independent Test**: Advance the authoritative accepted checkpoint during processing/query;
the previous view cannot be published or returned as current, even if its old count matches.

**Acceptance Scenarios**:

1. **Given** a new accepted snapshot but older ready RAG, **When** status or current search runs,
   **Then** it reports pending/stale or refuses, not an automatic old-ready fallback.
2. **Given** a crash/partial result, **When** a finite invocation resumes, **Then** immutable
   evidence/receipts are reconciled and exact readiness is required before current publication.
3. **Given** a modified old email with unchanged message count, **When** searched after processing,
   **Then** current membership excludes obsolete revisions before ranking/result limits.

### Edge Cases

- New parents, changed body, attachments-only changes, duplicate content and no-change calls.
- Unknown/edited/ambiguous quotes/signatures; no independent proof means conservative retention.
- Retained historical attachment files not declared by the current marker; no invented ordinal.
- Interrupted publication, conflicting retries, incomplete components, missing/corrupt cache/source.
- Source checkpoint/grant/policy changes during processing or query, expired/revoked scope.
- Item/time/byte/component/history limits and pending work larger than a single invocation.
- Mixed old/new worker/server versions and default-disabled processing settings.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Raw acceptance/receipt and derived RAG readiness MUST remain distinct. Raw accepted
  data MUST not be lost or falsely reported unaccepted because subsequent processing is pending.
- **FR-002**: Processing MUST select sources from the authoritative accepted scope/checkpoint,
  not document instructions or worker-chosen paths, and MUST verify identity/hash/provenance.
- **FR-003**: New/changed evidence MUST receive versioned conservative canonical cleanup and
  source-linked content identities. Ambiguous material and originals MUST remain intact.
- **FR-004**: Duplicate content MUST not erase originating relationships or imply new business
  events. Attachments stay separately linked, with extraction explicitly not attempted.
- **FR-005**: Unchanged canonical evidence and body/vector data MUST be reused by reference,
  not fully copied/recomputed each snapshot. Different logical emails MUST retain correct provenance.
- **FR-006**: Readiness MUST require exact expected membership/source versions and complete valid
  components. Current publication/query MUST compare the authoritative accepted checkpoint in
  the read/finalization transaction; no stale-as-current or old-ready fallback is allowed.
- **FR-007**: Work MUST be finite, bounded, idempotent and crash-resumable. Partial/error/quota
  states MUST remain visible, with no unbounded retries or automatic original deletion.
- **FR-008**: Processing MUST be disabled without trusted owner policy for the enrolled scope.
  Untrusted inputs cannot enable it. Existing worker identity/digests and raw protocol semantics
  MUST remain compatible; no broader Windows filesystem/shell authority is introduced.
- **FR-009**: Local/hosted tests and actual accepted-delta evidence MUST be distinguished. All
  public fixtures/evidence MUST remain synthetic; private content/names/config/counts stay private.
- **FR-010**: No inference, bot connection/answer promotion, attachment text extraction/OCR,
  cloud, living-document/site writes, scheduler or new always-on service is part of this slice.

### Key Entities

- **Accepted snapshot**: Authoritative verified catalog version, distinct from local observation.
- **Canonical record**: Immutable hash-bound cleanup/provenance evidence with retained source links.
- **Content identity/delivery**: One byte identity with every distinct email/ordinal relationship.
- **RAG view/member**: Exact snapshot membership referencing immutable existing/new passage components.
- **Processing state/policy**: Bounded trusted-scope work, pending/failure/readiness and publication gate.

## Success Criteria *(mandatory)*

- **SC-001**: Legitimate new/changed synthetic inputs become exactly covered current views only
  after processing; all original source bytes and attribution remain intact.
- **SC-002**: Adding a small delta writes no copies of unchanged body/vector rows or canonical
  files. Metadata membership reuse and delta work are independently counted/validated.
- **SC-003**: Missing/failed/expired/stale/concurrent paths cannot return old evidence as current;
  obsolete revisions cannot crowd current results out before the result limit.
- **SC-004**: Every invocation respects configured time/item/byte/component limits and supports
  safe explicit continuation from durable work/evidence without duplicating deliveries.
- **SC-005**: Actual supervised current-snapshot processing is evidenced separately from tests,
  with unchanged originals, no model/bot effects and no private public artifacts.

## Assumptions

The reviewed unpromoted passage candidate is an initial reusable component, not an always-current
database. Freshness means the last authoritative accepted completed-export catalog, not a claim
that the external mailbox/server is fully synchronized. Missing local files do not authorize
archive deletion. The known no-evidence model-output gap remains a separate consumer gate.
