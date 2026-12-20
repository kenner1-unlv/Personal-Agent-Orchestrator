# Fresh read-only Filebot review

[Issue76](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/76) is the next
execution-loop slice after the owner-confirmed ingestion notification in issue74/PR75.
This is not Trello filing, website access, inventory posting or hourly activation.

## Explicit transport and authority

The existing AHP transport is unchanged. A trusted private AgentProfile can explicitly select
`codex_exec`; its `pao-codex-exec:/...` URI is a logical job identity, NOT a guessed AHP session.
There is no fallback between transports. Old profiles/handoffs omit default/empty new fields so
their serialization and hashes stay compatible. The native host's generic tool rules are not
assumed to constrain Codex; role text and custom-agent tools frontmatter are not authority.

The new [worker](../pao/filebot_exec.py) pins CLI0.162.1/executable bytes, requires existing
ChatGPT subscription authentication, ignores user config and project instruction files, disables
command, app/plugin/web/subagent/image/skill-discovery tools, verifies feature metadata, and
explicitly disables every enrolled MCP transport. A changed MCP name/type stops admission.
Empty MCP maps do not remove inherited servers; disabled entries use complete inert transports
because the pinned parser rejects enabled=false without a transport. No transport credentials,
environment entries or URLs from that discovery are logged or passed to the model.

The process receives a bounded JSON packet, not an export-folder/ledger path. It uses the
read-only sandbox, never-approve policy, no shared daemon or session persistence, no hooks or
project documents, and an allowlisted OS environment excluding service/API secrets. These
settings are explicit, not a claim that readonly mode alone prevents all file reads. The worker
does not rely on disabling unified_exec: current CLI ignores that user opt-out. Source references
cannot pick an executable, argv, path, provider, permission rule, recipient or another job.

Configuration behavior is based on the installed CLI's help/features/config parser and official
[Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference) and
[VS Code approval boundaries](https://code.visualstudio.com/docs/agents/run/approvals).

## Verified input and existing ledger

[Material preparation](../pao/filebot_material.py) resolves final-ready incremental receipts,
archive manifests and original hashes under current authorization. Body bytes and completion
metadata are independently hashed while read; the source resolver rechecks after capture.
At most two selected messages per preparation and four documents per contract; body prefixes
are limited to12000bytes, marked truncated, and decoded strictly without splitting UTF-8. The
whole model input is capped at64000bytes. Unsupported baseline-only sources, stale/revoked
grants, changed originals, empty/invalid bodies and common credential-assignment markers stop
the job. This marker check is conservative, not comprehensive DLP or authority to disclose
arbitrary files. Source sender/subject/received dates come only from verified completion bytes.
Attachments remain independently tied originals; their contents are not inferred or parsed here.
Known material/scope/budget validation finishes before reserving a collection slot, so a rejected
email does not block a later valid review. Notifications preserve structured proposed deadlines
in America/Los_Angeles time; source dates and unapproved deadlines remain distinct.

The [ledger adapter](../pao/filebot_ledger.py) reads the established bySha256/remote-observation
ledger, projects only matching boolean observations and preserves its bytes. It does not copy
or replace the ledger, invoke historical finalizers, export its private records, or treat a
recorded upload as current remote verification. The application records the ledger snapshot
digest independently of model assertions. Read-only review skips no filing operations, so the
structured result's duplicates_skipped must be0.

## Dispatch, recovery and result

Orin is authoritative. Creation/configuration-ready and dispatch fences commit before native
process startup. For CLI transport, ready means a staged packet/configuration, not an observed
AHP session or completed model task. One worker lock, one process,30..300s budget,2MiB event
quota and128000-byte result quota. A prior local job directory or uncertain Orin state stops
respawn. No resume, alternate session or blind retry; retain private journals for reconciliation.

The worker requires one native thread/turn lifecycle and exact agreement between its final
message and output file. Tool/activity events, failed/partial turns, invented/cross-run source
refs, wrong dates and unauthorized action flags are rejected. Acceptance requires native events,
not just generated JSON. Orin stores a source/date-bound draft, not completed filing. The
[relay](../pao/filebot_review.py) revalidates current sources, requires application-recorded
ledger evidence, and reserves one concise notification in the existing owner Telegram queue.
No second outbox/schema or bot restart. Historical proofs stay private; no hash-heavy phone footer.
Existing Telegram `/sources` serves RAG chat answers, not Filebot drafts in this slice. Filebot
source proofs are retained per run for owner/operator review; no new source-command UI is claimed.

Owner CLI: `python -m pao.filebot_review --settings PRIVATE_SERVER_SETTINGS prepare --notice-id
OPAQUE_NOTICE --message-id OPAQUE_MESSAGE`; Windows one-shot: `python -m pao.filebot_exec
--settings PRIVATE_WORKER_SETTINGS`; then the owner relay's `notify --run-id OPAQUE_RUN
--chat-settings PRIVATE_CHAT_SETTINGS`. Private settings remain outside Git, owner-only, with
dedicated restricted SSH enrollment. Execute/dispatch defaults are off until reviewed enrollment.

## Acceptance gates

Synthetic fixtures and real disposable PostgreSQL test source/ledger projections, event fencing,
cross-run/authorization rejection and draft relay. A native synthetic job must pass before any
business packet. The optional [native fixture preparer](../scripts/prepare_filebot_native_trial.py)
refuses non-test database names, existing runtime roots and non-synthetic profiles; it creates
only fixed synthetic messages and never invokes inference or sends Telegram. Synthetic notices
are clearly labeled and must not be described as actual Outlook export or business processing.
Then supervised eligible archived-source review can establish useful real draft behavior, with
owner receipt confirmation. GitHub CI/Codex/main merge precedes installation. Hourly scheduling,
full automatic intake/receipt retirement and write permissions remain separate unfinished gates.
