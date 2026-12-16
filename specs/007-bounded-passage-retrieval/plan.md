# Bounded retrieval candidate plan

1. Isolated `pao_passages` PostgreSQL namespace; versioned overlapping full-body passages carry
   exact Unicode offsets, body SHA and original body Source. No attachment parsing/new services.
2. Immutable candidate expected-parent set and atomic per-parent passage insertion; explicit
   schema initialization, shape/checksum checks and exact readiness gates. Integrate optional
   namespace in existing backup/disposable recovery, no pools or active-index migration.
3. Ranked bounded lexical retrieval with deterministic question-word handling, not embedding
   models. Preserve all source text in passages; no body-prefix truncation. Measure limitations.
4. Root packet builder serializes complete framed question/citation/evidence, budgets with existing
   ContextProfile conservative UTF8/NFKC estimator, reserves output/safety, and verifies existing
   provider prepare_context does not trim it. Structured answer validation limits cited IDs.
5. Finite synthetic evaluation uses existing BoltProvider and no secrets/chat-token config. Keep
   one resident model context, one sequential call per question, no retries. Exact oracles score
   source relevance/inclusion, facts/negation, citations, unknowns/conflicts separately.
6. Owner-only deterministic candidate builder verifies pinned trial/source bodies then populates
   only the new candidate namespace. Full private sources never enter coding-agent/model tests.
7. Required lint/pytest/Gitleaks/CI/current-head Codex before separate installation. On-device
   synthetic PostgreSQL tests precede actual synthetic Bolt evaluation and private candidate build.
   Retain measured failures, old index, sources and rollback; no promotion or bot integration.

Independent ownership: passage store/splitter; packet/builder/recovery integration; synthetic
evaluation; adversarial review. Concurrent writers use isolated worktrees and never revert peers.
