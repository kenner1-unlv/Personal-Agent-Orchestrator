# Contracts

OllamaEmbeddingProvider(spec).embed_documents(texts)->normalized768D tuples; embed_query(question)
->same model/format space;close(). Fixed loopback, pin/embed/pin, no model pull/retry/fallback.

RagReader.candidate_search(query,limit20)->snapshot,provisional indexed hits (no original reads).
verify_hits(hits,snapshot,max_hits16)->exact current indexed core hits after original hash/range proof.
HybridStore: explicit initialize;all_passages;start_candidate;put/get_embedding;link_passage;
pending_passages(limit16);candidate_info/stats;complete_candidate;exact scoped search(limit20).

HybridBuilder(store,original_reader,embedder,spec).start(snapshot)->candidate_id;
step(candidate_id,max_passages16,max_requests8,deadline_seconds90)->aggregate progress;
finalize(candidate_id,deadline_seconds300)->aggregate readiness. Operator private config only.

HybridRagReader.search(question,limit8)->snapshot,verified fused hits;assert_current/close;
extra_shutdown_seconds. No incomplete-cache or local-model failure silently changes to lexical mode.
Existing lexical reader is used only when operator hybrid config is absent/disabled intentionally.

Synthetic benchmark requires explicitly disposable admin DSN prefix; unique synthetic childDB/role,
finite steps and cleanup. Reports only aggregate metrics/call bounds, never corpus text/vectors.
Real answer correctness is not inferred from retrieval metrics; simulated flags must stay visible.
