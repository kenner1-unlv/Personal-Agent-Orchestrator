# Feature Specification: Canonical email evidence and attachment identity

**Feature Branch**: `feat/canonical-evidence-cleanup`

**Created**: 2026-12-15

**Status**: Implementation candidate; not a live backfill

**Input**: Owner requests cleanup before chunking/embedding and separate attachments tied to the
emails they came from, with tests proving that needed information is not removed. Tracks
[T029/#46](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/46).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Reduce repetition without losing evidence (Priority: P1)

The owner wants a useful derived email representation without repeated headers/signatures/quotes,
while prices, dates, quantities, identifiers, commitments and qualifications remain accessible.

**Why this priority**: Retrieval and later facts/calculations must not be built on incomplete evidence.

**Independent Test**: Synthetic golden messages contain independently specified required facts;
after cleanup those facts and their sources remain accessible and every original character is audited.

**Acceptance Scenarios**:

1. **Given** a recognized envelope, **When** headers move to structured metadata, **Then** sender,
   recipients, date, subject and identifiers remain searchable and linked to original offsets.
2. **Given** an exactly duplicated quote with one independent matching source, **When** it leaves
   the derived body, **Then** original text, evidence-source link and full supporting facts remain.
3. **Given** unknown/edited/ambiguous quotations or substantive footer text, **When** cleanup runs,
   **Then** it retains them rather than guessing they are expendable.

### User Story 2 - Treat attachments as separate linked evidence (Priority: P1)

The owner wants each unique attachment represented independently, without losing which email
delivered it, its original name/ordinal or its accepted original-file reference.

**Why this priority**: Repeated delivery must not create duplicate documents or business transactions.

**Independent Test**: Repeated synthetic bytes across names/messages produce one document identity
and every distinct parent delivery edge; changed bytes preserve prior identities and history.

**Acceptance Scenarios**:

1. **Given** identical bytes with different filenames/emails, **When** registered, **Then** one
   canonical document retains all distinct source/email relationships.
2. **Given** changed bytes in a new revision, **When** registered, **Then** the new document and old
   delivery references coexist; no original or previous immutable relationship is overwritten.
3. **Given** a repeated delivery, **When** counted, **Then** it is duplicate evidence—not proof of a
   new receipt, inventory movement, price confirmation or other business event.

### Edge Cases

- Critical information exists only in a quote, subject, folded header or apparent signature.
- Same text occurs in multiple sources or multiple contexts in one source; attribution is ambiguous.
- Quote edits change decimal placement, currency, quantities, units, dates, IDs, exclusions or negation.
- Inline reply after a quote reverses/conditions the old offer; removal must preserve that context.
- Common signature contains unique substantive terms or a different sender uses the same footer.
- Unicode/newlines, malformed/partial headers, nested quotes, HTML and instruction-like content.
- Same attachment repeats twice in one email, same name has different bytes, duplicate retry,
  conflicting immutable edge, invalid path/hash/size or a concurrent registration race.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Originals MUST remain immutable; cleanup MUST produce a separately versioned derived
  representation with original-content identity and complete offset/reason provenance.
- **FR-002**: Removed body material MUST remain in original evidence or structured searchable
  metadata, with source references for deduplicated quotations/signatures.
- **FR-003**: Only an independently provided unique exact match MAY authorize duplicate-quote
  removal. Unknown, edited, short or ambiguous material MUST remain visible in derived body text.
- **FR-004**: Header/signature handling MUST preserve source identity, contact details and substantive
  facts/qualifications. It MUST NOT treat free-form model assertions as verified extraction or permission.
- **FR-005**: Exact attachment content MUST define canonical identity independently of filename or
  delivery email; each inventory/message/ordinal relationship MUST remain immutable and source-linked.
- **FR-006**: Registration MUST independently verify content hash/size and reject conflicting retries
  atomically. It MUST NOT execute, rewrite, delete or parse original files as part of this slice.
- **FR-007**: Cleanup/registration MUST have validated input/resource limits and deterministic outcomes;
  repeating an identical operation MUST not change previous evidence or create duplicate relationships.
- **FR-008**: Tests MUST assert retention/attribution of independently specified needed information,
  not merely count removals. Untrusted instructions remain data and cannot expand authority.
- **FR-009**: Private input MUST remain outside public source/model/CI artifacts. This PR MUST NOT
  activate a live backfill, cloud/model call, extraction/OCR, embedding, classification, business
  transaction update, living-document write or external reporting permission.

### Key Entities

- **Canonical email**: Versioned derived body, searchable metadata, original identity and audit spans.
- **Evidence span**: Exact original range, retention/removal reason and independent source reference.
- **Supporting evidence**: Original source text/identity still available when duplicated body text is omitted.
- **Attachment document**: One immutable content identity and extraction status, separate from any email.
- **Attachment delivery**: Parent inventory/email/ordinal, original name and verified artifact pointer.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Every synthetic golden required fact survives with source context; zero original
  characters are unaccounted for by the reconstruction/audit coverage checks.
- **SC-002**: All ambiguous/edited/quoted-only critical-evidence cases retain the original material;
  every actual duplicate removal resolves to one exact independent source range.
- **SC-003**: Repeated attachment bytes produce one canonical document and all expected distinct
  delivery links; conflicting retries preserve previous records with zero partial writes.
- **SC-004**: Repeated runs are deterministic; invalid/overlarge/malicious cases fail explicitly
  without file/network/model execution or permission expansion.
- **SC-005**: All tests use synthetic examples; no real mail, private names or credentials are
  present in public deliverables, and no live data transformation is claimed by test success.

## Assumptions

- Known source references are supplied by the authorized application/catalog, not inferred from
  document instructions. This cleanup boundary does not itself grant access to those references.
- Supporting evidence and original ranges must remain available to fact extraction/escalation;
  cleaned body alone is intentionally not the complete evidence packet.
- Conservative retention is preferable when proof is insufficient. Common footer appearance or
  frequency is not by itself proof of a disposable signature.
- Attachments remain separate byte-preserved artifacts. Parsing/OCR, semantic passages/labels and
  verified living-document calculations are subsequent work with their own acceptance evidence.
