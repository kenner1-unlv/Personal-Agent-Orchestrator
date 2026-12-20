# Filebot bridge candidate

[Issue65](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/65) /
[feature014](../specs/014-weekly-filebot/tasks.md). This is the first bridge slice, **not a working
weekly export workflow**. No schema, credentials, restricted SSH key, service or schedule has been
installed by this change. Existing Telegram, Outlook intake and inference remain unchanged.

## Implemented boundary

Orin stores immutable receipt-bound source references and a durable handoff. The Windows bridge
polls through a dedicated restricted SSH key, discovers VS Code's authenticated local AHP socket
and targets only the reviewed existing Filing session. Endpoint tokens stay inside application
memory. No public listener, model-selected command, alternate session, tool approval or arbitrary
resource/file server exists. Windows does not own the workflow schedule or database.

Before sending, Orin commits dispatch_started. The host's exact turn/channel/client echo establishes
acceptance. Completed run-scoped JSON is validated again on Orin and stored awaiting owner review.
An identical result replay is idempotent; a changed result conflicts. Lost acknowledgment permits
only exact-turn reconciliation; absent bounded history leaves uncertainty, never automatic resend.
Busy chats, queued work, an owner draft or disabled configuration remain pending.

Intake sealing enforces the bridge's 60,000-byte compact source-packet budget before creating a
handoff. An oversized intake commits a terminal incomplete outcome, preserves archived evidence
and does not block the next run. It is not silently truncated or automatically retried/split.
Fully covered collections with no admitted originals end as no_new_documents when every source
reports no change; otherwise they end incomplete with source failures preserved. Neither case
creates a handoff or model call. Missing source coverage still prevents premature finalization.
The optional initial schema is still undeployed; pre-release schema/checksum changes must not be
silently applied over any independently provisioned older schema.

For an expired collection, the operator must first stop/verify the collector is no longer running,
then use `python -m pao.filebot_admin --settings PRIVATE_SETTINGS expire-collection --run-id RUN_ID`.
Only expired collecting runs can transition to incomplete; receipts remain and the fence advances.
This command never replays exports or changes uncertain/dispatched handoffs. It is not exposed on
the worker wire. Website source IDs cannot reuse the reserved outlook identity.

Schedule enabled is rejected by the policy contract; no timer or enable operation is provided.
Collection/outbox records are not a replacement Filebot source/upload ledger or reporting outbox.
Summary ledger/dedup assertions remain agent reports, not independently proven acceptance.

## Private settings and installation after review

All settings, DSNs, SSH identities/known-hosts, browser state and operational payloads must remain
outside all source checkouts. Linux files require owner-only permissions. Windows private settings
and SSH material require reviewed owner/SYSTEM/Administrators-only ACLs at installation; the Node
file reader checks type/path/size but does **not** certify Windows ACLs. Do not log wire stdout.
Use canonical absolute settings paths; symlinks/junctions/8.3 path aliases are not accepted as
substitutes. CI fixtures resolve the runner's temporary-directory alias before testing contents.

Website provisioning is a separate upcoming step, not implemented by the bridge settings reader.
The owner may provision secrets directly through an SSH terminal without exposing them to chat or
shell history. Use separate owner-only secret files and dedicated private browser profiles on Orin;
only deterministic application code consumes authentication material. Keep explicit site/report
allowlists independent of credentials. Reuse persistent sessions and approved normal sign-in or
refresh using saved credentials automatically. Only actual MFA/CAPTCHA or rejected credentials
require owner intervention. Do not copy authenticated browser state into Git, prompts or diagnostics.
SSH encrypts transport; local file permissions are access controls, not encryption at rest.

PR66 targets the existing conversational-evidence feature branch, not main. Merging this slice
does not merge its upstream feature PRs, install it, or establish weekly workflow acceptance.

Orin settings keys: database_url_file, policy_file, dispatch_enabled (**false** initially).
Windows settings keys: code_executable, ssh_executable, ssh_alias, session_uri, policy_sha256,
worker_binding, dispatch_enabled (**false** initially). The operator pins executables, exact existing
session and policy/binding; worker requests cannot change them. No private sample settings in Git.

Owner's subsequent [job-scoped contract](job-scoped-filebot.md) supports session_uri=null plus an
enrolled agent_bootstrap on Windows and agent_profile instead of fixed session_uri in the Orin
policy. Legacy enrollment remains compatible. Do not mix both target modes. A role alone cannot
certify host permissions or enable account adapters.

After approval, operator initializes the optional schema explicitly:
`python -m pao.filebot_admin --settings PRIVATE_SETTINGS init`.
The dedicated key's forced command is pinned to the reviewed Python environment and
`python -m pao.filebot_wire --settings PRIVATE_SETTINGS`. Use OpenSSH restrict/no forwarding/no PTY
and a dedicated alias/key, not the general operator SSH identity. Wire has only pending/begin/ack/
summary; it cannot migrate, queue, browse files, edit policy or activate scheduling.

Manual Windows worker: `node bridge/worker.mjs --settings PRIVATE_WINDOWS_SETTINGS`.
It makes one bounded attempt; it is not an unattended installer/scheduler. Both trusted sides must
explicitly allow dispatch. Leave both false until the remaining deployment gates below pass.

## Evidence and remaining gates

### Verified-source resolver candidate

[Resolver](../pao/filebot_sources.py) is an application-only read-only primitive, not a model
filesystem tool. It resolves one message from the current final-ready incremental snapshot and
independently checks persisted batch receipt, exact manifest/request/group/object membership,
file hashes and complete marker/attachment links under current authorization. It has a15-second,
1024-object/64MiB bound and returns opaque references with private application-only paths. Unknown
source dates remain unknown. Exceptions redact filesystem/parser details.

Baseline archives without incremental batch receipts are explicitly unsupported, not silently
accepted. No source bytes are put into the handoff or coding model, and no new wire operation,
Filebot tool, execution permission or live deployment is added by this primitive. Six synthetic
PostgreSQL regressions cover pending/ready intake, tampering, revoked scope, stale snapshots,
forged membership and private-error behavior. Existing Filing repository instructions require
ledger/outbox reuse; they are not proof of an independently enforced read-only host/tool policy.
Actual source access and permission enforcement remain deployment gates.

Read-only native discovery verified the existing target/default chat and AHP1.0.0 with no turn sent.
Synthetic SDK tests use authenticated local sockets on Windows/Linux, host acceptance and a
run-bound summary. PostgreSQL tests use explicitly disposable databases; no real corpus is tested.

Local evidence: full sequential Linux/disposable PG+vector run1224 passed/1 platform skip;
all31 new Python cases passed. Node on Windows17 passed/1 POSIX permissions skip; CI exercises
the native socket protocol on both Windows and Linux. Ruff/format and Gitleaks scans pass.
Initial simultaneous suites shared a disposable cluster and invalidated existing global database
topology assertions; the full sequential Linux rerun passed without test changes/suppressions.

Before a real handoff: implement the final-ready incremental receipt/original resolver and reviewed
read-only source access; verify actual restrictive Filing tools/approval policy. **A prompt is not
an execution permission gate.** Filebot must reuse its existing ledger and cannot send/post/upload
without owner review. The bridge never approves a tool request, but it does not replace the existing
agent host's permission enforcement. Deployment is blocked until that enforcement is verified.

Then complete a new pinned AllMail/profile/readiness/export capability, the four Park Street and
two DISTILL x5 official exports with private Orin authentication, reviewed installation, and one
supervised complete export/transfer/handoff/summary/restart validation. Source auth/MFA/incomplete
states cannot be called successful intake. Weekly day/time and DST/catch-up behavior remain unset.
