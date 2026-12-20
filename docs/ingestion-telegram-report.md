# Verified ingestion status to Telegram

First execution-loop slice: [issue74](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/74),
part of [issue65](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/65).

Run the existing bounded exported-folder intake worker, retaining its private final notice ID.
After a terminal receipt, the owner-only `pao.ingestion_report` CLI reopens that exact notice from
Orin PostgreSQL, revalidates current grant/scope and checkpoint, then renders fixed aggregate text.
No source names, body text, sender IDs, private URLs or model-generated claims enter the report.
Pending, stale or revoked receipts fail closed. Missing/incomplete/unreadable content never says
all caught up. Canonical per-message decode/read-truncation warnings are checked across the entire
current checkpoint, including reused unchanged messages; missing counters in a no-change receipt
do not erase older warnings. Successful intake is not filing, mailbox freshness, PDF understanding or current RAG
promotion; the message explicitly states that distinction. Originals are not moved or deleted.

Reports reuse the existing paired-owner `pao_chat.inbox` control-notification queue. A deterministic
negative update ID reserves a namespace separate from positive Telegram updates; conflicting key/
content is rejected, not overwritten. An existing sent/sending/uncertain row never resets ready.
No schema migration, second report outbox, inference, Telegram token access by the reporter or
new bot service is required. The existing sender's durable attempt fence and bounded 429 handling
remain authoritative. Reports are not conversation evidence and do not enter chat history.
Admission refuses while paused; once queued these are ordinary control notifications, like status
replies, not model work. Rechecking an identical receipt does not create another notification.

The CLI takes private `--intake-settings`, existing TOML `--chat-settings`, and opaque `--notice-id`.
Without `--enqueue`, it only validates a preview and emits a fixed status code, not report content.
With `--enqueue`, it records the single owner-authorized notification. It prints neither credentials
nor source data. Queued is NOT sent; observe the existing queue's sent/message-ID state separately,
then confirm actual phone receipt with the owner. Never resend an uncertain test automatically.

Synthetic unit and disposable PostgreSQL tests must pass before current-head CI/Codex review,
merge into main, and reviewed installation. One supervised existing-folder check and one owner
Telegram test follow. No hourly schedule, Filebot permission expansion, Trello action, external
reply or inventory upload is enabled by this slice.
