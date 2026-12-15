# Implementation plan

1. Extend existing exact-bound request protocol with a strict corpus request subtype so old
   manifest serialization/hashes remain compatible. Keep JSONB job snapshots and per-operation
   PostgreSQL connections; no unnecessary schema churn in the export queue.
2. Build owner-only private inventory with bounded streaming hashing (not transport splitting),
   stable whole-file batches and complete-marker consistency checks. Pin inventory/configuration
   digests on both ends. Receiver checks payload membership against that trusted inventory.
3. Queue only missing batches, block uncertain leases by default, and permit explicit bounded
   owner retry/replacement. A restarted process reconciles before one idempotent redelivery;
   it never runs Outlook or changes bytes after uncertainty.
4. Verify complete archive/receipt coverage and all original hashes before index writes. Store
   bounded immutable message revisions and source pointers in optional `pao_knowledge` schema
   in the existing PostgreSQL service. Use its built-in full-text index for the demonstrated
   lexical query workload, not another vector/database service.
5. Test synthetic boundaries on Windows and disposable PostgreSQL17, plus real DB backup/restore.
   Run Gitleaks, PR CI and current-head Codex review before installing new executable code.
6. Deploy into isolated existing-export runtime, temporarily authorize pinned corpus, transfer
   intact files and validate/index locally. Report operational counts only, keep actual data private,
   disable the transfer policy afterward and document remaining semantic/attachment work.

## Query limits and interpretation

Initial index stores a64,000-UTF8-byte body prefix with explicit truncation. PostgreSQL17 documents
a1MiB tsvector limit in [full-text limits](https://www.postgresql.org/docs/17/textsearch-limitations.html).
Original bodies remain archived; this index is not proof that every word/attachment is searchable.
Parameterized websearch queries, bounded results/context and original citations are deterministic.
Snippets are untrusted plain text, not HTML-safe or authority; see
[official search controls](https://www.postgresql.org/docs/17/textsearch-controls.html).
Semantic model selection, text passage segmentation and extraction/OCR are subsequent reviewed
increments, not hidden prerequisites or falsely completed claims.
