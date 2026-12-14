# Paired Telegram deployment checkpoint — 2026-12-14

## Completed and verified

- PR #28 provides owner-only chat, typed local provider, fencing and delivery ordering.
- Reviewed recovery PR #29 and non-root image correction #30 are merged. Installed source/image
  revision is `0d64bd6d6da696766f4c4f8cddf89e47da3632f9`, with its source label checked.
- Hosted required checks, including enforced PostgreSQL-17 recovery and clean current-head Codex
  reviews, passed. The actual ARM64 Orin passed the complete 99-test tools suite with no skips.
- Python 3.11.18 runs inside the application container; private native operator Python 3.11.16
  remains installed separately. Ubuntu's system Python was not replaced.
- PostgreSQL 17 is private/loopback-only, with durable external SSD data. Operator and runtime
  roles are separate; the runtime role cannot create schema, alter migration records or owner IDs.
- Task and chat schemas are installed using explicit operator actions. Pairing was performed by
  the owner; subsequent inspection checked only file metadata, never actual IDs or token content.
- The actual Orin recovery drill restored six application tables and verified fresh-process
  idempotency. The initialized paired database's own candidate backup also restored successfully
  into a separate guarded disposable target. Backup artifacts remain private and database-only.
- Real Bot API identity validation matched the intended bot internally, and a fixed owner
  connection note was acknowledged. Only deterministic application code consumed the token.
- The chat container runs as the owner UID without capabilities, with a read-only root and
  read-only token/settings/database-connection/paired-owner mounts. Its memory limit is 512 MiB
  and CPU limit two. Native Ollama remains loopback-only with cloud disabled; no tools are exposed.
- A controlled database/chat container restart preserved schemas and counters, and the restricted
  runtime reconnected. No host power-cycle/reboot test or real owner-turn restart proof is claimed.
- Temporary synthetic PostgreSQL validation containers/volumes were removed; public cached
  build images and candidate source checkouts remain available for evidence/rollback.

## Still pending at this checkpoint

The inbox contains zero actual owner test messages. The owner needs to send /status, a short
hello, /pause, /status, /resume and /status from the paired Telegram account. Verify only counters
and safe state metadata in operator output, not private message bodies or identifiers.

The bot is running in supervised mode with restart policy **no**. Automatic chat startup is not
enabled until the live owner/control exchange and retained-conversation restart checks pass.
Issue #9 is completed; #27 remains open for this live acceptance step. Broader provider, scheduler,
tool registry/approval and document workflows remain separate unfinished roadmap work.

## Operator control

Private deployment settings live outside source in `~/.config/pao/deployment.env`; they contain
paths/image selection, not token contents. Compose uses the reviewed source definitions plus
`~/.config/pao/compose.private.yaml` for read-only owner state and resource limits.
Use the private env and override on later Compose operations; do not dump them or secret mounts
into reports. Do not rerun owner pairing or launch a second poller.

After the owner validates live behavior, apply the reviewed `compose.service.yaml` restart
override while retaining the private resource/mount override. Docker startup itself is enabled;
this is not evidence of an actual whole-host reboot test. Preserve the known image and configuration
for rollback. Never remove the database bind mount or the private backups as container cleanup.
