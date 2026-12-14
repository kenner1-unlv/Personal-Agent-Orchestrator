# Recovery and Telegram deployment gates

## Implemented recovery boundary

Issue #9 now has a versioned task baseline, immutable migration descriptors/checksums, explicit
legacy adoption with column/type/default/constraint and task/event validation, serialized/stale-plan
checks, and a runtime schema-write gate. A requested migration batch is atomic; prior committed
versions are retained on failure. Runtime reads/writes do not silently migrate or adopt a database.

Backups use custom-format `pg_dump`, a shared schema lock acquired before opening a repeatable-read
snapshot, an exported snapshot shared with the dump, SHA-256/size/catalog checks and owner-only
atomic manifest publication. The manifest describes a **candidate**, not a proven recovery.

Restore is supported only into a newly provisioned disposable database with a name, database OID
and random in-database guard checked before use. Live/nonempty/foreign targets and malformed,
corrupt, symlinked or out-of-root artifacts are rejected. Restored table contents, schema ledgers,
task UUIDs/evidence and event histories must match snapshot fingerprints. A fresh-process repeated
completed request must preserve idempotency. There is no restore-over-live command or automatic
fallback. Operator output contains safe codes/counts only; credentials use private files, not argv.

The backup is database-only, without roles, ACLs, documents, browser state or arbitrary runtime
files. Reapply reviewed role grants on an eventual real restore. SSD-local candidates are not
off-device loss protection. Encryption/off-device retention remains a separate operational decision.
No deletion schedule, production replacement or whole-device recovery guarantee is implied.

## Testing and required review

`tests/test_recovery.py` covers fresh/idempotent/legacy migrations, invalid adoption, checksum/ahead
write rejection, rollback, cancellation and bounded/concurrent locks; real dump/restore, corruption,
manifest/path/symlink and nonempty-target rejection, fingerprints beyond row counts, new-process
idempotency, subprocess failures/timeouts, snapshot-after-lock ordering, and runtime-role restrictions.

Ordinary platform jobs skip the pg_dump-specific fixtures explicitly. The dedicated container job
sets `PAO_REQUIRE_RECOVERY=1`, installs matching PostgreSQL 17 tools and must run the whole suite
with **no skipped recovery tests**. Hosted tests and current-head Codex review must pass before
the candidate source is used for the actual deployment. Real ARM64/Orin validation is recorded
separately from generic hosted runner evidence.

## Deployment shape

- Native, enabled Ollama/Bolt remains loopback-only and is not rebuilt in the application image.
- [Dockerfile](../Dockerfile) supplies a Python 3.11 application and PostgreSQL 17 client tools.
  Frozen uv dependencies and a source-revision image label make the selected build inspectable.
- [Compose](../compose.yaml) starts PostgreSQL on loopback port 15432 with a durable external
  `/data/pao/postgres` directory. Secret files, not password literals, configure authentication.
- The chat service is profile-gated, non-root, read-only apart from its private owner-state mount
  and temporary directory, without capabilities or public inbound ports. Only runtime DB credentials
  and the Telegram token are mounted into it; operator credentials are not mounted into chat.
- Restart is initially disabled for supervised validation. Apply
  [service override](../compose.service.yaml) only after the authorized live/restart checks succeed.
- Native private Python 3.11.16 was installed for operator/pairing use, leaving Ubuntu Python 3.10
  unchanged. The container has its separately versioned supported Python 3.11 runtime.

## Ordered operator procedure

1. Confirm token/owner/settings metadata without printing their contents. Pairing is user-interactive;
   no operator/model tool reads the token or actual owner identifiers into conversation output.
2. Create fresh external password/connection files deterministically without stdout or shell tracing.
   Do not overwrite existing files or take over an existing PAO database/role.
3. Start only Compose's database. Provision separate `pao_deployer` and `pao_bot` roles using
   `pao.deploy_admin`; the bot has no schema/role/database creation privileges.
4. On the reviewed revision, migrate the new task baseline using operator credentials. After pairing,
   install chat schema with the paired owner file and operator credentials, then apply restricted grants.
5. Run a synthetic recovery drill in independent disposable source/target databases on the Orin.
   Preserve a candidate backup of the actual initialized database, without claiming it is off-device.
6. Run supervised owner-only Telegram validation with tool execution and cloud fallback disabled.
   Print/send only agreed minimal status text; do not inspect private message bodies in agent output.
   Verify pause/resume, retained state and restart without duplicated replies before service activation.

The CLI entry points are `python -m pao.deploy_admin` and `python -m pao.recovery_cli`. Both take
private connection-file paths and emit fixed safe results; neither consumes the Telegram token.
`pao.chat_runner` alone reads the token when pairing or chatting. Never put it in Docker env, build
args, command arguments, source, issue/PR text, logs or model messages.
