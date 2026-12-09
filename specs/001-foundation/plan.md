# Implementation Plan: Foundation

**Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

## Summary
Establish public-safe governance and a small executable task slice before adding integrations.
The slice records a synthetic review in PostgreSQL, dispatches only an allowed mock operation,
evaluates structured output, persists evidence and returns a concise explicitly synthetic outcome.

## Technical Context
Python >=3.11, Pydantic 2, Psycopg 3, PostgreSQL 17; pytest and Ruff for checks.
Local validation: Windows x86-64, Python 3.14, Docker Linux PostgreSQL.
Target: Linux ARM64 Orin, later Windows workers. Dependency lock: [uv.lock](../../uv.lock).
Single-owner scale; no performance target invented before hardware measurements.
One process and one database suffice. Source is `pao/`, tests `tests/`, documentation `docs/`.

## Constitution Check
Public-safe data: synthetic only. Local authority: PostgreSQL, no cloud. Authorization:
deny unknown tools. Evidence: schema guard and explicit simulation. Simplicity: no queue broker,
frontend scaffold or empty adapter modules. Pre-design and post-design checks pass in this scope.
No claim of production security or complete administrative acceptance.

## Phased delivery and acceptance
0. Foundation: constitution, architecture, security, toolchain, CI definitions, models and backlog.
   Gate: lint/test/secret scan evidence and explicit unverified assumptions.
1a. Current core: durable task transitions, idempotency, concurrency, evaluation, mock dispatch.
   Gate: synthetic review persists across reconnects without duplicate work; denied handlers never run.
1b. Persistent assistant: migrations, leased scheduling, responsibilities, private authenticated
   FastAPI, bounded local provider and basic conversation. Gate: restart recovery and a scheduled
   synthetic task produce evidence-backed outcome without cloud disclosure.
2. Distributed execution: enrolled workers, heartbeat, leases/fencing, cancellation, transfer hashes,
   interactive locks. Gate: offline Windows waits safely; interruption cannot duplicate side effects.
3. Administrative workflow: mocked email/attachments first, immutable originals and provenance,
   lexical then semantic retrieval. Gate: all 13 steps of scope section 28, plus distinct failure states.
   Graph/live email requires a separate authorization and service-compatibility gate.
4. Codex: official supported adapter, isolated workspaces, budgets, independent evaluation.
   Gate: failed delegated result never completes parent; revision attempts bounded.
5. Assistant experience: responsive SvelteKit, phone/private notifications, approvals and controlled
   procedural proposals. Gate: user can inspect, reject and pause work; resolved items stay quiet.
6. Extensibility: MCP, additional providers/nodes/integrations and public documentation.
   Gate: contract tests and explicit data/permission policy for each adapter; publication authorized.

## Complexity and limitations
Development schema bootstrap is not a migration system. Structural evidence is not independent
artifact verification. Scheduler, inference, API, frontend, retrieval and real approvals are not built.
No additional infrastructure is justified yet.
