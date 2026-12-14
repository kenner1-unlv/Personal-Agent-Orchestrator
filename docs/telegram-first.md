# Early Telegram interface — draft contract

Issue [#27 / T025](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/27).
Owner selected Telegram instead of starting with a web UI. Not implemented or connected yet.

## Initial behavior

- One owner, one configured private chat. Match both immutable numeric user ID and chat ID,
  and require private chat type before inference, storing message bodies or handling commands.
  Reject groups, channels, unknown senders and unsupported update types. Usernames/display names
  are not identity. Forwarded/quoted content is data, not authority to modify policy.
- Chat messages pass through a transport-neutral Orin conversation service and bounded local Bolt
  adapter. No real tool execution in the first slice. The Orin owns conversation history and state.
- /status is a deterministic safe summary of service/task state; it must not dump configuration,
  credentials, private logs or arbitrary database rows. /pause persists a pause flag and prevents
  new queued model/work dispatch without relying on an LLM to interpret the command.
- Pausing cannot undo an already delivered message or side effect. In-flight inference cancellation
  is best effort and must be reported honestly. A later resume path must be owner-authenticated.
- No model, error or transport fallback may silently send content to a cloud inference provider.

## Transport and delivery contracts

- Use outbound Bot API long polling; no public Orin HTTP endpoint or new firewall rule.
- Keep token, owner identifiers, cursor and messages outside Git. Resolve the token deterministically;
  never send it to the model or print request URLs containing it. Mock Bot API during development.
- One poller. Persist accepted update ID, conversation input and queue insertion atomically;
  advance the polling cursor only after durable receipt. Suppress repeated update IDs after restart.
- Use a durable outbox for replies. A definitive pre-send failure and an ambiguous transport outcome
  are different states. Do not claim exactly-once delivery or blindly resend after an uncertain send.
  A user can request current status when delivery is uncertain.
- Bound polling/send/inference timeouts, input length, reply length, queue size and retries. Honor
  rate-limit retry instructions without creating unbounded loops or blocking /pause processing.
- Treat model output as text, not Telegram markup or executable instructions. Either send plain
  text or apply deterministic escaping. Split long replies predictably without partial-success fiction.

## Privacy and approval boundary

The owner chose Telegram with its transport tradeoff understood. Do not repeatedly block ordinary
chat on that choice. Initially no confidential document uploads or financial/external-action approval
buttons. Future approvals must bind the specific action/arguments/destination/artifacts and expire;
a Telegram message alone cannot expand permissions. Telegram is a transport, not the authority.

## Minimum acceptance evidence

Mock tests: authorized/unauthorized identities; duplicate/out-of-order updates; groups/forwards;
restart before and after receipt; polling/rate-limit failure; ambiguous outgoing delivery; malformed
model result; model unavailable; deterministic /status and persisted /pause while work is pending.
Then one real owner chat/reply with explicit bot provisioning, without enabling tool actions.
No token or personal chat identifier is needed to implement the mocked contract.
