# Feature Specification: Bounded evidence retrieval candidate

**Feature Branch**: `feat/bounded-passage-retrieval`

**Created**: 2026-12-16

**Status**: Candidate implementation; no promotion

**Input**: Owner requests a candidate proving the assistant can find and use needed information
within retrieval and inference limits. Tracks [T030/#50](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/50).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Find facts anywhere in an email (Priority: P1)

The owner asks a question whose answer may occur deep inside a long original email. Retrieval
returns relevant original-resolving passages rather than only the beginning of the email.

**Why this priority**: Preservation is insufficient if the answer cannot be found.

**Independent Test**: Known synthetic facts beyond the previous indexed prefix and near passage
boundaries are retrieved with exact parent identity, original ranges and intact qualifications.

**Acceptance Scenarios**:

1. **Given** a long source with a late fact, **When** searched, **Then** the fact and provenance
   are returned without clipping the original or changing the active index.
2. **Given** distractors and different purchase-order identifiers, **When** searched, **Then**
   source relevance and inclusion are measured against independently known expected evidence.
3. **Given** an incomplete candidate, **When** queried, **Then** it refuses readiness or answers
   rather than treating missing ingestion as absent business evidence.

### User Story 2 - Answer within finite working context (Priority: P1)

The owner wants concise source-cited answers without overflowing the assistant's working context
or confusing omissions, conflicting evidence and missing facts with confirmed answers.

**Why this priority**: Retrieval success is different from evidence inclusion and answer accuracy.

**Independent Test**: Synthetic known-answer, missing-answer and conflicting-evidence cases measure
retrieval, packet inclusion, answer content and citation validity separately on the actual local model.

**Acceptance Scenarios**:

1. **Given** more evidence than fits, **When** a packet is selected, **Then** the question and
   instructions remain intact, output/safety capacity remains reserved, and omissions are explicit.
2. **Given** included verified source passages, **When** an answer is generated, **Then** its
   content and cited sources are checked against the independent oracle, not the model's claims.
3. **Given** missing, conflicting or instruction-like document content, **When** evaluated,
   **Then** failures are visible; document content cannot authorize actions or cloud fallback.

### Edge Cases

- Source facts beyond a legacy prefix, at passage boundaries, and in Unicode/currency text.
- Near-identical identifiers, distractors, negated/corrected quantities, dates and conflicting terms.
- Oversized questions, serialized citation/framing overhead, omitted relevant hits and empty results.
- Duplicate/conflicting ingestion, source hash/range changes, partial builds and schema drift.
- Invalid model JSON, unknown citations, output/context/time limits, unavailable local provider.
- Malicious document instructions and private inputs accidentally routed into synthetic evaluation.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Originals and current production index/bot behavior MUST remain unchanged. Candidate
  artifacts MUST be isolated, finite and explicitly identified as unpromoted.
- **FR-002**: Passages MUST cover each complete accepted email body, preserve original source
  identity/hash and exact character ranges, and make long-tail evidence searchable.
- **FR-003**: Candidate admission and retries MUST be immutable/idempotent; readiness MUST require
  exact expected parent membership and consistent passage coverage, not merely row counts.
- **FR-004**: Retrieval and packet selection MUST have bounded query/hit/evidence sizes. Complete
  serialized instructions/question/evidence/citations MUST fit the configured input allowance
  while reserving output and safety capacity; silent prompt truncation is forbidden.
- **FR-005**: Answer and citation validation MUST reject malformed output, unsupported citations
  and claims of confirmed evidence without supplied sources. Omitted/unknown/conflicting evidence
  MUST be distinguishable; model assertions are not acceptance evidence.
- **FR-006**: Evaluation MUST use synthetic known-answer sources only, separate retrieval recall,
  included-evidence coverage, answer accuracy, citations, abstention and conflict outcomes, and
  report actual local-device measurements and failures honestly.
- **FR-007**: Inference MUST remain local with bounded cases, one call per case, no automatic
  retries or fallback/delegation. Existing inference service configuration MUST remain unchanged.
- **FR-008**: Approved private canonical records MAY populate the candidate only through
  deterministic authorized code. No private content, filenames, configuration values or business
  questions may enter source, coding-agent context, evaluation fixtures or public artifacts.
- **FR-009**: Attachment extraction/OCR, embeddings, living documents/business calculations, bot
  integration, permission expansion, extra services and index promotion are outside this slice.

### Key Entities

- **Candidate**: Versioned isolated readiness-gated collection with expected parent membership.
- **Passage**: Bounded text range of a complete accepted body, linked to original and parent email.
- **Evidence packet**: Question, source-framed selected evidence, budget usage and omission signals.
- **Evaluation case/result**: Synthetic source oracle, observed retrieval/inclusion/answer/citations
  and finite runtime measurements; not a private business answer or semantic correctness guarantee.

## Success Criteria *(mandatory)*

- **SC-001**: Every accepted synthetic source character is covered by valid original-resolving
  passages, including facts beyond the previous prefix; altered/missing evidence fails closed.
- **SC-002**: Every supplied packet fits its configured context/output/safety bounds, with no
  implicit trimming of the question or selected sources in the inference boundary.
- **SC-003**: At least eight adversarial synthetic cases report independently scored retrieval,
  inclusion, answer and citation outcomes; failures remain failures rather than being retried away.
- **SC-004**: Actual local-device synthetic results and candidate readiness are recorded separately
  from mocks/hosted tests. Promotion is not implied even if all cases pass.
- **SC-005**: No originals, active index, authorization gates or model service settings change;
  no private content appears in public deliverables or model benchmarks.

## Assumptions

The already validated private canonical trial is the approved source, not the shortened legacy
index text. Attachments remain separately identified originals linked through their parent email.
The first candidate uses deterministic lexical retrieval; semantic generalization is measured as
a limitation, not assumed. No new recurring task or interactive application integration is needed.
