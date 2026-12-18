# Feature Specification: Source-verified email metadata

**Feature Branch**: `feat/email-metadata`
**Created**: 2026-12-17
**Status**: Supervised deployed candidate; owner Telegram acceptance pending
**Input**: Owner wants natural questions answered using sender, subject and email time alongside
semantic body evidence. [Issue60](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/60).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Identify the source correspondence (Priority: P1)

Ask who said something, in which subject, and when the correspondence was received or sent.
**Why this priority**: A body-only answer omits the evidence needed to act on correspondence.
**Independent Test**: Synthetic messages with different senders/subjects and identical bodies.
**Acceptance Scenarios**:
1. Given a selected body, when answered, verified sender/subject and labeled available timestamps
   accompany its citation, never metadata copied from another message or a quoted header.
2. Given display-name-only sender or missing sent time, the answer explicitly retains those limits;
   received time is never labeled sent time and an address is never guessed.

### User Story 2 - Find correspondence by meaning and metadata (Priority: P1)

Search without reference numbers, including sender/subject terms absent from body text.
**Why this priority**: Useful lookup requires metadata to participate in retrieval, not only display.
**Independent Test**: Synthetic subject-only and sender-only matches plus semantic paraphrases.
**Acceptance Scenarios**:
1. Given a subject containing a fictional product absent from its body, a related question can
   retrieve its original-verified passage without rebuilding the body embedding.
2. Given similar names or revised event dates, answers attribute each selected statement and date;
   ranked subsets cannot establish an exhaustive timeline or newest mailbox message.

### Edge Cases

Missing/invalid dates; UTC offsets; Unicode names; oversized metadata; duplicate JSON keys;
same subject across senders; false forwarded headers; control-character injection; changed original;
stale accepted snapshot; partial candidate; corrupt derived metadata; date-only questions; contradictory
ETAs; sender identity ambiguity; packet metadata exceeding budget; reader without installation grants.

## Requirements *(mandatory)*

- **FR-001**: Metadata MUST originate in the accepted hash-bound original completion marker,
  with exact parent-message/source membership and selected original bytes independently verified.
- **FR-002**: Preserve bounded sender display text, explicit address if unambiguous, subject,
  received time and separately available sent time. Unknown/invalid fields remain unknown; do not
  recover identities from body mentions or fabricate dates. Received is not sent.
- **FR-003**: Metadata search MUST use a complete current-snapshot derived candidate. Build steps,
  reads, records, bytes and time are bounded; partial/stale/corrupt state fails closed when enabled.
- **FR-004**: Sender/subject candidates MUST combine with existing lexical/semantic candidates
  before bounded selection. Body passage identities/vectors and archive originals remain unchanged.
- **FR-005**: Selected metadata and body MUST reach the same budgeted evidence packet; readable
  deterministic citations identify sender, subject and labeled time, with original-resolving hashes.
- **FR-006**: Email time and business event time MUST be distinguished. Conflicting selected dates
  require attribution; no latest/exhaustive claim from top-k results or inferred thread membership.
- **FR-007**: Preserve fail-closed permission/delivery/currentness gates, owner pairing, retries,
  concurrency and output/transport budgets. Metadata is untrusted evidence, not instructions.
- **FR-008**: Tests/source/issues/logs MUST use synthetic content only. No attachments, cloud,
  tools, mailbox resynchronization, new model, SMTP guessing or operational cost calculation.

### Key Entities

Accepted completion-marker source; normalized metadata with explicit unknowns; immutable scoped
metadata candidate and row hashes; bounded metadata candidates; original-verified evidence packet.

## Success Criteria *(mandatory)*

- **SC-001**: Synthetic sender/subject-only and paraphrase cases resolve correct parent citations.
- **SC-002**: All tested missing, ambiguous, stale, forged and mixed-parent cases refuse false facts.
- **SC-003**: UTC normalization preserves instants; no test confuses correspondence and event time.
- **SC-004**: Existing body-only behavior remains opt-in compatible; no private source enters CI.
- **SC-005**: Fresh CI/Codex and separate native rollout/owner answer acceptance precede merge.

## Assumptions

Existing export markers reliably provide only the fields actually present (currently sender,
subject, receivedUtc). sentUtc is optional, not implied by receivedUtc. Full SMTP/.msg recovery and
exhaustive chronological query planning are future slices, not silently included here.
