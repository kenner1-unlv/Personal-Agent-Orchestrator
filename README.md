# Personal Agent Orchestrator

A local-first personal executive assistant intended to manage work through durable knowledge,
authorized execution and selective communication. Orin is the planned authoritative control plane;
Windows is an optional execution node. This is an early foundation, not a deployed assistant.

## Start here
- [Owner-provided scope](PROJECT_SCOPE.md)
- [Constitution](.specify/memory/constitution.md)
- [Architecture](docs/architecture.md)
- [Implementation status and evidence](docs/STATUS.md)
- [Phased plan](specs/001-foundation/plan.md) and [prioritized tasks](specs/001-foundation/tasks.md)
- [Local synthetic quickstart](specs/001-foundation/quickstart.md)
- [Security](SECURITY.md) and [hardware/service gates](docs/deployment-verification.md)

Current slice: PostgreSQL task lifecycle, atomic history, request idempotency, concurrency control,
completion guard and deny-by-default synthetic dispatch. The mock review driver demonstrates
that slice without accessing email or inference. It does not ingest documents or run standing
responsibilities. No production credentials, paid calls, external messaging or deployments occur.

Planned: private authenticated API, scheduling, local inference, workers, Outlook/document
retrieval, approvals and responsive UI. Do not treat planned architecture as implemented behavior.
Private data, configurations and runtime storage must remain outside this repository.
