# Data models

## Implemented
- TaskInput: bounded objective, nonempty acceptance criteria, idempotency key.
- Task: UUID, immutable request, lifecycle state, optimistic version, evidence references.
- TaskEvent: task FK, version, state, server timestamp; unique task/version.
- Evaluation: pass/fail, evidence references, unresolved findings. Completion requires pass,
  nonblank evidence and no unresolved findings; evaluator remains a trusted internal caller.
- ReviewInput/Result: synthetic thread ID and classification; strict boundary fields.
- InferenceRequest/Result: separated instruction/untrusted content, token limit, provider/model,
  simulation flag and latency. Protocol only; no connected provider.

Current lifecycle: created → queued → executing → evaluating → completed; failure/cancellation
are terminal. Full waiting/planning/delegation/retry states are deferred until their handlers exist.
Snapshots and audit events are transactional. Inputs are private runtime data, never source fixtures.

## Planned before persistent assistant completion
- Responsibility: ID, versioned objective, trigger, schedule/timezone, paused flag, next-run cursor,
  existing permission references. Natural-language requests produce inspectable proposals.
- Conversation/message: owner identity, role, content, timestamps, task references and provenance.
- ToolDefinition: version, input/output schemas, worker requirements, permissions/resource scope,
  sensitivity, side effects, timeout, retries, idempotency, validation and budget.
- Approval: owner, action digest including canonical args/destination/artifact hashes, expiry,
  policy version, consumption/revocation state. No broad approval boolean.
- Worker/lease: enrolled identity, capabilities, heartbeat, slots, expiry, fencing token, job and locks.
- Document/provenance: immutable hash/storage key, original name, source message/date/sender,
  project/entity links, revision/supersession, extraction status and indexing version.

Parent-child tasks, dependencies, assigned workers, criteria-specific verified evidence, attempt
limits, deadlines and resource-scoped permission snapshots extend Task via reviewed migrations.
