# Next retrieval slice: natural questions, not identifiers

**Implementation candidate in PR59; not deployed or promoted.** [Issue58 / T034](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/58)
follows the [current lexical Telegram connection](telegram-rag.md). The owner should describe a
problem without knowing a PO number, exact filename or the source's wording. Citation tests alone
do not demonstrate that the right evidence was found or the answer was useful.

The owner authorized code on the existing PR. [Feature011](../specs/011-hybrid-retrieval/tasks.md)
tracks implementation and separate adoption gates. [Scoring math](hybrid-scoring.md) defines cosine,
window-max aggregation, reciprocal rank fusion, deterministic ties and fact-span/packet recall.
The candidate has a fixed local digest-pinned embedder, versioned pgvector store, finite operator
backfill, thresholded hybrid reader and synthetic benchmark. Running bot/model/database settings
remain unchanged; no real semantic quality result or hardware calibration is claimed.

## Concrete components

| Component | Proposed use |
|---|---|
| Existing Ollama, candidate `embeddinggemma:300m` | Embed document passages and questions with the same pinned model and task-specific input format. Verify dimensions/context/terms and benchmark on Orin before adoption. |
| pgvector in existing PostgreSQL17 | Store separate versioned vectors and search by cosine distance. Requires a reviewed PG17-compatible ARM64 image/extension change, not another database/service. |
| Existing PostgreSQL full-text search | Retain exact names, codes, identifiers and amounts. |
| Deterministic Python reciprocal rank fusion | Initially merge20 keyword and20 semantic candidates; missing rank contributes0; score is the sum of `1/(60+rank)` from both lists. |
| Existing evidence packet and Bolt | Best8 fused candidates feed at most4 whole passages within existing context/output bounds; preserve original verification and citations. |

768 dimensions is an initial candidate to verify, not a hardcoded assumption. The embedding model
creates vectors; Bolt still reads original text and writes the answer. For example, a synthetic
question about an arrival delay should find a passage about a missed sailing without requiring
either the order identifier or those exact words in the question.

## Build sequence and gates

1. Create issue-linked Spec Kit artifacts and synthetic no-identifier/paraphrase acceptance cases.
2. Benchmark bounded batches/query latency, memory and Bolt residency/service impact. Pin model
   digest, dimension and input-format/normalization/window versions. Download size is not RAM use.
3. Test pgvector image/migration/backup/restore on disposable PostgreSQL before any live DB change.
   Start with scoped exact cosine search; add HNSW only for demonstrated latency need and measured recall.
4. Backfill a separate resumable candidate using existing passages/original source links. Reuse
   identical text/model/format hashes and update changed units only; no email re-download or source rewrite.
   Validate model input limits with truncation disabled; oversized passages need bounded embedding
   windows mapped to original offsets, not silently clipped evidence.
5. Require exact current membership and complete vector coverage before promotion. Apply authorized
   scope/source/model filters before top-k; never confuse a post-filtered global ANN shortlist with
   a complete scoped search. Wrong model/dimension/stale sources must fail closed.
6. Fuse, deduplicate and budget results through the current answer/delivery gates. Keep lexical-only
   rollback explicit; partial semantic coverage/failure must not silently imply successful hybrid search.
7. Compare lexical-only versus hybrid Recall@8 on a fixed set of at least30 answerable synthetic
   natural questions, with a held-out subset. Initial gate: at least90% correct-source Recall@8 and
   improvement over lexical baseline; zero cross-scope/stale acceptance. Separately measure real
   local-Bolt correctness/citations, no-evidence bypass, latency and memory. These are targets, not results.
8. Require full checks/current-head CI/Codex, separate reviewed installation, private coverage
   validation and owner Telegram usefulness/receipt acceptance. Keep the existing bot unchanged meanwhile.

## Explicitly separate work

Sender SMTP recovery/aliases and latest-message ordering still need verified metadata; similarity
does not establish identity or chronology. Attachments, query-planning/follow-up loops, rerankers,
living-document calculations and structured business memory are not silently added to this slice.
No new tools, cloud disclosure, permanent service or worker permission. All fixtures/public reports
are synthetic; private corpus content, questions, answers, credentials and derived vectors stay outside source.

## Primary references

- [Ollama EmbeddingGemma model](https://ollama.com/library/embeddinggemma)
- [Ollama embedding API](https://docs.ollama.com/capabilities/embeddings)
- [Google EmbeddingGemma documentation](https://gemma.ai/models/embeddinggemma/)
- [pgvector installation/search/indexing](https://github.com/pgvector/pgvector)
