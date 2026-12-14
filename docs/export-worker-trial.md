# Supervised worker trial (T026)

This is a one-job trial, not a scheduled mail/RAG rollout. Never enable the worker from a model
proposal. The owner chooses the profile, destination and approved script in private configuration.
The bot still has no tool access or cloud fallback. The original exporter is not modified.

Owner correction: the first real-data trial reuses the existing completed exports **read-only**.
Use `mode=existing_exports`, `export_source` set privately to that existing directory, and
`max_messages=1`. The worker imports only the most recently completed message (within its byte
quota), preserving its original/body/metadata/attachments and private path mapping. No Outlook
launch, exporter invocation, new download directory or duplicate mailbox download is involved.
Its control directory contains locks/receipt bookkeeping only. `existing_export_subset` provenance
is not proof that the whole corpus or latest server mail was ingested. The shortcut may continue
to refresh the same original folder; future delta ingestion is separate work.

## Review and installation gates

Use a specific commit with current-head CI and completed Codex review, not this branch's moving
tip. Install its wheel into separate Windows/Orin virtual environments outside the existing chat
deployment. Verify that the wheel includes `pao/outlook_snapshot.ps1`. Do not change chat services,
the chat token/owner files or the native Ollama service. This workflow never consumes the Telegram
token. Local tests are not a substitute for hosted review or live transport/application acceptance.

The receiver runs on the Orin under an owner-controlled account, with an owner-only archive root
outside source, preferably on the SSD. Windows requires classic Outlook, Windows PowerShell,
OpenSSH, an unlocked authorized user session and a private local spool outside Git/OneDrive.
Protect all Windows settings/spool/key paths with owner-only NTFS ACLs; Python mode bits do not
enforce Windows ACLs. Root validation checks Unix ownership/modes, source ancestry and symlinks;
it does not certify NTFS ACLs. Do not use a shared/writable spool on either machine.

## Private configuration (illustrative placeholders only)

Windows worker settings JSON, stored outside the checkout (for example under LocalAppData/PAO):

```json
{
  "ssh_alias": "pao-export-worker",
  "spool_root": "C:/PRIVATE/worker-spool",
  "exporter_path": "C:/PRIVATE/approved-exporter.ps1",
  "exporter_sha256": "REPLACE_WITH_APPROVED_SCRIPT_SHA256",
  "store_name": "OWNER_SELECTED_STORE_OR_SYNTHETIC",
  "worker_id": "desktop-trial",
  "profile_id": "owner-profile",
  "scope_id": "inbox-one-day",
  "days_back": 1,
  "max_files": 1000,
  "max_bytes": 33554432,
  "mode": "synthetic",
  "allow_local_snapshot": false,
  "export_source": "C:/PRIVATE/existing-exports",
  "max_messages": 1
}
```

The settings are strict; placeholder values are not runnable credentials. For the synthetic trial
the exporter is not opened/executed, but the binding still pins its digest. In live mode, hash the
existing approved exporter deterministically and copy those bytes into the job directory before
execution. Script/configuration changes require a new owner policy, not automatic acceptance.

Print only the opaque binding for the Orin policy, never the settings/mailbox values:

```powershell
& $WorkerPython -m pao.export_worker --settings $WorkerSettings --binding
```

Orin policy JSON contains `binding` from that output, `version: 1`, `enabled: false`, a timezone-aware
future `expires_at`, `max_files: 1000` and `max_bytes: 33554432`. Enable it only for the approved
one-job trial. The configuration digest binds mode, lookback, script path, mailbox selection,
spool, SSH alias and quotas as well as opaque identities. Keep settings and policy mode 600.

Orin receiver settings JSON has exactly these keys:

```json
{
  "database_url_file": "/PRIVATE/export-runtime-database-url",
  "archive_root": "/PRIVATE/export-archive",
  "policy_file": "/PRIVATE/export-policy.json"
}
```

Database provisioning is operator-only. Use the existing PostgreSQL service, not another queue or
server. For the trial use a separate database in that same service so older chat recovery code
does not encounter a new namespace it cannot inspect. Migrate the optional `pao_export` namespace explicitly as its schema owner; create a
separate restricted runtime role with CONNECT to the database, USAGE on `pao_export`, SELECT on
`pao_export.migrations`, and SELECT/INSERT/UPDATE on `pao_export.jobs`. No DDL, role management,
chat-table access or task-table access is needed by the wire process. Store its connection string
only in the referenced private file. Operator queue/cancel commands must not be exposed by SSH.

```sh
"$OperatorPython" -m pao.export_wire --settings "$OperatorSettings" init
```

Use distinct operator settings referencing the schema-owner connection file for `init` only;
receiver settings must reference the restricted runtime connection file afterward. Migration
does not grant runtime privileges implicitly or take over existing unrelated schema objects.

## Restricted outbound SSH enrollment

Use a dedicated worker key, not the owner's general-purpose administrative SSH key. Pin the
known Orin host key through a trusted route; do not use accept-new, disable host checking or
copy private keys into source. The Windows alias should use IdentitiesOnly and that dedicated key.

On the Orin, an owner-controlled wrapper runs the installed interpreter with `-I` and the fixed
receiver settings in `wire` mode. Keep its environment minimal. The authorized_keys entry must
bind the key to that exact wrapper using `restrict,command="/PRIVATE/fixed-export-wrapper"`.
Ignore SSH_ORIGINAL_COMMAND entirely. The wrapper must not interpolate caller text or permit
init/queue/cancel. No PTY, forwarding, agent forwarding, arbitrary remote shell or public daemon.
One fixed settings/policy file determines the worker identity; JSON cannot override it.

Before ingestion, verify that a shell command and forwarding request cannot escape the forced
command. A dedicated OS account is preferable if other private owner files need stronger isolation.

## First live worker trial: synthetic bytes only

1. Keep Windows `mode=synthetic`, snapshot permission false. Enable the matching expiring private
   policy. This permits only the fixed synthetic adapter for that configuration digest.
2. Queue exactly one job on the Orin with a unique non-personal idempotency key:

   ```sh
   "$OperatorPython" -m pao.export_wire --settings "$OperatorSettings" queue --key supervised-synthetic-1
   ```

3. In the owner's Windows PowerShell terminal, run once (no scheduled task):

   ```powershell
   & $WorkerPython -m pao.export_worker --settings $WorkerSettings
   ```

4. Check `export_archive_verified`, the matching manifest digest/durable receipt and original
   synthetic bytes in the private Orin archive. Run the receiver again and verify the same receipt.
   Worker restarts reconcile pending acknowledgements without re-exporting. Keep all originals.
5. Test a disconnect and controlled receiver/database restart with synthetic data. Confirm no
   duplicate accepted job/event and no replay. Current automated tests cover these boundaries at
   the process/protocol/database level; live SSH and hardware restart evidence is separate.
6. Disable policy after the trial. No general worker daemon or scheduler is installed.

On failure, inspect only the fixed status codes and private operator status:

```sh
"$OperatorPython" -m pao.export_wire --settings "$OperatorSettings" status --job-id JOB_UUID
"$OperatorPython" -m pao.export_wire --settings "$OperatorSettings" cancel --job-id JOB_UUID
```

Expired/uncertain leases are not reclaimed automatically. Do not erase pending state or requeue
just to get past an error. An unresolved pending transfer stops for receipt reconciliation; a new
job needs operator cancellation/review of the old one. No private paths, exception text, mailbox
identities, filenames or contents belong in public issues, CI output or coding-agent context.

## Following supervised Outlook trial (separate gate)

This optional refresh adapter is **not** needed for the owner's existing-folder trial. Do not
run it merely because the existing export is missing a few recent emails.

After synthetic SSH acceptance, the owner selects the exact store privately, switches mode to
`outlook_snapshot`, sets `allow_local_snapshot=true`, and issues a new exact binding/policy for
a one-day Inbox snapshot. Start with a modest, already-downloaded scope. Authentication prompts,
locked desktops, offline Outlook, missing downloads or changes during export fail closed.

The adapter checks current DownloadState for selected local items, compares before/after source
inventory/revisions, checks every completion marker/attachment hash, and then hashes all exported
bytes. Fresh job directories avoid the legacy exporter's permanent skip of completed messages.
No old spool is silently adopted. File names are mapped to portable opaque objects with private
provenance; message/body/attachment originals are retained as bytes.

It does **not** call SendAndReceive or start a Send/Receive group: those can send queued mail.
Launching Outlook can still trigger its existing account rules/automatic-send configuration;
the owner must check that behavior before the trial. The adapter cannot certify server freshness.
Microsoft documents [DownloadState](https://learn.microsoft.com/en-us/office/vba/api/outlook.mailitem.downloadstate)
as per-item local state, and [SyncEnd](https://learn.microsoft.com/en-us/office/vba/api/outlook.syncobject.syncend)
for a specified Send/Receive group, not a global server-freshness certificate.

Accepted archives explicitly say `local_snapshot_only`, including empty snapshots. They do not
mean no new server mail, completed ingestion, RAG availability or a finished responsibility.
Automated synchronization, broad backfill, changed-mail incremental cursors/deduplication,
indexing and Telegram document delivery remain later increments.

## Limits and rollback

- 32 MiB decoded batch ceiling; oversized scopes fail, never silently drop files. No chunked large
  mailbox transfer yet. Export process timeout is 30 minutes; overall job deadline at most one hour.
- Worker samples spool quotas while running; that is not a hard disk quota. Supervision and adequate
  free space are required. Unattended execution needs a capped spool/retention policy first.
- One worker/profile job at a time; 90-second leases renewed during application execution. Expiry,
  cancellation or policy mismatch prevents acceptance. No automatic export retries or cloud fallback.
- Files publish before DB receipt commit. A crash can leave private orphan staging/published files;
  exact digest retry can reconcile a published batch. Do not delete an orphan without inspection.
- Recovery backup/restore now fingerprints the optional export job schema. PostgreSQL backup does
  **not** back up archive bytes: archive filesystem backup/restore must be validated separately
  before relying on private ingestion. The first trial is disposable synthetic data only.
- Rollback: disable the policy, cancel queued/leased jobs, remove/disable the dedicated SSH key,
  and stop invoking the worker. Preserve DB receipts/spools/archives. Existing chat is unaffected.
