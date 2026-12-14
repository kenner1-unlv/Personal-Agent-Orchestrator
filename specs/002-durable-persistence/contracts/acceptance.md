# Persistence contract acceptance cases — proposed, not executed

These cases define T008's implementation gate; none is claimed as a new passing test here.
Use synthetic data and explicitly provisioned disposable databases only.

| ID | Case | Required result |
| --- | --- | --- |
| MIG-01 | Fresh empty database | Versioned baseline and ledger initialize; valid task can persist. |
| MIG-02 | Matching target applied twice | Second run is a verified no-op; no duplicate ledger/event rows. |
| MIG-03 | Matching legacy foundation with synthetic tasks | Explicit adoption preserves every UUID, request, version, evidence and history; records baseline atomically. |
| MIG-04 | Legacy schema/constraints or task-history mismatch | Adoption fails without data or ledger mutation. |
| MIG-05 | Applied migration bytes changed | Drift detected; startup/write gate and migration application block. |
| MIG-06 | Database version newer than application supports | Distinct schema-ahead result; no writes/downgrade/reset. |
| MIG-07 | SQL error/cancellation during migration | Current SQL and ledger entry roll back; prior committed versions remain correctly reported. |
| MIG-08 | Concurrent migrators / advisory-lock holder | One serialized winner; other revalidates or times out; no double application. |
| MIG-09 | Plan becomes stale before application | Plan rejected under lock; no silently substituted migrations. |
| MIG-10 | Database unavailable or privilege denied | Safe explicit failure, no in-memory fallback and no secret-bearing logs. |
| BAK-01 | Synthetic baseline with multiple states/events | Consistent custom-format candidate backup; final digest/size/catalog verified; incomplete path not reported complete. |
| BAK-02 | Kill/fail/timeout dump | Partial output never finalized; no unrelated backup removed. |
| BAK-03 | Backup and migration overlap | Shared/exclusive lock contract prevents schema/manifest version mismatch. |
| BAK-04 | Existing backup name or unsafe destination | No overwrite, path traversal or symlink escape; owner-only artifacts. |
| BAK-05 | Unsupported PostgreSQL client/server combination | Reject before dump/restore; document actual compatibility evidence. |
| RES-01 | Restore complete backup to provisioned empty disposable target | Schema/ledger and synthetic snapshot/history/evidence checks all pass. |
| RES-02 | Corrupt dump, hash mismatch, malformed or unknown manifest | Reject without declaring recovery or changing active database. |
| RES-03 | Source==target, live target, nonempty target or fake disposable flag | Reject; no destructive cleanup/overwrite. |
| RES-04 | Restore exits nonzero/cancels/times out | Report incomplete target; no automatic switch/replay; no private data in diagnostics. |
| RES-05 | Fresh process after restore repeats completed request | Original task and history returned; no duplicate execution. |
| RES-06 | Task counts match but UUID/evidence/history is wrong | Validation fails; aggregate count is not sufficient proof. |
| RES-07 | Dump references external documents not backed up | Database-only result explicitly excludes whole-system recovery. |
| SEC-01 | Credentials/payloads in underlying errors and subprocess output | Only safe codes and IDs are emitted; fixture values never appear in logs/results. |

## Implementation sequencing

1. Turn schema inspection/ledger/legacy-adoption cases into failing synthetic integration tests.
2. Implement migration behavior without changing the accepted task representation.
3. Implement backup and disposable-restore interfaces behind deterministic operator boundaries.
4. Execute recovery tests, including kill/cancellation and a new-process idempotency check.
5. Run lint, complete synthetic suite, secret scanning, hosted platform CI and independent Codex
   review before merge. Keep T008 unchecked until these implementation/evidence gates pass.
