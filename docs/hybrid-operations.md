# Hybrid candidate operator workflow

[Issue58 / PR59](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/58) /
[tasks](../specs/011-hybrid-retrieval/tasks.md) / [math](hybrid-scoring.md).
This is code for a default-off candidate, not a live rollout instruction or measured quality claim.

## Components and private configuration

Existing keyword retrieval stays active unless the operator explicitly enables a `hybrid` block
in the existing private RetrievalPolicy. The block contains enabled=false by default, EmbeddingSpec,
an explicit calibrated minimum cosine and bounded RRF weights/k/query deadline. Enabled hybrid
requires a threshold; there is deliberately no universal hardcoded relevance default. Missing model,
wrong digest/dimension, absent/incomplete generation, source change or deadline fails closed. It
does not silently return to keyword-only answers. Deliberately disabling hybrid retains lexical mode.

EmbeddingSpec uses model `embeddinggemma:300m`, actual SHA256 manifest digest, dimensions768,
retrieval prompt/normalization/window versions, and bounded batch/request/keepalive limits. Fingerprint
includes semantic fields, not scheduling knobs. Query prefix is `task: search result | query: `;
document prefix is `title: none | text: `. Model availability/digest is verified before and after
each embedding batch. No weights are downloaded, no redirects/retries/cloud fallback occur, and
`truncate:false` is mandatory. Model weights have Gemma terms; license/hardware acceptance remains
an operator adoption gate, not implied by mocked tests.

Private BuildSettings JSON lives outside source with enabled=false by default. Fields:
database_url_file (operator-owned credential file), archive_root (originals), enrolled scope_id,
embedding (EmbeddingSpec), candidate_file (separate private output, never inside original archive),
max_passages<=16, max_requests<=8, deadline_seconds<=300 and finalize_deadline_seconds<=3600.
Settings, credentials and candidate references must be owner-only; no secrets in CLI arguments.

## Explicit finite commands

Use the reviewed package/interpreter, substituting a private operator settings path:

```sh
python -m pao.hybrid_cli initialize --settings /private/operator/hybrid.json
python -m pao.hybrid_cli start --settings /private/operator/hybrid.json
python -m pao.hybrid_cli step --settings /private/operator/hybrid.json
python -m pao.hybrid_cli status --settings /private/operator/hybrid.json
python -m pao.hybrid_cli finalize --settings /private/operator/hybrid.json
```

Initialize is operator-only DDL/extension verification, never automatic chat startup. Start pins
exact current passage coverage and writes its opaque reference privately. Each step independently
rehashes selected originals BEFORE embedding, derives exact contiguous windows, shares unchanged
text/spec vectors, batches across passages and links only complete mappings. Defaults are16
passages,8 embedding POST batches and90 seconds. The source batch shrinks when distinct original
bodies would exceed32MiB, so valid large bodies still make progress. One source-scope build lock
prevents concurrent operator builds without blocking intake rows. Parent step deadlines cap
embedding HTTP timeouts, rather than starting a fresh60-second budget at the last moment.
Embedding I/O uses cancellable asynchronous deadlines even for slowly trickled headers/bodies;
the synchronous caller's single-flight slot is held until response/client cleanup completes.
Substantive metadata/cache/window/finalization SQL shares its parent deadline and remaining
statement timeout. These are not hard real-time wall-clock guarantees: connection/bootstrap
precedes wrapping and retains the database layer's fixed5s connection/initial60s statement
allowance. Expired work is rejected rather than reported as a successful result/publication.

Original text is never silently truncated or rewritten. Fixed window version fits at most1024
conservative original/NFKC UTF8 bytes including prefix, with at most32 windows per passage. Server
context overflow fails. Blank document units preserve exact coverage/cache identity but their
certified eligibility excludes them BEFORE semantic max/ranking; they cannot masquerade as evidence.

Finalize checks every original reference/vector/window certificate, exact full coverage and a short
final source freshness CAS. Partial/error/stale generations never become searchable. Repeating
finite steps safely reuses cached work; there is no infinite loop/daemon. A new accepted snapshot
requires a new complete generation; identical model/input vectors are reused, not recomputed.
Pair bounded generation processing with intake updates before any unattended semantic promotion.

## Disposable tests and synthetic benchmark

Build `Dockerfile.pgvector` for a separate DISPOSABLE test instance. Its PG17 base, official
pgvector commit/tar checksum and license are pinned; current production compose/database is not
changed. Set PAO_TEST_DATABASE_URL and PAO_TEST_VECTOR_DATABASE_URL only to explicitly disposable
databases. Required recovery CI runs actual vector tests; ARM CI compiles/tests the same image.
No real embedding weights or private corpus are used in CI.

```sh
python -m pao.hybrid_benchmark --settings /private/operator/synthetic-benchmark.json
```

Benchmark settings contain database_url_file, pinned embedding, explicit min_semantic_similarity,
max_steps<=100 and deadline_seconds<=1800. The admin database must match the dedicated
`pao_hybrid_eval_admin_...` prefix; the helper creates/drops only its own unique child database and
reader role and uses36 fictional documents/42 questions. It never reads a business corpus. A custom
test embedder requires `simulated_embeddings:true` in reports. No Bolt answer-quality claim is
made: output explicitly says `actual_model_quality:not_measured`.

Report lexical/hybrid Recall@8, Hit@8, MRR@8 and absent false positives separately for calibration
and held-out splits. Also report fact-anchor recall AFTER the real four-passage whole-packet budget;
finding a fact at rank5 is not success if Bolt never receives it. Freeze threshold/weights on
calibration before held-out evaluation. Mock embeddings prove mechanics, never real semantic recall.

## Promotion remains separate

### Authorized supervised trial (2026-12-17)

The owner subsequently authorized pre-merge staging. Actual Orin synthetic measurements and
the in-progress private backfill are recorded in [status](STATUS.md). Bot activation and owner
acceptance remain pending; the following code-only statements describe the earlier delivery.

Measured metadata and per-window connection overhead justified bounded bulk cache reads
(maximum512 keys), vector writes (maximum128 items), and parent links (maximum16) in one
transaction per operation. No connection pool or permission expansion is introduced. Bulk
validation/conflict checks and final source CAS remain atomic, including rollback on a later
invalid parent. Existing scalar APIs remain compatible.

Finite operator drivers may reuse one `RagReader(cache_snapshot=True)` across bounded steps.
This opt-in retains only immutable accepted metadata: currentness, exact membership/source and
ready-view identity are checked on reuse, and selected originals are independently hashed and
range-verified every batch. Source advance fails rather than silently rebinding. Normal bot
readers retain the default uncached mode; final publication still performs fresh full proof.
Do not activate partial coverage or treat cached metadata as proof of unchanged source bytes.

No live model install, PG image/schema change, private vector backfill or bot setting change has
been performed by this code task. Adoption requires current-head CI/Codex, real pinned embeddings
and Bolt quality, Orin latency/memory/residency/service-impact measurements, reviewed backup/restore/
rollback and complete private coverage, then owner Telegram usefulness/receipt acceptance.
Preserve existing source/delivery revocation and guarded rollback. Hybrid query budget adds to
graceful shutdown: use the actual provider.shutdown_timeout_seconds plus margin, not the prior
lexical-only180s service grace blindly. No sender/chronology, attachment, planner, reranker or living-doc scope.

## Implementation validation evidence

Local Linux full suite with actual disposable PostgreSQL17+pgvector1.0.0:1055 passed/1 platform
skip; Windows802 passed/254 database/platform skips. Includes original-to-vector-to-mocked-Bolt
integration, explicit empty/missing handling, vector custom backup/disposable restore, mapping/
cache corruption before ranking, lock/CAS tests and six real-await slow-header/drip cancellation
cases. Embeddings and Bolt in these tests are mocked, not real model-quality evidence. No live
Orin change occurred. Fresh current-head CI/Codex is tracked on PR59 after the review fixes.
