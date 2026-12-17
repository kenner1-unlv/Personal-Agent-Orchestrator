# Feature Specification: Single owner-bot latest-sender email extract

**Feature Branch**: `feat/one-shot-cited-email`

**Created**: 2026-12-16

**Status**: Candidate, no continuing bot retrieval

**Input**: Owner authorizes one source-cited latest accepted email from a privately specified
sender, delivered through the existing paired bot. [Issue54](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/54).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Get the latest email from the intended sender (Priority: P1)

The owner receives a bounded original-text excerpt with sender/date/subject and an original-
resolving citation. Sender metadata, not body mentions, determines whose email is selected.

**Why this priority**: An extract from the wrong person or an older message is not success.

**Independent Test**: Synthetic senders, chronology/timezone cases and hash-bound originals
prove exact sender selection, latest ordering and source integrity; ambiguity never guesses.

**Acceptance Scenarios**:

1. **Given** a unique sender identity and dated messages, **When** extracted, **Then** the
   newest provable received timestamp wins, with exact original identity and labeled excerpt limits.
2. **Given** multiple matching identities, tied latest messages or unprovable dates, **When**
   requested, **Then** it asks for disambiguation or fails rather than choosing a hash order.
3. **Given** stale/incomplete/corrupt source state, **When** selected/delivered, **Then** it
   refuses and does not substitute older-ready data or silently skip a potentially latest record.

### User Story 2 - Deliver once to the paired owner only (Priority: P1)

The owner permits one controlled read-only trial, not ongoing access or repeated messages.

**Why this priority**: A duplicate or uncertain delivery must not be blindly replayed.

**Independent Test**: Durable grant claims, binding swaps, failure/crash and uncertain network
outcomes prove one send attempt, fixed destination and no private diagnostics.

**Acceptance Scenarios**:

1. **Given** an enabled unexpired bound grant, **When** used, **Then** it is exclusively consumed
   before private querying/send and a pre-network send-started record survives a crash.
2. **Given** any existing claim, changed settings/owner or unknown delivery outcome, **When**
   invoked again, **Then** it cannot send again automatically.
3. **Given** a valid result, **When** sent, **Then** only deterministic application code consumes
   the token and only the already paired owner receives the single source-cited extract.

### Edge Cases

- Name collisions, body-only mentions, recipient-only matches, missing/malformed received dates.
- Equal timestamps, timezone offsets and display-name/address formatting changes.
- Corrupt/missing cache, original hash mismatch, raw checkpoint advances during selection/send.
- Expired/disabled grant, settings/owner-file substitution, duplicate grant file paths/UUIDs.
- Failed or uncertain send, valid rate-limit rejection, interrupted claim/audit publication.

## Requirements *(mandatory)*

- **FR-001**: Selection MUST use a SELECT-only consistent current accepted/RAG snapshot and
  independently verify exact source membership/fingerprints, cache hashes and selected originals.
- **FR-002**: Sender matching MUST use origin metadata and explicit identity/chronology rules;
  unknown/ambiguous cases MUST not guess or silently omit possible latest matches.
- **FR-003**: The extract MUST be bounded, explicitly labeled original-text excerpt/truncation,
  and carry verified sender/date/subject/original identity, not a model-invented summary.
- **FR-004**: Trusted default-off short-lived policy MUST bind scope/query/reader/cache/archive
  and paired owner/settings. Exclusive durable claim keyed by stable grant identity MUST prevent
  reuse across restarts or copied grant-file paths; send-started MUST persist before network I/O.
- **FR-005**: Only the paired owner destination is permitted. Token/private mail/IDs/credentials
  MUST not enter coding-agent context, public fixtures, diagnostics or source. No extra poller.
- **FR-006**: No automatic resend after any attempted/uncertain/rejected delivery; no model,
  cloud, tool execution, original/index/checkpoint changes or continuing ordinary-message access.
- **FR-007**: Resource/deadline limits and synthetic tests/current-head review MUST precede the
  single supervised actual delivery. Report source validation, API acknowledgement and owner
  physical receipt separately; an API receipt alone does not prove the owner read the message.

### Key Entities

Private expiring grant; consistent current source snapshot; unique sender/latest selection;
verified bounded extract/citation; stable one-use claim; fixed owner delivery receipt/audit.

## Success Criteria *(mandatory)*

- **SC-001**: Synthetic selection tests preserve exact intended sender/date/source; every
  ambiguous/stale/corrupt path refuses rather than producing a false latest email.
- **SC-002**: Every claimed grant permits at most one send attempt, including crashes/rejections/
  uncertainty; copied paths cannot reset identity. Zero private payload/token diagnostics.
- **SC-003**: Actual source validation and one owner API acknowledgement are recorded privately
  and distinctly from synthetic/mock/hosted evidence and later owner confirmation.
- **SC-004**: Existing bot polling/history, data/permissions outside the read-only reader scope,
  originals and indexes remain unchanged. No permanent connection or attachment parsing is implied.

## Assumptions

This first trial is a deterministic operator relay through the existing bot transport. It does
not add general chat retrieval, attachment extraction or model reasoning over private data.
Latest means the accepted export's received time, not proof of latest external mailbox state.
