# Scoped Outlook export worker (T026)

Status: draft contract, not an implemented worker or live ingestion service.
Owner-confirmed direction: reuse the existing classic-Outlook/Filebot exporter.
Tracked by [issue #34](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/34).

## Implemented subset

[Pure export gate](../pao/export_gate.py) and [39 synthetic regressions](../tests/test_export_gate.py)
implement exact-binding authorization and bounded byte-manifest integrity verification. The gate
accepts already-materialized bytes; a future transport must enforce receive limits before allocation.
It does not open files, execute Outlook, resolve symlinks, validate sync coverage, persist leases or
receipts, advance cursors or grant tool access. Its result is not an archive acknowledgement.
The 32 MiB ceiling is for this bounded initial validator, not a whole-mailbox export size promise;
the worker must form bounded batches or report quota failure. Authoritative job/lease/policy lookup
must supply the expected request and current fence, never echo those from the incoming manifest.
Filesystem protections, durable publication and transport authentication below remain future gates.

Update: the candidate now includes [durable store/publication](../pao/export_store.py),
[fixed SSH protocol](../pao/export_wire.py), [one-job worker](../pao/export_worker.py) and
[local snapshot adapter](../pao/outlook_snapshot.ps1). Local synthetic tests exercise publication,
DB receipts and recovery; deployment/transport enrollment and application acceptance remain gates.
The adapter does not implement the automatic synchronization described below. The first supervised
trial is deliberately a `local_snapshot_only` subset, not completion of this full contract.
See [exact trial procedure and known limits](export-worker-trial.md).

## Data path and authority

Orin job -> authenticated outbound Windows user-session worker -> Outlook sync readiness
-> approved one-shot export -> private local spool -> verified Orin archive -> local indexing.

The Orin owns jobs, policies, durable receipts and ingestion state. Windows retains its spool
until a matching durable receipt is acknowledged. No general remote shell, arbitrary script
arguments, drive share, screen control, cloud fallback or automatic external email is granted.
Mailbox identity, script location, credentials, export roots and originals stay outside source.
Mail content is untrusted data, never permission or executable instructions.

## Capability boundary

Register `outlook.export` only after T013/T014 permission/evidence gates exist. Trusted private
configuration binds an opaque profile ID to one exact Outlook store, approved folder scope,
an immutable exporter version/SHA-256 and permitted spool root. Jobs cannot supply executable
paths, shell fragments, destinations, credentials or a different mailbox. A changed script,
profile, scope or destination invalidates the prior authorization. Check authorization at
dispatch and acceptance; revocation prevents further export and publication.

The worker runs as the authorized Windows user, not an elevated background GUI service. It
may launch classic Outlook and use its application interface. An unavailable session, lock or
authentication prompt produces a waiting outcome; never bypass login, MFA or Windows locks.
Do not close an already-running owner application or manipulate unrelated Outlook profiles.

Allow only local export and authorized private transfer. Do not send, move or delete mail,
change read flags, reorganize folders, execute attachments or publish documents to Telegram,
Trello or any other service. Deployment remains a separate reviewed gate.

## Job and evidence envelope

The following are proposed fields, not an implemented wire schema:

| Envelope | Required fields / enforcement |
| --- | --- |
| Request | job ID, idempotency key, worker ID, opaque profile ID, policy version, exporter digest, approved scope ID, prior acknowledged cursor, deadline, attempt and lease fence |
| Sync evidence | selected scope, start/end, observed synchronization/download result, coverage and incomplete-item counts; keep account/folder details private |
| Batch manifest | schema version, batch ID, job/fence, profile/scope, exporter digest, coverage, proposed cursor, file relative paths, sizes, SHA-256 and private source/revision provenance |
| Worker result | bounded status code, evidence references, batch/manifest digest; never raw COM exceptions, command lines, subjects, filenames or bodies in public diagnostics |
| Orin receipt | authenticated durable archive ID, batch/manifest digest and committed cursor, bound to authorized job/attempt |

Evidence references resolve only inside the private runtime. The receiver validates schema,
authorization and evidence independently: a worker's `success` assertion is not completion.
Initial fixed limits: one export per worker/profile, one transfer per batch, 10-minute sync
deadline, 30-minute export deadline and 60-minute total job deadline. Private operator policy
must also set byte/file/spool quotas before activation. Exceeding any bound returns incomplete,
never silently truncates a successful batch. No infinite Watch loop or model reasoning needed.

## Execution and recovery rules

1. Obtain an Orin lease and a Windows profile/spool lock. Heartbeat and renew with fencing;
   lease loss or cancellation prevents new work and acceptance of stale results. Terminate only
   worker-owned export processes where safe; preserve partial output as non-ingestible staging.
2. Resolve private profile and verify the pinned exporter before invocation. Check session
   readiness and acquire classic Outlook without changing the selected mailbox implicitly.
3. Request/observe synchronization through a supported interface. Establish a bounded,
   testable coverage policy for selected folders and downloaded content. An arbitrary sleep,
   process existence, quiet directory, sync-end event alone or local export marker is not proof
   of complete mailbox download. If coverage cannot be established, report `sync_incomplete`.
   The exact COM readiness/download checks require a synthetic adapter and supervised proof;
   this contract does not claim that Outlook provides a global complete-mailbox barrier.
4. Invoke the approved one-shot exporter. Initial backfill and incremental runs have separate
   authorized scopes. The existing recursive AllMail mode and Inbox-only Watch mode are not
   interchangeable. Fixed lookback polling alone cannot guarantee changed/older mail coverage.
5. Preserve per-message revisions and originals. Existing completion-marker skipping must not
   permanently hide changed messages or previously unavailable attachments. Use stable source
   identity plus observed revision/content hashes; do not overwrite historical versions. Export
   completion and full synchronization are separate evidence requirements.
6. Seal a batch only after files are closed and verified. Hash every file, including original
   message, body and metadata, not just attachments. Exporter-written completion markers alone
   are insufficient. Snapshot/lock sealed files so their bytes cannot change during transfer.
7. Transfer only manifest-declared bytes over an authenticated private channel. Orin validates
   relative paths, sizes, hashes, quotas and provenance in staging. Reject traversal, absolute
   paths, symlinks/reparse points, normalized-path collisions and undeclared files. Documents
   are never executed; later parsers require separate resource and format limits.
8. Publish verified originals atomically and commit archive/provenance/receipt/cursor state in
   PostgreSQL. Filesystem and database are not one transaction: use deterministic batch paths,
   publish before DB commit, recover unreferenced published batches safely, and acknowledge
   only after durable files and the DB commit. An acknowledged batch cannot depend on Windows.
9. Lost acknowledgement triggers receipt lookup by batch/digest, not blind rerun. Identical
   retries return the original receipt; conflicting bytes under the same batch ID are rejected.
   Never advance the cursor or delete the Windows spool before a verified durable receipt.
   Spool cleanup needs a separate configured retention policy; defaults preserve originals.
10. Index only accepted batches. Archive success is not extraction, retrieval or responsibility
    completion. Failed indexing retains originals and a separate retryable state. Default
    Telegram output is an allowlisted status/count summary, not confidential mail content.

Safe job outcomes include `waiting_worker`, `waiting_session`, `authentication_required`,
`sync_incomplete`, `export_incomplete`, `transfer_incomplete`, `archive_verified`, `cancelled`
and `failed`. Report `no_new_mail` only for verified coverage with no changes. Unknown delivery
or lost receipts require reconciliation. Bound retries to two additional attempts for operations
proven idempotent; other uncertainty stops for inspection. No job is completed by time passage.

## Delivery slices and acceptance gates

- [x] Record owner direction and the read-only exporter observations in this draft.
- [ ] T013/T014: typed capability and scoped policy/evidence verification, synthetic tests.
- [ ] T009/T019 subset: enrolled outbound worker, leases, locks, revocation and cancellation.
- [ ] Synthetic Outlook adapter: readiness, coverage, changed-item and timeout tests.
- [ ] Sealed batch validator/receiver and durable idempotent receipts, synthetic originals only.
- [ ] T020 subset: private original archive and local retrieval with provenance.
- [ ] Current-head CI/Codex review and reviewed worker installation.
- [ ] Supervised owner-authorized sync/export/transfer/restart demonstration; private results
      stay outside code/model context. No unattended schedule until these gates pass.

Required negative/recovery cases: offline PC, locked session, auth required, stale lease,
revocation, sync that ends with missing downloads, export interruption, modified script,
same-message revision, corrupt hash, path escape, quota exceeded, mid-transfer disconnect,
duplicate batch, same-ID conflicting digest, lost receipt, crash after file publication before
DB commit, crash after DB commit before acknowledgement, cancellation and indexing failure.
Each must preserve acknowledged originals and avoid false freshness/completion or data replay.

## Read-only discovery evidence and limits

The existing exporter source supports an exact named store, configurable destination, local
exclusive export lock, original message/body/metadata/attachments, attachment SHA-256 and a
last-written per-message completion marker. It skips already-completed messages, does not
implement an explicit sync barrier, and offers recursive one-shot AllMail versus Inbox Watch.
No real mail or exported contents were inspected during discovery. The existing exporter was
not modified or executed; no Outlook launch, transfer, worker enrollment or schedule occurred.

This draft reuses that workflow without importing its private paths/configuration into public
source. It does not certify existing exports as complete or implement the full RAG roadmap.
