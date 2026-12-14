# Telegram conversation slice — local implementation and private provisioning

Status: implemented locally with synthetic/mocked tests; **not deployed or connected to Telegram**.
Issue [#27](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/27) stays open pending
reviewed deployment, recovery gates and a real owner-only exchange. No token was requested in chat.

## What is implemented

- Strict numeric owner user ID AND private chat ID validation before storing bodies or inference.
- Existing inference-protocol adapter for loopback Bolt, bounded context/output/concurrency, no
  tools/cloud fallback, no redirects or environment proxies, fixed safe error codes.
- Isolated versioned `pao_chat` PostgreSQL schema with immutable migration checksum, owner binding,
  transactional receipt/cursor, duplicate suppression, persisted pause and outbox states.
- Single-poller session lock; bounded model retry after interrupted processing; uncertain sends
  never automatically replay. Only explicit bounded Telegram 429 retry-after permits resend.
- Model completion is fenced by the claimed attempt number, including after leader loss/recovery.
  Later chat generation waits until preceding replies resolve, so follow-ups retain delivered
  conversation context. Uncertain delivery requires operator reconciliation before subsequent chat
  generation; /status and /pause receipt remain available. /resume does not resolve an uncertain send.
- Commands /start, /status, /pause and /resume, interpreted deterministically. Polling remains
  separate from generation so commands can stop queued work while inference is running. An
  in-flight send cannot be undone. Paused in-flight model output is discarded, not delivered later.
- One-time pairing proves control of the operator SSH session and the chosen Telegram account.
  It records IDs in an external file without printing them. Phone numbers are neither used nor stored.

The chat namespace is a narrow versioned migration, **not completion of T008**: legacy task-schema
adoption, generalized migrations, backup/restore drills and production roles are still outstanding.
The code must not be presented as a fully recovered or production-hardened assistant.

## Safe phone-side setup now

1. Use Telegram's official @BotFather to create a bot with `/newbot`.
2. Keep the resulting token private. Do not send it to this chat, a GitHub issue, source file,
   screenshot or command-line argument.
3. Open your new bot's private chat and tap Start. Numeric IDs will be established by pairing,
   not by supplying a phone number or using a third-party identity bot.

The external `~/.config/pao/secrets` directory on the Orin was created mode 700. After entering
an SSH shell with `ssh pao-orin`, the owner can store the token without terminal echo/history:

```bash
umask 077
read -r -s -p 'Bot token (hidden): ' PAO_TELEGRAM_TOKEN
printf '\n'
printf '%s' "$PAO_TELEGRAM_TOKEN" > ~/.config/pao/secrets/telegram-token
unset PAO_TELEGRAM_TOKEN
chmod 600 ~/.config/pao/secrets/telegram-token
```

Enter/paste the token only at the hidden prompt. These commands do not transmit it to an LLM.
The secret file must remain owner-readable only and outside every source checkout. No token is
read merely to report setup status; future code reads it deterministically when making Bot API calls.

## Reviewed rollout sequence (not performed yet)

1. Finish the required schema/recovery work and provision a private PostgreSQL runtime database.
   Development integration tests use a completely disposable database, never operational data.
2. Review/merge source through required CI and current-head Codex review; install the reviewed
   revision on the Orin in a supported Python >=3.11 environment (host compatibility still to verify).
3. Create an owner-only TOML settings file outside source, using these **path-only placeholders**:

```toml
token_file = "/absolute/private/path/telegram-token"
database_url_file = "/absolute/private/path/database-url"
owner_file = "/absolute/private/path/telegram-owner.json"
base_url = "http://127.0.0.1:11434"
model = "nemotron-3.5-bolt:e4b-q4_K_M"
```

All three private files/settings must be outside source, non-symlink files, owner-owned and mode
600 or stricter on Linux. The database URL itself is read from the private file, never CLI arguments.
An allowlist file does not exist until pairing succeeds; do not invent one from contact information.

4. Run `python -m pao.chat_runner --settings /absolute/private/settings.toml --pair`. The SSH
   session displays a random short-lived code. Send it in the bot's **private** Telegram chat.
   Pairing stores numeric IDs locally, refuses re-enrollment, and grants no tool permissions.
5. Run the explicit `--install-chat-schema` operation against the intended runtime database.
   It refuses a conflicting owner/checksum or unknown chat schema; it does not adopt legacy tasks.
6. Run `--run`, first interactively with safe diagnostics. Verify unauthorized-account rejection,
   one owner message/reply, /status, /pause and /resume, then supervised restart without duplicate
   replies. Service activation needs a separate verified deployment step, not an assumption.

The CLI options above are separate mutually exclusive actions. No bot action runs automatically
on import or without an explicit action flag.

## Current limitations

No attachments, action approvals, desktop/email operations, public web UI, inbound webhook,
operator remote shell, automatic production migration, live-data backup or indefinite retry loop.
Reply length is capped rather than split; oversized/truncated model output becomes an explicit
failure reply. History is bounded; a full durable-memory retrieval layer is not implemented.
HTTP timeouts are inactivity bounds plus a response deadline check between chunks, not instantaneous
cancellation of an in-flight socket read. /pause does not require a model response to take effect.

Repository tests use mocked Bot API traffic. Real token validity, Telegram connectivity and actual
account pairing are not established by those tests. The owner has chosen Telegram as the transport;
no web UI is required before implementing this slice.
