# Architecture and boundaries

Status: target architecture; only the foundation core is implemented. See [status](STATUS.md).

## Control plane
An event-driven Python modular monolith on Orin owns responsibilities, conversations, tasks,
approval records and evaluation. FastAPI will expose authenticated private interfaces; no API
or autonomous scheduler is exposed yet. Observe → interpret → plan → execute/delegate →
evaluate → persist → communicate, with bounded execution rather than a continuous LLM loop.

## Execution plane
Linux and Windows workers enroll through authenticated outbound private-network connections.
The control plane checks identity, revocation, tool/resource scope and policy before issuing a lease.
Heartbeats, fencing tokens and resource locks prevent concurrent interactive desktop/browser use.
Windows UI execution requires a visible interruptible interactive session; a background service
does not imply access to an unlocked desktop. Offline work waits; it is never marked completed.
Worker transport, leases, locks and adapters remain unimplemented.

## Knowledge plane
PostgreSQL is authoritative; hybrid retrieval combines structured metadata, lexical search and
eventually pgvector. Content-addressed immutable originals live outside source, independently
of summaries and embeddings. Each original retains message provenance, hash, dates, revision,
extraction status and supersession links. Observed facts and generated interpretations remain
distinct. Documentary, organizational, procedural, judgment, episodic and task memory have
inspectable representations, correction history and provenance. None of ingestion/retrieval is built yet.

## Inference plane
One provider-independent interface isolates local endpoints from orchestration. Tool output is
validated data, not authority. Providers need bounded timeout, cancellation, concurrency, usage,
latency, health and capability evaluations. No live provider or cloud fallback is configured.
The ~27B Qwen suggestion is a hypothesis, not a selected or validated model.

## Permission boundary
Owner requests → trusted policy → validated tool request → authorized adapter → structured result
→ objective-specific evaluator → persistent evidence → owner outcome. External content may
inform a request but cannot edit policy. Unknown tools fail closed. The current dispatcher permits
one synthetic read operation only; sends require approval and cannot execute. Approval issuance,
exact action binding, expiry, revocation and consumption are future work, not a bypass flag.
Internal callers are trusted; the library is not an authenticated multi-user security perimeter.

## Persistence boundary
Task snapshots and ordered events commit in a single PostgreSQL transaction. Idempotency keys
deduplicate identical requests and reject changed inputs. Row locks plus expected versions reject
stale writers. Completion needs a valid transition, passing evaluation, nonempty evidence and no
unresolved findings. Evidence references are currently checked structurally, not against real files.
New store instances recover committed state; executing tasks are not automatically replayed.
Actual crash recovery, leased job claiming and evidence verification remain separate gates.

## Interfaces
See [data model](../specs/001-foundation/data-model.md) and [contracts](../specs/001-foundation/contracts/README.md).
MCP is a later transport adapter, not the core tool API. Codex is optional, officially authenticated,
budgeted and isolated; subscription access is not presumed to provide API entitlement.
