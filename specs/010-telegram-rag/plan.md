# Implementation Plan: Telegram RAG answers

Branch: feat/telegram-rag. Date: 2026-12-16. [Spec](spec.md). Issue56 / T033.

## Summary

Reuse current accepted body passages and the existing paired-owner Telegram worker. A private,
default-off standing read policy enables a provider wrapper: current question -> SELECT-only
current-scope search -> original byte/range verification -> whole-packet budget -> one existing
local Bolt call -> strict parsed answer and deterministic citations. No evidence bypasses inference.

## Technical Context

Python >=3.11, existing Pydantic/psycopg/httpx; PostgreSQL17, native Orin ARM64 and Docker, pytest/Ruff.
No new package, migration, permanent service or model. Eight ranked hits/four packet passages,
1024-byte question, 32MiB original input/15-second retrieval budget, existing interactive context/
2048-token output capability, answer1800 chars and final3500 UTF16 transport units. One inference,
no RAG retries. Existing conversation pause/cancel/send recovery retained.

## Constitution Check

Pre/post design: PASS. Owner authorization is this chat's explicit request for read-only answers.
Orin state remains authoritative; deterministic scope/currentness/provenance outside inference;
private data stays outside public source and coding-model context; no unbounded resources or cloud.
Citation format validation is not semantic correctness proof. Actual model/owner evidence remains
separate from mocked tests. Existing one-shot source selector metadata capture is reused; this
branch is stacked on the reviewed one-shot branch without marking its missing SMTP acceptance done.

## Project Structure

- pao/chat_retrieval.py: SELECT-only exact snapshot/membership search and original integrity.
- pao/chat_evidence.py: bounded prompt, deterministic missing/unsupported/failure routes, citations.
- pao/chat_rag_config.py: private standing policy and unchanged owner/settings/credential bindings.
- pao/chat_config.py and pao/chat_runner.py: optional trusted connection, no new poller.
- tests/test_chat_retrieval.py, test_chat_evidence.py, test_chat_rag_config.py: synthetic contracts.
- docs/telegram-rag.md and this directory: operator/acceptance evidence.

## Delivery and rollout

Test local mocked and disposable-PG behavior, secret-scan and issue-linked PR/current-head CI/Codex.
Install only a reviewed bundle/image. Provision separately scoped SELECT-only role and read-only
original archive mount; bind private policy to existing paired owner/settings. Preserve old image,
settings and service definition for rollback. Verify no active send before a graceful single-service
switch; do not create another poller. Run synthetic source/model/device tests, then let owner ask a
private question through Telegram. Capture only safe flags in coding tools. No blind replay after
restart. Update task evidence; owner receipt/quality remain owner-observed, never inferred from API.
