# ADR 0001: Local modular monolith and PostgreSQL

Date: 2026-12-09. Status: accepted for foundation; deployment certification pending.

Use a Python modular monolith and PostgreSQL for authoritative tasks and audit events. Keep
execution and inference behind replaceable interfaces. Orin is the intended authority; local
Windows development databases are disposable, not a deployment decision.

Rationale: transactions and row locks supply initial correctness without Redis or a distributed
broker. Avoid introducing services for capabilities that ordinary software already supplies.
PostgreSQL 17 is a conservative test baseline, not a claim that it is the latest release.
Do not add pgvector until document retrieval is implemented and ARM64 packaging is verified.

Consequences: PostgreSQL is required for persistence tests. No SQLite fallback hides database
failure. Schema bootstrap is development-only; versioned migrations precede durable real data.
Python 3.11 is the initial minimum; local validation uses 3.14. ARM64 CI is configured but not
equivalent to Jetson/JetPack validation. FastAPI/SvelteKit remain planned, not empty scaffolding.
