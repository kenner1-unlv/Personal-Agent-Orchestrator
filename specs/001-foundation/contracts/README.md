# Initial interfaces

Draft next-step [durable persistence contracts](../../002-durable-persistence/contracts/README.md)
define proposed migration, backup and disposable-restore boundaries for T008 / issue #9.
They are not implemented interfaces yet.

Executable contracts are in [models](../../../pao/models.py), [store](../../../pao/store.py),
[dispatcher](../../../pao/permissions.py) and [lifecycle](../../../pao/lifecycle.py).

- `TaskStore.create(TaskInput) -> Task`: durable idempotency; changed inputs conflict.
- `get(UUID) -> Task`: missing ID raises KeyError; database failure is not success.
- `transition(UUID, expected_version, State, Evaluation?) -> Task`: atomic guarded transition
  and ordered event, raises ConflictError on stale version, ValueError on invalid state/evaluation.
- `history(UUID) -> tuple[(version, state)]`: ordered persisted lifecycle.
- `execute(tool, arguments, trusted_handler) -> ReviewResult`: deny before invocation; typed
  arguments and output. Only the mock tool is allowed. Handler registration is trusted code,
  not a caller-selectable HTTP function or model-controlled capability.
- `InferenceProvider.infer(InferenceRequest) -> InferenceResult`: initial synchronous protocol;
  transport cancellation/timeout/metrics contract must be expanded before real implementation.

No public API endpoints, model tool-calling loop or worker transport exists yet. In-process library
access is trusted and cannot be exposed directly to untrusted callers without identity/policy gates.
