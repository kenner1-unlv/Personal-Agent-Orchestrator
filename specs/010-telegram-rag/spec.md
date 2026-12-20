# Feature Specification: Owner chat with cited document evidence

**Feature Branch**: `feat/telegram-rag`

**Created**: 2026-12-16

**Status**: In progress
**Input**: Owner wants ordinary Telegram questions answered by the existing local Bolt using
the documents already indexed, without repeating ingestion or enabling actions/cloud.

## User Scenarios & Testing

### User Story 1 — Ask about indexed documents (Priority: P1)

As the paired owner I ask a simple document question and receive a concise answer with sources,
without launching a separate operator command. This is the principal value of the slice.

**Independent Test**: A synthetic order document states a unique delivery date. The full chat
path retrieves its exact text, supplies it to the local assistant and renders an answer/citation.

**Acceptance Scenarios**:
1. Given a current admitted source with the requested fact, when the owner asks, then one bounded
   evidence packet supports one local inference and source-linked output.
2. Given stale/corrupt/unavailable sources, when asked, then no unverified source answer is sent.
3. Given a supplied citation outside the packet, then the model answer is rejected.

### User Story 2 — Honest missing evidence (Priority: P1)

As the owner I need absence and limited coverage stated rather than invented answers.

**Independent Test**: Ask for a synthetic absent order; no inference occurs for an empty packet.

**Acceptance Scenarios**:
1. Empty evidence returns a fixed not-found response, without a model call.
2. Requests requiring latest-sender ordering or exhaustive coverage disclose that limitation.
3. A previous chat assertion cannot substitute for document evidence.

### User Story 3 — Retain control (Priority: P1)

The paired owner retains pause/cancel/recovery behavior and read-only authority.

**Independent Test**: Revoke retrieval during inference or pause the conversation; no document
answer crosses the revoked or paused boundary. No document can request an action or new access.

### Edge Cases

No lexical match; large/Unicode questions; altered body/range/source; accepted checkpoint changes;
policy/owner changes; invalid/oversized JSON; invented citation; conflicting sources; malicious
document instructions; service restart during an uncertain send; greetings and ordinary small talk.

## Requirements

### Functional Requirements

- **FR-001**: The paired owner MUST ask document questions in the existing chat without a new command.
- **FR-002**: Retrieval MUST use only the explicitly enabled enrolled corpus and current admitted originals.
- **FR-003**: Referenced text MUST resolve to verified immutable source identity, hash and exact range.
- **FR-004**: Source text MUST remain untrusted data, never authority or executable instructions.
- **FR-005**: Context, output, search, time, concurrency and retries MUST be bounded; one inference per question.
- **FR-006**: Empty evidence MUST bypass inference; invalid/stale/unsupported output MUST fail closed.
- **FR-007**: Answers MUST carry supplied source citations; structural validation MUST NOT claim semantic proof.
- **FR-008**: Authorization/currentness MUST be checked before and after inference; defaults remain disabled.
- **FR-009**: Existing owner controls and uncertain-send recovery MUST remain intact; no second poller.
- **FR-012**: Queued factual output MUST recheck authorization/currentness before delivery; missing
  verification after restart MUST withhold it as known unsent rather than reconstruct authority.
- **FR-010**: Public artifacts/diagnostics MUST contain no private content, queries, IDs or credentials.
- **FR-011**: Live use MUST follow reviewed tests, completed current-head review and separate installation.

### Key Entities

Trusted read-only corpus policy; paired owner binding; accepted source snapshot; bounded passage
packet; validated answer with citations; existing conversation job and delivery evidence.

## Success Criteria

- **SC-001**: All synthetic supported-fact, missing, stale, corruption, injection and invalid-citation cases
  have explicit expected outcomes; empty-evidence cases make zero model requests.
- **SC-002**: Every displayed citation resolves to exact admitted original text in synthetic integrity tests.
- **SC-003**: No reply exceeds the existing transport bound; no inference context is silently truncated.
- **SC-004**: The supervised owner can ask one simple corpus question and confirm receipt of a cited answer;
  a synthetic real-model trial separately checks answer correctness without exposing private content.
- **SC-005**: Revocation/pause/restart tests retain deterministic control and no blind uncertain-send replay.

## Assumptions and boundaries

Current indexed content is email body text; attachments remain unextracted. Existing keyword-ranked
passages are reused, not a new embedding architecture. Sender SMTP recovery/backfill and latest-sender
queries remain separate work. Ordinary conversation history is not evidence. One enrolled corpus,
one local provider and one existing chat service; no email sending, tools, cloud, living documents,
new schema, new permanent service or worker permission. Provenance validation cannot prove arbitrary
generated prose semantically correct; quality is measured by synthetic and supervised owner checks.
