# Existing-export corpus operations

The owner-approved workflow reuses completed local exports; it does not run Outlook, change
mailbox state, or create another mail-download directory. Originals remain intact on Windows
and are hash-verified on the Orin. Text passage splitting for future embedding models is a
different operation and must never overwrite or split the stored originals.

## Boundaries and resource limits

- A private SHA-pinned inventory defines exactly which completed-message files are authorized.
- Files up to32MiB go first; larger files go last in singleton batches. Raised64MiB total batch
  limit includes provenance. Unsupported larger artifacts fail explicitly; no silent omission.
- Worker is outbound restricted SSH with one job at a time, expiring leases, exact membership
  and byte/hash checks, durable receipts and at most three owner-authorized attempts per batch.
- Uncertain sends are reconciled against receipts. A cancelled pending record is preserved as
  retired evidence only after authenticated terminal-state confirmation, never on absence alone.
- The worker key cannot run arbitrary commands, forward ports, queue jobs or search knowledge.
  Operator commands use the owner's administrative SSH identity and private settings.
- No cloud call, inference-profile change, Telegram business-content disclosure or scheduled
  task is enabled by corpus ingestion. The context-expansion proposal is a separate PR.

## Verify before indexing

The index command checks that every expected batch has a committed receipt, manifests match
their authoritative requests, provenance matches the pinned inventory and every artifact hash
matches. Missing, cancelled-only, conflicting or corrupt coverage prevents indexing.

Indexing commits immutable message revisions individually, but queries remain blocked until
`complete_inventory` verifies the exact expected message-ID set. States distinguish `unindexed`,
`incomplete` and `ready`; a successful search with no matches is only valid in the last state.

## Private owner commands

The installed owner-only wrapper pins the private database connection and inventory. Run in
your own SSH terminal, not through a public/coding-agent transcript:

```sh
/data/pao/export-trial/bin/knowledge stats
/data/pao/export-trial/bin/knowledge search --query 'YOUR PRIVATE QUERY' --limit 5
```

From Windows, `ssh pao-orin` opens that terminal. Search results contain private metadata,
untrusted snippets and citations to stored originals; do not paste results into public issues,
source, CI artifacts or coding-agent context. Snippets are plain text, not HTML-safe content.

The `stats` command returns only readiness/counts/truncation/extraction statuses. The transfer
policy is disabled after completed acceptance; this does not delete originals or disable private
owner retrieval. No worker daemon or unattended responsibility is installed.

## Initial retrieval scope

This is a PostgreSQL lexical retrieval foundation over email text and selected metadata, with
source pointers. It is not yet semantic embeddings or a generated RAG-answer/chat integration.
The index stores a bounded64,000-UTF8-byte body prefix and reports truncation. Original body,
completion metadata, message container and declared attachments remain in the private archive.
NULs are normalized only in derived index text, with a flag; archived bytes are unchanged.
Attachment parsing, OCR, embedding passages and source-cited generated-answer acceptance remain
separate reviewed increments. Do not claim every attachment or word is already searchable.

## Recovery

Accepted originals publish durably before database receipt commit. An interrupted publication
can leave private staging/orphan directories; exact digest reconciliation must verify and sync
before acknowledgement. Never delete runtime files merely to clear an uncertain outcome.

Database recovery includes export jobs, knowledge revisions, source pointers and readiness
markers. It does not recreate external original files: archive filesystem backup/restore is
a separate acceptance requirement. Retain the Windows originals and private archive until a
reviewed retention and complete backup/restore policy is proven.
