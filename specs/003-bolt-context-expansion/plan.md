# Implementation Plan: Bolt working-context expansion

**Branch**: `feat/bolt-context-expansion` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)
**Input**: Owner-authorized side task, [issue #36](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/36).

## Summary

Replace application-only fixed limits with validated bounded profiles and deterministic transient
context selection. Preserve exact system/current request and database originals. Benchmark existing
Bolt on the actual Orin, then recommend configuration without deploying it.

## Technical Context

**Language/Version**: Python>=3.11; tested ceiling3.14 retained.
**Primary Dependencies**: Existing Pydantic/httpx/psycopg only; no tokenizer/model dependency added.
**Storage**: Existing chat PostgreSQL unchanged; synthetic benchmark metrics separate from runtime/private data.
**Testing**: pytest synthetic unit/PostgreSQL tests, Ruff, Gitleaks and existing hosted review gates.
**Target Platform**: Windows development; actual Linux ARM64 Orin; Ollama0.40.22 existing model.
**Project Type**: Modular monolith local inference adapter; bounded standalone synthetic benchmark CLI.
**Performance Goals**: Warm short TTFT measured against2s; >=90% synthetic fact retrieval; >=12GiB memory headroom.
**Constraints**: Concurrency1, timeout<=300s, history<=128 prior turns, output<=2048 tokens, input<=4MiB,
Telegram output<=3500 chars. No deployment/config/service change, new permissions/RAG/schema or private benchmarks.
**Scale/Scope**: One resident model serving interactive/document budgets; optional65536 benchmark only.

## Constitution Check

Before research and after design: PASS. Deterministic before inference, local-only loopback, no
permission expansion, bounded resources, private runtime separation and honest measured evidence.
Stored originals are untouched; failures cannot claim successful completion. The chosen estimator
is explicitly conservative, not a falsely claimed exact tokenizer. Live configuration remains an
owner review gate. No constitution exceptions or added services/dependencies.

## Project Structure

- `pao/context.py`: frozen validated settings and pure selection.
- `pao/chat_transport.py`: bounded profiles, one resident num_ctx, explicit no truncation/shift.
- `pao/chat_config.py`: optional validated private inference table, legacy4096 defaults.
- `pao/chat_store.py`: parameterized bounded prior-turn fetch without data mutation.
- `pao/chat_runner.py`: config plumbing and bounded graceful shutdown.
- `tests/test_context.py`, `tests/test_chat_postgres.py`: preservation/profile/history regressions.
- `scripts/benchmark_bolt_context.py`: synthetic-only device evidence.
- `docs/bolt-context-expansion.md`: audit, measured recommendation, rollback/future work.
- `specs/003-bolt-context-expansion/`: spec/design/contracts/tasks/evidence.

## Complexity Tracking

No exceptions. An exact tokenizer dependency was not added because this local runtime does not expose
a supported native tokenization API; conservative normalized-UTF8 budgeting plus server-side refusal
of truncation/shift is preferable to an unverified chars-per-token heuristic. The limitation is
documented; actual benchmark token counts come from runtime metrics.

## Done When

- [x] Plan and research/data-model/contracts/quickstart artifacts generated.
- [x] No registered extension hooks; skipped before/after planning.
- [x] Executable head dd0bf72 passed CI/completed Codex review; final documentation tracking remains subject to fresh-head gates.
- [ ] Owner reviews measured recommendation before live configuration changes (no deployment here).
