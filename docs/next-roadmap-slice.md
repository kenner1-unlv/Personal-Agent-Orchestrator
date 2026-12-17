# Next roadmap slice: durable state → Bolt provider → Telegram

## Current next slice — natural-language hybrid retrieval, 2026-12-17

Normal Telegram questions are connected to current read-only lexical RAG; see [status](STATUS.md)
and [deployment evidence](telegram-rag.md). Owner usefulness/real-question acceptance remains separate
from synthetic checks. The next retrieval improvement is [issue58 / T034](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/58):
candidate EmbeddingGemma through existing Ollama, pgvector in existing PostgreSQL17, retained
full-text search, deterministic rank fusion and the existing verified evidence/Bolt answer path.

The [concrete hybrid plan](hybrid-retrieval-plan.md) defines model/version/coverage tracking,
20+20 candidate fusion into8 candidates/4 budgeted passages, incremental derived-vector backfill,
Orin performance/model-residency checks and natural-question tests without exact identifiers.
This is planned only: no embedding installation, pgvector change or semantic promotion occurred.
Sender identity/date recovery, latest-email proof and living-document calculations remain distinct.

The older sections below describe the historical delivery sequence, not current missing capabilities.

## Update after live chat acceptance — 2026-12-14

The sequence below is historical planning; recovery and owner Telegram acceptance are now
recorded in [current status](STATUS.md) and [live evidence](live-chat-validation.md).
Next owner-confirmed workflow is [T026 Outlook/Filebot export](outlook-worker-contract.md),
issue #34. Implement the tool/evidence and scoped-policy gates, then recoverable worker and
synthetic export/transfer/receipt slices before supervised real ingestion. Reuse the approved
Windows export workflow; no direct mailbox API or general desktop shell is required. Tools
and cloud fallback remain disabled. A draft contract is not an implemented integration.

Owner direction, 2026-12-14: use the Orin as always-on authority with lightweight local inference;
Telegram is the preferred early messaging interface. A web/PWA interface is deferred, not a
prerequisite. The [scope](../PROJECT_SCOPE.md) security/evidence boundaries still apply.

## Current footing

Phase 0 and initial task core are merged. The Orin's managed Ollama endpoint now runs Bolt on
the updated runtime; [service details](orin-service-setup.md) distinguish live changes from code
that is only planned. Persistence contracts and local evaluation reports remain uncommitted drafts.
The complete assistant, durable scheduler, provider adapter and Telegram bot are not implemented.

## Small issue-linked delivery sequence

1. **Persistence baseline, issue #9 / T008.** Implement schema inspection, immutable migration
   ledger, transactional baseline migration and explicit legacy-schema adoption. First tests cover
   fresh installation, unchanged reapplication, drift/ahead rejection, concurrent migration and
   rollback. Preserve JSONB tasks and event invariants. Use only disposable local PostgreSQL.
2. **Recovery completion for #9.** Implement candidate backup plus verified disposable restore
   under the [existing contracts](../specs/002-durable-persistence/contracts/README.md). No
   restore-over-live, automatic deletion or real-data rollout. Keep #9 open until recovery tests pass.
3. **Bounded Bolt adapter, issue #18 / T017.** Consume external model/endpoint configuration;
   implement typed results, 4K initial context, output/concurrency/time limits, cancellation, usage
   and safe failure states. Test mocks before local synthetic inference; no silent cloud fallback.
4. **Early owner Telegram chat, issue #27 / T025.** Build only the conversation-persistence subset
   of #16 and shared identity boundary of #17. Outbound long polling, strict owner/private-chat
   allowlist, durable cursors, /status and /pause. Telegram adapter calls the Orin conversation
   service; it never exposes Ollama publicly or grants execution permissions. See
   [initial contract](telegram-first.md). Mock first; actual bot provisioning is a later owner step.
5. **Background work and actions.** Add leases/recovery/cancellation (#10), tool/evidence registry
   (#14) and scoped action-bound approvals (#15), then full responsibilities/scheduling (#16)
   and the scheduled synthetic acceptance slice (#19). Basic chat need not wait for the whole
   scheduler, but real tool actions must wait for their authorization/evaluation gates.

Deliver in small reviewed PRs with current-head CI and Codex review. Do not merge all future phases
into one change. Docs/contracts alone do not close implementation issues. No public deployment,
real mailbox, financial action or production credential is required for these initial slices.

## Deferred intentionally

No web UI, public inbound Telegram webhook, Tailscale enrollment, extra queue broker, always-on
desktop worker, or unrestricted remote shell is needed for the first Telegram conversation.
Richer action approvals and document sharing are separate increments; chat is not an approval token.
