# Standing-scope incremental completed-folder intake

Reviewed connection for [issue #43](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/43),
following [feature 005](../specs/005-folder-check-intake/spec.md). Owner-reported rollout/evidence
below applies to executable `2688e9055064aa0aea3059624b93959b10b78e89`; this follow-up changes
documentation only, with separate fresh-head CI/review required before merge.

## Owner-reported connection acceptance

- That exact executable passed hosted CI/Codex review before separate Windows and ARM64 Orin
  installation. The actual Orin synthetic full suite passed with its Windows-only skip explicit.
- An owner-issued default-disabled exact folder grant was seeded from independently verified
  existing originals/ready index. No baseline originals were recopied. Dedicated fixed-command
  SSH rejected shell and forwarding requests, and checkpoint admission was denied while disabled.
- The owner enabled the scoped standing grant with a bounded expiry. A finite real Windows check
  produced `no_observed_changes`, authenticated notification and no pending attempt. The receiver
  recorded the observation with no new byte batches; catalog/checkpoint/ready index stayed unchanged.
- This is real no-change transport/checkpoint-reuse evidence. New/changed, retry and failed-partial
  behavior was tested with synthetic disposable fixtures, **not** production changes. The real dump
  was not polluted with test messages; changed production acceptance may follow legitimate input.
- Runtime evidence, paths, operational counts, source names and IDs remain outside public source.
  The scoped expiring grant remains enabled for finite future invocations; no watcher, schedule,
  Outlook operation, content-analysis/model call, living-document or reporting-site scope was added.
- The owner knowledge wrapper now selects the accepted folder checkpoint by default, preserving
  its prior wrapper for rollback. Existing corpus originals were retained; chat/provider rollout
  was not changed by this intake feature and the context improvement remains separately tracked.

The remaining sections document the reviewed operator contract, not a command executed by these
documentation changes. Only a future actual changed-file observation can add production delta evidence.

## What one invocation does

1. Authenticate to the Orin's fixed SSH command and obtain its current accepted checkpoint.
2. Inspect the single enrolled completed-export folder, with a bounded scan deadline. No Outlook,
   exporter, watcher, schedule, model or external message transport is invoked.
3. Save a private pending notice before sending it. The notice pins the complete scanned inventory
   with SHA-256; the Orin independently computes changes against its own accepted catalog.
4. Transfer only new/mutated content not already durably accepted. Ordinary intact files go first;
   files above32MiB are singleton batches last, under the conservative64MiB-minus64KiB file ceiling.
5. Verify assigned batch membership, sizes/hashes and immutable publication before durable receipts.
6. Reuse unchanged local lexical revisions/vectors without rereading/retransferring their originals.
   Extract/index changed messages only; verify marker-declared attachments against accepted pointers.
7. Finalize the exact full accepted-catalog ID set and move the Orin checkpoint in the **same**
   PostgreSQL transaction. A failed/partial index cannot become a ready no-match search.
8. Record the authenticated receipt privately, retire only that acknowledged pending attempt, exit.

Missing local files are observations, never archive-deletion permission. The accepted catalog retains
their last verified originals/source pointers. Receipts explicitly report source gaps/incomplete
exports; `no_observed_changes` is not a claim of fresh server email. Attachment blobs remain separate
source-linked artifacts; no extraction/classification/embedding or living-document write is performed.

## Trust and scope

`FolderGrant` is owner-written private configuration, default disabled, with timezone-aware expiry.
It binds grant/version, worker/profile, exact canonical PC source root, configuration digest and
validated inventory/change/catalog/time limits. The SSH forced command determines the enrolled
server configuration; request JSON cannot select settings, database, archive, grant or executable.

The worker `FolderSettings` digest binds source/control roots, SSH alias, identity and local limits.
The notice is untrusted data. The Orin compares its fields with the current trusted grant. Every
fresh authorization checks the persisted scope digest, including after filesystem/index I/O and
immediately before checkpoint commit. Changing a resource limit with an unchanged version still
invalidates pending work. Disabling/expiring the grant prevents new intake; read-only receipt lookup
remains available to reconcile already accepted work from that same enrolled identity.

Changing root/configuration/resource scope requires deliberate reenrollment with a new grant and
verified seed; neither file contents nor local observations can grant or broaden permission.
Auth is application-scoped on top of host-key-verified SSH, not mere network/tailnet reachability.

## Private settings and enrollment

Install a specific reviewed wheel into separate existing operator/worker environments; retain the
current baseline archive and index. Do not update the chat/provider deployment for this feature.
Protect settings/control/keys with owner-only ACLs (mode600/700 on Unix, actual NTFS ACLs on Windows).
Keep all runtime paths outside Git and authenticated data out of source/model/CI output.

Illustrative PC settings (placeholders, not runnable data):

```json
{
  "grant_id": "00000000-0000-4000-8000-000000000001",
  "grant_version": 1,
  "worker_id": "enrolled-desktop",
  "profile_id": "completed-exports",
  "export_source": "C:/PRIVATE/existing-export",
  "control_root": "C:/PRIVATE/worker-control",
  "ssh_alias": "pao-folder-intake",
  "max_scan_seconds": 600,
  "max_batches_per_run": 1024
}
```

`python -I -m pao.intake_worker --settings WORKER_SETTINGS --identity` prints identity/digests only,
not paths/mailbox contents. Construct the matching owner grant privately, using that configuration
digest and the **owner-selected** exact source root (never accepting the notice as authority):

```json
{
  "grant_id": "00000000-0000-4000-8000-000000000001",
  "version": 1,
  "worker_id": "enrolled-desktop",
  "profile_id": "completed-exports",
  "source_root": "C:/PRIVATE/existing-export",
  "configuration_sha256": "REPLACE_WITH_ENROLLMENT_DIGEST",
  "enabled": false,
  "expires_at": "REPLACE_WITH_OWNER_APPROVED_FUTURE_UTC_INSTANT",
  "max_inventory_files": 100000,
  "max_changed_files": 10000,
  "max_changed_bytes": 1073741824,
  "max_notice_seconds": 1800,
  "max_catalog_versions": 200000
}
```

Orin owner/runtime settings each contain exactly `database_url_file`, `archive_root`, `grant_file`.
Use the existing verified archive directory, not another mail-download tree. The owner settings
reference the schema-owner DSN; runtime settings reference a restricted runtime DSN. Secrets are
read only by deterministic application code. No Telegram token is needed or read.

Operator-only initialization and seed (variables refer to private terminal configuration):

```sh
"$OrinPython" -I -m pao.intake_wire --settings "$OwnerSettings" init
"$OrinPython" -I -m pao.intake_wire --settings "$OwnerSettings" seed --corpus-settings "$VerifiedBaselineSettings"
```

Seed independently re-verifies the existing corpus receipts/archive membership/byte hashes and
requires its ready knowledge inventory before cataloging pointers. No baseline bytes are copied.
The seed is idempotent for the same scope/checkpoint and refuses takeover of a different baseline.

Runtime grants: USAGE on `pao_intake`; SELECT on its migrations; SELECT/INSERT/UPDATE on folders
and notices; SELECT/INSERT on snapshots/artifacts/batches. Knowledge reuse/indexing needs USAGE on
`pao_knowledge`, SELECT migrations, SELECT/INSERT documents and SELECT/INSERT/UPDATE inventories.
No DELETE, role administration, DDL, chat data or broad filesystem/worker permissions are needed.
Owner init/seed/cancel commands are not exposed through the wire dispatch.

Bind a dedicated key with `restrict,command="/PRIVATE/fixed-intake-wrapper"`. The fixed wrapper
ignores `SSH_ORIGINAL_COMMAND`, uses the installed interpreter with `-I`, minimal environment and
an OS-level180-second process timeout, and executes only:

```sh
exec /PRIVATE/venv/bin/python -I -m pao.intake_wire --settings /PRIVATE/runtime-settings.json wire
```

Retain `StrictHostKeyChecking=yes`, `IdentitiesOnly=yes`, no PTY/forwarding and the existing trusted
Orin host key. The PC's static remote command string is `pao-intake-wire`; it grants no shell.
Verify shell/forwarding rejection before enabling the matching grant for the initial live check.

## Invoke and observe

After reviewed installation/enrollment, enable only the exact standing grant and run in the owner's
Windows terminal (or an already authorized finite PC caller):

```powershell
& $WorkerPython -I -m pao.intake_worker --settings $WorkerSettings
```

The output contains status/counts/opaque receipt IDs only. No-change checks send no original bytes,
create no new snapshot/index, and acknowledge the existing Orin checkpoint. Changed messages upload
only required bytes; accepted artifacts from an earlier cancelled attempt can be reused by hash.
Each invocation is finite. Hitting the local batch-per-run limit returns `intake_pending`; a later
invocation resumes the same pinned notice. No timer or automatic infinite retry is installed.

The old `pao.folder_check` remains an observation-only producer; its observations still cannot be
interpreted as receipts or permission grants. The new connection is the explicit `intake_worker`.

## Failure and rollback

- Lost acknowledgement: keep pending notice; authenticate `status`, then request only unaccepted
  assigned batches or the existing final receipt. Never advance state from local observation alone.
- Inactive/expired/source-mutated attempt: stop with pending evidence retained. No blind re-export,
  no automatic cancellation. Operator inspects private status and may cancel that exact notice:

  ```sh
  "$OrinPython" -I -m pao.intake_wire --settings "$OwnerSettings" status --notice-id NOTICE_SHA
  "$OrinPython" -I -m pao.intake_wire --settings "$OwnerSettings" cancel --notice-id NOTICE_SHA
  ```

  Only authenticated cancellation retires pending evidence; the next caller may create at most
  three bounded attempts for an identical candidate/checkpoint. Already accepted bytes remain in
  the catalog, so retry does not blindly duplicate originals. Receipt absence alone never discards.
- Corrupt/omitted marker-declared artifacts, source mutation, links/reparse points, path escape,
  invalid plan membership, expiry/revocation and quotas fail closed without a checkpoint advance.
- A crash after publication can leave a private unreferenced directory. Exact retry verifies and
  fsyncs it before acknowledgement; never overwrite conflicting bytes or delete unseen originals.
- Snapshot row reuse copies local database rows/vectors, not files or original revisions. A future
  normalized membership table may reduce metadata duplication; no new service is required now.
- Rollback: disable the grant, stop invoking the finite caller, and disable its dedicated SSH key.
  Preserve receipts, catalog, source files, old ready snapshots and archive bytes. Existing chat
  and provider settings are unaffected. PostgreSQL restore covers catalog/receipt/readiness state;
  it does not replace separate archive filesystem backups or the retained PC originals.

## Deferred deliberately

Deterministic cleanup and content deduplication precede future text passage segmentation. Original
files remain intact; attachments will be first-class, separately indexed sources linked to emails.
Attachment extraction, embedding models/semantic search, content classification, generated answers,
living documents, delegated Codex work and reporting-site writes are separate steps and permissions.
Live acceptance is limited to the owner-reported finite no-change case above. No production delta,
schedule or automatic Outlook refresh is claimed by synthetic changed-file tests or this document.
