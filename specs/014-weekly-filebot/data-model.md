# Data model

Orin owns the explicitly initialized `pao_filebot` schema; no native migration has been applied.

- Policy: reviewed version/hash, fixed worker/session and six named website sources, budgets/quotas.
  Schedule is strictly disabled in this slice.
- Run: UUID/idempotency key, policy snapshot/hash, fenced lease, source outcomes, summary and events.
  One active run prevents overlap. Expired leases never silently re-export.
- Archived source: opaque reference/object IDs, final intake receipt digest, archive UUID,
  manifest/content hashes, source/collection dates and size. Requires independent receipt resolver.
- Handoff: immutable run/policy/session/turn IDs, sources and every configured source's outcome.
  Partial failures stay visible and cannot satisfy complete workflow acceptance.
- Summary: exact run/handoff digest, bounded decisions/discrepancies/missing details/deadlines,
  admitted source refs only. Owner review required; reject external-reply/inventory-upload claims.

Run: `queued -> collecting -> handoff_pending -> handoff_uncertain -> handoff_accepted -> awaiting_owner_review`.
Handoff: `pending -> dispatch_started -> accepted -> summary_received`.
Commit dispatch_started BEFORE send. Uncertain work permits read-only reconciliation, never blind
requeue. Host acknowledgment and validated summary are separate durable states. Identical result
replay is idempotent; changed results conflict. No schedule-enabled state exists.
