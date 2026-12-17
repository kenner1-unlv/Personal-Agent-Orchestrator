# Implementation Plan: versioned local hybrid retrieval

Branchdocs/hybrid-retrieval-plan / PR59, issue58/T034, 2026-12-17. [Spec](spec.md).

## Summary and technical context

Python>=3.11, existing Pydantic/httpx/psycopg, PostgreSQL17 plus pinned pgvector1.0.0 image.
No new model SDK/service. Local fixed Ollama /api/embed model tag and digest, retrieval task
prefixes and768 dimensions; exact scoped cosine baseline plus keyword ranking and deterministic
weighted RRF. Original source text/ranges remain authority. Initial candidate stays disabled.

## Constitution check (pre/post design)

PASS: current explicit owner request authorizes source changes on PR59, not live promotion.
Deterministic authority/currentness outside models, no cloud/tools, synthetic tests/public reports,
immutable originals, per-operation PostgreSQL connections and bounded work. No unjustified
architecture additions. Real Orin/model/backfill/owner quality evidence remains a separate gate.

## Modules and ownership

- hybrid_math.py / embedding_provider.py: vector validation/cosine/RRF and pinned single-flight local API.
- hybrid_store.py / Dockerfile.pgvector: operator-only versioned extension/schema and exact scoped candidate search.
- chat_retrieval.py: provisional20-keyword candidates; selected indexed/original verification.
- hybrid_reader.py: mandatory calibrated threshold, canonicalized rank fusion, top8 original rehash.
- hybrid_build.py: fixed conservative contiguous embedding windows, hash cache, finite resumable steps.
- hybrid_cli.py: private operator settings/candidate refs, explicit initialize/start/step/finalize/status.
- hybrid_eval.py / hybrid_benchmark.py: synthetic fact-span oracle, separate calibration/held-out/absent metrics.
- chat_rag_config.py / chat_evidence.py: optional default-off hybrid composition, close/grace integration.
- tests/test_hybrid_*.py and test_embedding_provider.py: pure/fake, actual vector PG, scoped role, model mocks.

## Bounds and transaction design

20 candidates per leg ->RRF8 ->packet4; question1024 bytes; fixed model windows at most1024
conservative UTF8/NFKC bytes including prefix,32 per original passage, contiguous exact offsets.
Build step at most16 passages/8 embedding batches/90 seconds; one embedding batch<=16 and total
pin/embed/pin request deadline<=60seconds, one flight. Candidate<=100k passages/300k windows,
with cancellation covering slow headers and buffered body reads, and slot ownership through cleanup.
original batch verification16 files/32MiB/15s. Global operator build scope lock is nonblocking.
Fingerprints include semantic model/format/window identity, exclude scheduling knobs. Candidate
SQL deadlines apply throughout metadata/cache/finalization; bounded connection/bootstrap setup
retains existing5s connect/initial60s statement allowances, so no hard real-time SLA is claimed.
readiness requires exact current coverage, cached float-vector hashes and every mapping certificate
checked before ranked LIMIT; blank windows retain coverage but cannot win cosine ranking. Heavy
build/finalize hold candidate locks, not intake source locks; short final source CAS gates publication.

## Data, math and delivery

See [data model](data-model.md), [contracts](contracts/hybrid.md), [math](../../docs/hybrid-scoring.md).
No silent keyword fallback when explicitly enabled hybrid is unready/unavailable. Empty evidence
means0Bolt answer calls (a query-embedding call is allowed). Existing durable evidence tags and
pre-send owner/currentness/restart checks remain in force; extend graceful shutdown for embedding.

## Verification and delivery

Run mock/pure tests and actual disposable PG17+vector image on Linux/ARM CI; existing legacy tests
also pass. Test extension/backup/disposable restore and unchanged original rows, cross-scope,
source/model mismatch, corruption beforeLIMIT, partial coverage, concurrency/CAS, blank windows,
no truncation and held-out metrics. Gitleaks before commits; fresh current-head Codex and CI after
all changes. No live Orin/database/model/bot updates this task. Adoption additionally requires real
embedding/Bolt quality and latency/memory/residency measurements, reviewed private backfill and
owner Telegram usefulness/receipt. Document skips and mocked versus actual evidence accurately.
