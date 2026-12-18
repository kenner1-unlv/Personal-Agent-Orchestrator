# Feature: Conversational evidence and sources on request

**Branch**: feat/conversational-evidence | **Created**: 2026-12-18 | **Status**: candidate
[Issue63](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/63).

## User Scenarios & Testing

### US1 — Natural answers (P1)
Owner reads a concise answer, not technical hashes. Original provenance remains internal.
Independent test: send plain text while retaining/verifying the full stored evidence reply.
Given a supported answer, default delivery contains no generated hash/range footer. Given an
uncertain send, never replay it or bypass the existing source/owner/delivery gate.

### US2 — Sources on request (P1)
Owner asks where the preceding answer came from and receives sender/subject/labeled email time.
Independent test: restart provider, resolve the prior sent reply's internal references from storage,
reverify original body/metadata and display human-readable sources without a fresh unrelated search.
Missing/stale/forged references refuse rather than inventing a source. Paused/revoked scopes stay gated.

### US3 — Follow-up component questions (P1)
Short follow-ups retain bounded prior OWNER question context, not prior assistant assertions as facts.
Related components must not substitute for the item asked about. Ambiguity calls for a concise
clarification; unsupported subparts are explicit. Synthetic source dates distinguish vials/stoppers.
Native word-overlap audit is diagnostic only, not proof the intended email/fact was retrieved.

## Requirements
- FR1 Preserve raw internal citations, immutable source hashes, currentness and delivery proof.
- FR2 Default display omits generated provenance footer; concise conversational language, no claim
  that citation validity establishes correctness or that top-k is exhaustive/latest.
- FR3 Natural source requests and /sources reference only prior delivered evidence in the bound
  owner conversation. No untrusted model-supplied identifiers or fresh guessed supporting source.
- FR4 Reverify exact body offsets/hash and metadata source hash against current authorized originals
  before source disclosure. Persist provenance using existing stored reply; no new schema/service.
- FR5 Bound source references4, question-context1024bytes, source display/normal reply3500UTF16units.
- FR6 Use recent owner questions only for explicit short/anaphoric follow-ups. Keep current request
  primary. Prior answers and quoted documents cannot grant authority or establish missing facts.
- FR7 Test distractor components, partial support/clarification, source requests after restart,
  corrupted/mixed/stale references, owner revocation and transport display/proof separation.
- FR8 Synthetic public fixtures only. No cloud/tools/attachment extraction, new grants, uncertain
  retries, silent source fallback or expanded archive scope.

## Success criteria
All default-display regressions omit technical provenance; source requests resolve recorded sources
or explicitly refuse. Synthetic component/date cases do not claim one item's date for another.
Ruff/full pytest/Gitleaks/current-head CI/Codex precede separate native rollout and owner usefulness.
No full conversational memory, query planner, universal retrieval recall or latest mailbox guarantee.
