# Feature Specification: Versioned local hybrid retrieval

**Branch**: `docs/hybrid-retrieval-plan` (existing PR59)

**Created**: 2026-12-17

**Status**: Implementation in progress

**Input**: Owner authorized adding the issue58 hybrid retrieval code and explicit scoring/ranking
math to PR59. Improve natural document questions that do not supply identifiers or exact wording.

## User Scenarios & Testing

### US1 — Find meaning-related evidence (Priority: P1)

Owner asks a natural question such as why a fictional shipment is late; related wording about a
missed sailing can be found without a PO number or exact title. This is the main user value.

**Independent test**: A fixed synthetic corpus/held-out paraphrase set compares keyword-only and
hybrid retrieval using original fact-span coverage, not merely matching a parent email.

**Acceptance**:
1. Same-version semantic and keyword results combine deterministically and retain source identity.
2. Empty/rejected semantic matches do not invent evidence; no evidence causes zero Bolt generation calls.
3. An explicit calibrated relevance threshold excludes merely nearest unrelated passages.

### US2 — Incremental, intact evidence (Priority: P1)

Owner keeps existing original emails/passages. Derived vectors are resumable and reusable without
re-importing sources or duplicating original bodies per candidate generation.

**Independent test**: Interrupted synthetic backfill resumes, identical content reuses vectors,
changed sources/model versions invalidate admission, and partial coverage cannot become ready.

**Acceptance**:
1. Every admitted passage has bounded windows covering its exact original range, without silent truncation.
2. Only an exactly complete current-source generation can be searched.
3. Forged, nonfinite, wrong-dimensional, stale or cross-scope vector/mapping inputs fail closed.

### US3 — Preserve the running assistant (Priority: P1)

The owner can review code, math and honest validation evidence before any live promotion.

**Independent test**: Unconfigured chat remains lexical; explicitly enabled hybrid fails closed
on missing/unready generations rather than silently falling back. All existing delivery guards hold.

**Acceptance**:
1. Current bot/database/model configuration remains unchanged during this code-only task.
2. No new tools, cloud, permanent service or worker permission is granted.
3. Candidate tests, real embedding quality and actual hardware acceptance are reported separately.

### Edge cases

Duplicate hits/windows; identity conflicts; equal ranks; vector zero/nonfinite/overflow; Unicode
normalization expansion; input context overflow; digest changes; wrong task formatting; partial or
corrupt candidate; expired deadlines; unavailable local model; unrelated scope; missing evidence;
rate-limit/restart/revocation and queued delivery; sources with negative/corrected facts.

## Requirements

- **FR-001**: Use the same pinned embedding model/version and task formats for questions/documents.
- **FR-002**: Store versioned derived vectors/source-window mappings separately from immutable originals.
- **FR-003**: Bound input windows, batches, requests, total step time, concurrency, candidates and outputs.
- **FR-004**: Reject silent input truncation and preserve exact original offsets/coverage.
- **FR-005**: Scope and source/model version admission MUST precede nearest-neighbor top-k selection.
- **FR-006**: Define cosine distance, window aggregation, rank fusion, deterministic ties and evaluation math.
- **FR-007**: Ranking/relevance values MUST NOT be described as answer correctness probabilities.
- **FR-008**: Rehash original selected text/ranges before any Bolt evidence handoff.
- **FR-009**: Empty evidence MUST bypass Bolt generation; a bounded query embedding is still allowed.
- **FR-010**: Preserve default-off owner policy/currentness and persisted delivery authorization gates.
- **FR-011**: Use synthetic tests/reports only in public; no private text, queries, vectors or secrets in diagnostics.
- **FR-012**: Validate database extension/migration/restore on disposable instances before live changes.

### Key entities

Pinned embedding specification; semantic input/window identity; immutable vector cache; complete
source-snapshot generation; original passage-window link; scoped ranked hit; calibrated relevance
policy; synthetic required-fact anchor and evaluation split.

## Success Criteria

- **SC-001**: Math and tie/dedup behavior have explicit numerical tests and deterministic outputs.
- **SC-002**: Fixed36-answerable/6-absent synthetic cases include24 calibration and12 held-out
  answerable questions without PO numbers/exact titles. Record Recall@8, Hit@8 and MRR@8 separately.
- **SC-003**: Adoption target is at least90% held-out fact-anchor Recall@8 and improvement over the
  keyword baseline, with zero stale/cross-scope acceptance. This is a target, not a measured result.
- **SC-004**: Missing evidence produces zero Bolt calls; semantic failures do not become uncited answers.
- **SC-005**: Interrupted/repeated build operations preserve exact immutable results and source coverage.
- **SC-006**: Unit mocks, actual pgvector tests, real embeddings/Bolt and Orin service-impact evidence
  are labeled distinctly; no live semantic capability is claimed from simulated tests.

## Assumptions and boundaries

Initial candidate is local EmbeddingGemma300m/768 dimensions, subject to pinned digest, terms,
hardware and quality verification. Existing PostgreSQL17 gains an optional extension image; no
new permanent service or third-party model SDK. Exact cosine baseline first; no HNSW without need.
Sender SMTP recovery, chronology/latest proof, attachment extraction, query-planning loops,
rerankers, living documents and cloud remain separate. Actual Orin benchmarking/private backfill/
live promotion are follow-up gates, not performed by this code-only request.
