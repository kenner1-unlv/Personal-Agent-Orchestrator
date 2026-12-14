# Live Telegram acceptance — 2026-12-14

## Verified deployment

PAO's initial conversation slice runs on the Orin in a non-root, read-only container. PostgreSQL
17 stores its durable state on private external SSD storage. Native Ollama 0.40.22 serves local
Bolt E4B; Telegram is the messaging transport, not the inference provider or state authority.

Reviewed deployment source is `c98c54f550abd0a6079480ea341ab1ffb5849229` (including merged
PRs #28/#29/#30/#32). Required CI, recovery, secret scanning and current-head Codex reviews passed.
The recovery deployment tree passed 99 tests on the actual ARM64 Orin; the later diagnostics tree
passed 101 tools-container tests and hosted platform CI. Do not conflate these separate test runs.

The owner provisioned and paired the bot privately. Operator output never included the token,
numeric owner identifiers or private message bodies. Only deterministic application code consumed
the token. Runtime config, token, connection and paired-owner mounts are all read-only. The chat
container has no capabilities, a read-only root, a 512 MiB memory limit and two-CPU limit.

## Actual owner exchange and incident reconciliation

- Real owner /status, /pause and /resume commands were accepted and their replies acknowledged.
- The local model generated a first chat reply, but the original send had no delivery confirmation;
  a later turn waited behind it. Original code did not retain the error category, so the historical
  cause is unknown. No network-cause claim or automatic replay is justified by that state.
- The owner explicitly reported receiving no greeting. The operator recorded that observation
  privately and retried only the one saved reply once with a conditional single-row check.
  It was not regenerated. Telegram acknowledged that retry; the queued follow-up then completed.
- The owner confirmed both replies on the phone and reported fast responses. Subsequent safe
  counters showed four delivered chat turns, zero pending/uncertain deliveries, and no duplicate
  delivery receipts. No raw chat content was read into operator/model output.
- The reviewed diagnostics now retain only allowlisted failure codes. /status distinguishes total
  uncertain sends from an uncertain-chat barrier and reports blocked accurately without enabling
  automatic resends. Future uncertain outcomes still require appropriate reconciliation.

## Restart and startup verification

During a quiet window, private metadata fingerprints of confirmed inbox rows were recorded.
Chat was stopped, PostgreSQL restarted, and chat started again. The retained confirmed-row
fingerprint, history and send counters matched afterward. Legitimate later updates are outside
that fixed pre-restart snapshot; they were not mislabeled as duplicate delivery.

Only after live owner/control and retained-state checks passed was the reviewed service restart
override applied. Chat and database are both running with `unless-stopped` restart policy; Docker
startup is enabled. Native model service remains enabled. This was controlled container restart
testing, **not** an actual whole-host reboot/power-loss test or exactly-once network guarantee.

Private operator wrapper `/data/pao/bin/pao-compose` consistently selects the reviewed Compose
definitions and private mount/resource override. Commands such as `pao-compose ps`, `restart chat`
or `stop chat` are operator-only; this wrapper and Docker control are not exposed to the model.
Never print secret files or full credential-bearing diagnostics while operating it.

## Acceptance and limits

Issue #9's database recovery prerequisite and #27's first owner-only Telegram slice are complete.
Full scheduler/responsibilities, the general authenticated API, tool registry, action-bound approvals,
document/email workflows and wider provider evaluation remain separate work. No tool execution,
payments, desktop/ROS/coding worker activation or cloud inference fallback was enabled.
Backups remain private/database-only; off-device, roles/ACL and original-file recovery are not
claimed by the completed database drill. No scheduled retention/deletion job was created.
