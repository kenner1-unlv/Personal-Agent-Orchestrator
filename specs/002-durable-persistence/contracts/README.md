# Durable persistence contracts — draft v0.1

Issue: [T008 / #9](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/9).
Scope: next-step item 2 (migrations and backup/restore), **not** Phase 2 distributed workers.
Status: implemented and reviewed through PRs #29/#30, installed and recovery-verified on the
actual Orin; T008 / issue #9 is complete. See the [current checkpoint](../../../docs/live-deployment-checkpoint.md)
and [deployment/evidence boundary](../../../docs/recovery-deployment.md). The original
[acceptance matrix](acceptance.md) remains the detailed contract, not a whole-system recovery claim.

## 1. Boundaries and invariants

- PostgreSQL remains authoritative. Snapshot and event consistency, idempotency keys, task UUIDs,
  versions and evidence must survive upgrades and restoration without semantic changes.
- Preserve the accepted JSONB task representation and per-operation connections. No pooling,
  query-column promotion, new indexes or queue service is justified by this contract.
- Production runtime, dumps and manifests remain outside source. Runtime paths are validated
  absolute paths under the configured private root, not values provided by an inference model.
- Connection credentials are resolved by deterministic code from an owner-controlled external
  configuration/secret handle. Never put DSNs, passwords, environment dumps or private row data in
  result objects, exception messages, logs, command arguments or checked-in fixtures.
- Bound database connection, advisory-lock and statement timeouts, and backup/restore subprocess
  duration. Initial proposed defaults: connection 5 s, lock 10 s, statement 60 s, backup/restore
  300 s; all must be validated positive bounded configuration, with cancellation supported.
- These are trusted operator interfaces, not model-callable tools. Runtime data-directory creation
  is not permission to migrate a real database, overwrite existing data or enable integrations.

## 2. Contract vocabulary

All request/result objects must be strict immutable validated records with unexpected fields rejected.
Timestamps are UTC. UUIDs and SHA-256 digests have explicit types/validation. Serialized reports use
relative artifact keys and safe identifiers; never disclose private absolute paths to a cloud model.

| Record | Required fields and meaning |
| --- | --- |
| MigrationDescriptor | Increasing integer version, human-readable name, SHA-256 of immutable migration bytes, minimum compatible schema version. Migration SQL is packaged trusted source, never supplied in a request. |
| SchemaState | Applied version, ordered ledger entries, compatibility status (`compatible`, `uninitialized`, `legacy_untracked`, `ahead`, `drifted`, `invalid`). |
| MigrationPlan | Plan UUID, current ledger digest, ordered target descriptors, target version, application-supported version range. Planning makes no database changes. |
| MigrationResult | Operation UUID, status (`applied`, `no_change`, `blocked`, `failed`, `cancelled`), before/after versions, applied descriptors, safe failure code. |
| BackupManifest | Format version, backup UUID, UTC creation time, PostgreSQL server/client major versions, schema version/ledger digest, dump relative key, byte size and SHA-256, completion state. No task/mail/document content. |
| BackupResult | Operation UUID, status, finalized manifest reference or no artifact, safe failure code. Successful process exit alone is not sufficient to claim backup validity. |
| RestoreRequest | Verified backup reference/digest, explicitly provisioned disposable target handle, expected target identity, cancellation/deadline. No arbitrary shell or SQL. |
| RestoreResult | Operation UUID, status (`verified`, `blocked`, `failed`, `incomplete`, `cancelled`), restored schema/ledger versions, deterministic validation results, unresolved findings and safe failure code. |
| ValidationReport | Operation UUID, overall pass/fail, named required checks with pass/fail results, safe evidence references and unresolved findings; no private row values. |

Proposed interface signatures (not executable implementations):

```text
inspect_schema(connection_handle) -> SchemaState
plan_migrations(connection_handle, target_version) -> MigrationPlan
apply_migrations(connection_handle, plan, operation_context) -> MigrationResult
create_backup(connection_handle, private_backup_root, operation_context) -> BackupResult
restore_to_disposable(backup_reference, target_handle, operation_context) -> RestoreResult
verify_restored_state(target_handle, expected_contract) -> ValidationReport
```

`operation_context` identifies an authorized operator operation, timeouts and cancellation; it cannot
grant permissions. A later model-facing tool needs its own policy/approval boundary before exposure.

## 3. Schema initialization and migrations

1. Inspect an existing database without treating `CREATE TABLE IF NOT EXISTS` as schema verification.
   Detect absent, compatible, ahead-of-application, unknown and drifted schemas distinctly.
2. Maintain a versioned ledger containing version, immutable checksum, migration name, application
   version and commit timestamp. Verify every applied checksum on startup and before migration.
3. Serialize migration application through a database advisory lock with a bounded wait. Once locked,
   re-read the ledger and revalidate the exact plan digest. A stale plan is rejected, not amended silently.
   Use a fixed project lock identity and a dedicated session held through the full operation; callers
   cannot choose a different lock key to evade serialization or backup coordination.
4. Apply the requested migration batch and its ledger insertions in one transaction. Default migrations are entirely
   transactional; reject nontransactional operations rather than introducing partial-success semantics.
5. On failure/cancellation, roll back that requested batch and its ledger entries. Previously committed
   migrations remain recorded; return the actual resulting version, not an all-or-nothing fiction.
6. Reapplication is a no-op only when the target version and immutable ledger checksums match.
   A version ahead of this application, checksum drift or unknown baseline blocks all task writes.
7. Separate trusted schema-management privileges from ordinary runtime writes before using real data.
   Routine application startup inspects compatibility; it does not silently run schema changes.
8. Automatic downgrade/destructive reset is unsupported. An incompatible upgrade requires an
   owner-reviewed recovery plan and verified backup, never a model-selected rollback command.

### Adopting the existing foundation schema

The current foundation has tables but no ledger. Report `legacy_untracked`; do not assume version 1.
An explicit operator-approved adoption operation must compare actual columns, types, constraints
and required uniqueness/FKs with the exact foundation baseline and verify that task JSON parses,
latest events agree with snapshots, event versions have no gaps/duplicates, and idempotency keys
remain unique. If any check fails, stop without changing data or recording adoption. When all checks
pass, create/record the baseline ledger atomically under the migration lock without rewriting tasks.
A fresh empty database instead initializes the same baseline through its versioned migration.

## 4. Backup creation

- Use a PostgreSQL-consistent logical dump (proposed `pg_dump` custom format), with a compatible
  client version verified before execution. Do not copy a live PostgreSQL data directory as a backup.
- No passwords in CLI arguments. Use an external owner-only PostgreSQL password file or another
  supported deterministic secret mechanism; suppress raw command/environment/error payloads.
- Write to a unique owner-only partial artifact in the external backup root. Never overwrite an
  existing backup. Finish the dump, inspect its archive catalog, compute SHA-256 and size, then
  publish a complete manifest atomically. Flush file/directory metadata where supported before success.
- A completed dump is a candidate backup, not proof of successful recovery. Only a verified restore
  drill supplies recovery evidence. Hash/catalog checks do not replace restoring and validating data.
- Prevent schema change during dump/version capture using a compatible shared advisory lock held
  throughout backup inspection and dump execution; migration uses the corresponding exclusive lock.
  Normal application writes may continue under PostgreSQL snapshot consistency.
- Treat interrupted output as incomplete. Do not promote a partial dump to a complete artifact or
  automatically delete unrelated backups. Cleanup and retention are explicit operations.
- Manifests are untrusted input on restore. Validate format, digest and containment; reject absolute
  paths, traversal, symlink escapes, unexpected formats and unknown versions.

## 5. Restore and recovery validation

Initial restore contract supports **disposable verification targets only**. Replacing a live database,
automatically reconnecting services or deleting existing targets is outside this initial interface.

1. Validate manifest/dump hash and archive format before restoration. Match the target's live
   identity to the explicitly provisioned disposable handle. Reject source==target and nonempty
   targets, including existing application data; a user-supplied `disposable=true` flag is insufficient.
2. Restore trusted/operator-origin backups only, using fixed arguments and an isolated least-privilege
   environment. Database dumps can contain executable database objects; checksum integrity is not
   proof of safe content. Disable external side-effect adapters in verification environments.
3. Bound execution, capture safe exit/failure codes and fail without switching the active database.
   On failure, report the actual target state as incomplete; no implicit retry or destructive cleanup.
4. Verify schema compatibility and ledger checksums; parse task snapshots; check snapshot/event
   version agreement, no missing event sequences, unique idempotency keys, preserved UUIDs and
   evidence, and all expected synthetic task/history fixtures.
5. Open a new connection/process to the restored target and repeat an existing completed synthetic
   request. It must return the original task without duplicate execution or extra history.
6. Return `verified` only when all required checks pass with no unresolved findings. A process exit 0,
   expected row count or agent claim alone cannot establish recoverability.

Whole-system document/browser/memory recovery is not proven by a database-only restore. A later
artifact-backup contract must cover originals and their hashes consistently with database metadata.

## 6. Safe failure codes and observability

Examples: `connection_unavailable`, `lock_timeout`, `stale_plan`, `schema_ahead`, `checksum_drift`,
`legacy_adoption_required`, `baseline_mismatch`, `dump_incomplete`, `backup_invalid`,
`target_not_disposable`, `target_not_empty`, `restore_incomplete`, `validation_failed`, `cancelled`.
Emit only operation IDs, safe codes, versions and nonsensitive aggregate results. Never log raw
database exceptions, SQL parameters, row bodies, credentials or backup contents.

## 7. Deliberate exclusions and open operational decisions

- No production migration/restore, destructive rollback, restore-over-live operation, automatic
  retention deletion or real-data ingestion is authorized by this draft.
- Retention, encryption keys, off-device destination, recovery-point/recovery-time objectives and
  final timeout sizing require owner decisions/measurements before real data is retained.
- A backup under `/data/pao/backups` shares the runtime SSD and is **not** off-device protection.
- ARM64 PostgreSQL/client packaging and backup tooling remain to be installed/verified separately.
  Directory setup and an existing Docker daemon do not establish database readiness.
