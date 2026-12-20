# Quickstart and gates

- Configure project Python, run Ruff/format and pytest. Use a genuinely disposable PG database for
  PAO_TEST_DATABASE_URL; use the pinned Dockerfile.pgvector image and PAO_TEST_VECTOR_DATABASE_URL
  to require vector integration tests. Never point these variables at production.
- Pure tests cover explicit cosine/RRF examples, source identity conflicts, ties, extreme/nonfinite
  vectors, digest changes, prefixes/deadlines/no truncation and fact-span evaluation math.
- Real vector tests cover operator migration/reapply/schema drift, read-only queries, complete scoped
  coverage before LIMIT, immutable reuse/conflicts, full mapping/vector corruption, blank eligibility,
  short source-lock CAS and backup/restore. Mocked embedding tests cannot establish semantic quality.
- Operator CLI uses private settings/DSN/candidate references outside source; initialize/start/step/
  finalize/status are explicit finite actions. New raw snapshot requires a new complete generation;
  no daemon or automatic ingestion-hook promotion is enabled by this task.
- Synthetic benchmark accepts only its dedicated disposable admin-name prefix and creates/drops
  its own childDB/role. Run real embeddings only where the pinned model is already installed;
  it never downloads weights. Freeze threshold/weights before held-out evaluation. Report actual
  versus simulated values and no measured real answer quality unless separately exercised.
- Keep bot lexical/default-off hybrid until reviewed CI/Codex, real Orin latency/memory/residency,
  real quality gates, reviewed database image/restore/backfill and owner receipt are satisfied.
  Current live configuration is not changed by PR59 source implementation.
