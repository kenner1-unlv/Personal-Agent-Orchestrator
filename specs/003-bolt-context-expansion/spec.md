# Feature Specification: Bounded Bolt working-context expansion

**Feature Branch**: `feat/bolt-context-expansion`
**Created**: 2026-12-14
**Status**: Approved owner scope; implementation/benchmark evidence tracked separately
**Input**: Owner's independent local inference context-expansion side task; issue [#36](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/36).

## User Scenarios & Testing

### User Story 1 - Retain useful conversation context (Priority: P1)

The owner can continue longer conversations without losing the current question or trusted system
instructions. Older history may be removed only from the in-memory request; stored originals remain.

**Why this priority**: The current application imposes limits below the existing model's capacity.
**Independent Test**: Synthetic conversations exceeding six turns/twelve messages preserve the current
request, retain recent complete turns within the chosen budget and leave database messages unchanged.

**Acceptance Scenarios**:
1. Given an over-budget conversation, when selected, then oldest complete prior turns are dropped,
   while system instructions/current request/output reserve remain intact.
2. Given identical adjacent complete history turns, when selected, then redundant prior copies may
   be removed, but a repeated current request remains.
3. Given a current request too large for the budget, when submitted, then it fails explicitly without
   silently clipping instructions or sending an unbounded provider request.

### User Story 2 - Select bounded conversation/document profiles (Priority: P1)

Trusted private configuration selects resource-bounded inference profiles, including 4096 rollback,
interactive8192–16384 and document32768, with generation capacity up to2048 tokens.

**Independent Test**: Invalid settings fail closed; both profiles send the same chosen resident capacity
to one local provider, with no additional model, cloud fallback, tool permission or database schema.

**Acceptance Scenarios**:
1. Given profile budgets within one resident capacity, when switching use cases, then no unnecessary
   resident-context change is requested.
2. Given a longer document answer, when generated, then it cannot bypass the unchanged Telegram
   transport/output persistence limits.
3. Given no new configuration, when starting, then bounded4096/512 rollback defaults apply.

### User Story 3 - Choose based on actual device evidence (Priority: P2)

The owner reviews a measured recommendation before changing live deployment.

**Independent Test**: Synthetic4096/8192/16384/32768 trials report latency, throughput, memory,
retrieval accuracy, repeats and observed service health;65536 is optional with adequate headroom.

**Acceptance Scenarios**:
1. Given the live local model, when benchmarked, then prompts are synthetic and each trial is bounded.
2. Given insufficient memory or failed service health, when observed, then benchmarking stops.
3. Given benchmark completion, when reporting, then measured versus unverified effects are distinct
   and prior runtime residency is restored without changing service/model defaults.

### Edge Cases

Invalid profiles, unpaired history, role/extra-field injection, multibyte/normalized text, output
capacity consuming the input budget, current request exceeding budget, transport-limited answers,
provider concurrency exhaustion, active chat during benchmark, warm cache effects and cold reloads.

## Requirements

### Functional Requirements

- **FR-001** Audit hardcoded limits in provider, history, adapter, configuration and actual local runtime.
- **FR-002** Replace8000-character/12-message/six-turn/512-generation application restrictions with
  validated configurable budgets, bounded history fetch and output limits up to2048.
- **FR-003** Always retain trusted system instructions and current request unchanged; never let untrusted
  content become system authority.
- **FR-004** Trim only oldest complete prior turns; deterministically remove only adjacent duplicate
  complete history turns. Persisted originals remain unchanged.
- **FR-005** Reserve output capacity and safety margin. Use conservative token-aware budgeting where
  an exact model tokenizer is unavailable; document the estimator's underutilization limitation.
- **FR-006** Preserve input-byte, message-count, request-timeout, output-character and concurrency bounds.
  Refuse server-side prompt truncation/context shifting rather than silently losing instructions.
- **FR-007** Support independent interactive/document budgets within one resident model configuration.
  Model/runtime replacement, extra resident models and cloud fallback are prohibited.
- **FR-008** Keep transport/owner identity/authorization/approval gates unchanged; do not add schema.
- **FR-009** Benchmark requested window sizes using actual token counts/metrics, not characters alone.
- **FR-010** Record available/consumed memory, TTFT, prompt/decode throughput, end-to-end latency,
  long synthetic retrieval accuracy, repeated-request stability and observed service impact.
- **FR-011** Keep all benchmark prompts/results free of private business data, secrets and conversation
  contents. Idle checks may read only aggregate busy counts using deterministic local code.
- **FR-012** Do not change live deployment until results/recommended configuration are reviewed.
- **FR-013** Document future summaries/living documents/source ranking/structured facts/provenance and
  KV-cache quantization evaluation; implement none in this side task.

### Key Entities

- **Context profile**: working budget, output reserve, safety/retrieval reserve, history/input/output/time bounds.
- **Resident configuration**: one model context capacity serving both profiles.
- **Prepared context**: selected transient messages and safe numeric trim estimates; never persisted replacements.
- **Benchmark evidence**: synthetic accuracy/resource/latency measurements, runtime identity and limitations.

## Success Criteria

- **SC-001** All synthetic trimming cases retain exact system/current request and unchanged persisted originals.
- **SC-002** Expanded profiles support more than twelve messages when their budget permits; malformed or
  over-budget current inputs never invoke the model.
- **SC-003** At least three long retrieval requests at each required size are measured; at least90% fact
  accuracy and12GiB available-memory headroom are required for recommending a profile.
- **SC-004** Warm short interactive TTFT is measured against a2-second target, separately from long-document
  prefill latency; a larger capacity is not presented as making long prompts instant.
- **SC-005** All required checks/current-head review pass; live configuration remains unchanged.

## Assumptions

- Owner-authorized direct synthetic requests may use the existing Orin model endpoint without deployment.
- The inspected GGUF advertises65536 maximum context; model cards for other variants are not device proof.
- Telegram's existing4000-character incoming/3500-character outgoing application bounds remain intact.
- Automatic summaries, RAG integration and Outlook/corpus responsibilities belong to separate work.
