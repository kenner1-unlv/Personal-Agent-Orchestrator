# Implementation Plan: Email metadata

**Branch**: `feat/email-metadata` | **Date**: 2026-12-17 | **Spec**: [spec](spec.md)

## Summary
Build a versioned metadata-only candidate from accepted complete.json originals. Keep body
passage/vector IDs unchanged. Add sender/subject candidates to bounded hybrid fusion and attach
independently verified metadata to the selected evidence packet/citation footer.

## Technical Context
Python3.11+, existing Pydantic/psycopg/PostgreSQL17, pytest/Ruff. No new dependency/model/service.
Orin authority, replaceable Windows export. Maximum50000 messages,32 markers/operator step,
65536 bytes/marker, bounded query candidates and existing interactive packet/transport limits.
Existing database/body/currentness APIs remain compatible; new metadata policy defaults off.

## Constitution Check
PASS before/after design: deterministic normalization/proofs before inference, no cloud/tools,
no source disclosure, no original mutation, no full-roadmap completion claim. Separate issue60
and stacked PR based on unmerged59. No deployment before current-head CI/Codex and operator gates.

## Project Structure
- `pao/email_metadata.py`: normalization, original marker proof and bounded packet metadata.
- `pao/email_metadata_store.py`: immutable scoped build/readiness/search, versioned schema.
- `pao/email_metadata_cli.py`: explicit finite operator backfill/status/finalize.
- `pao/email_citations.py`: per-parent source display with UTF-16 delivery budget and labeled previews.
- Existing reader/policy/packet/evidence modules: default-off integration, unchanged body IDs.
- `tests/test_email_metadata*.py`: synthetic normalization, actual disposable PG and pipeline cases.

## Verification
Unit cases then actual disposable PostgreSQL scope/corruption/partial/CAS/readonly tests; full
Ruff/pytest/Gitleaks; current-head CI/Codex. Native source coverage and owner Telegram
receipt/usefulness remain distinct later gates. No private corpus inspection in coding context.
