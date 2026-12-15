# Reviewed bot context rollout — 2026-12-15

Owner explicitly authorized deploying the context expansion after reviewing the measured proposal.
Application source `a19069296f32b22b51892186666c7696644bc763` from merged PR #39 had completed
current-head CI/Codex review. It was built separately on the actual ARM64 Orin; the full disposable
PostgreSQL17 tools suite passed274 tests with one Windows-only skip. No production credentials
were mounted in the build/test containers. The disposable validation database was removed.

## Applied private settings

- One resident32768-token Bolt configuration, shared across profiles.
- Interactive16384/document32768 logical selection budgets, output capacity up to2048.
- Interactive history fetch64 complete prior turns, then conservative budget trimming/deduplication.
- Interactive90s/document180s request limits; chat shutdown grace150s covers the125s bounded join.
- Telegram3500-character reply boundary retained. Token capacity does not authorize oversized or
  multi-message delivery. No stored original messages or database schema were modified.

These are capacity/budget settings, not a claim of exact tokenization. The conservative UTF8-byte
estimator described in the [measured report](bolt-context-expansion.md) still applies. Full long
document prompts are not promised interactive-fast performance.

## Executed checks

The prior chat was idle before a graceful stop. Existing confirmed history/send counters were
fingerprinted privately and compared after startup; they matched. No message bodies/owner IDs or
credentials were printed. Only deterministic application code consumed the existing token.

An isolated non-root read-only candidate process sent one synthetic fixture containing17 messages
and10,425 characters, exceeding the former12-message/8000-character bounds. It retained every turn,
returned the exact expected short marker, and Ollama reported one actual32768 resident instance.
This synthetic probe did not send any Telegram message or contain private data.

Chat was recreated as `pao-chat:a190692`, preserving its existing mounts, non-root UID, read-only
root, resource limits, no capabilities and unless-stopped restart policy. Effective settings inside
the running container matched the proposal; restart count was zero after startup. A fresh owner
Telegram reply confirmation remains distinct from these configuration/synthetic checks.

No model weights, Ollama service defaults/KV quantization, corpus pipeline, tool permissions,
approvals, cloud fallback, phone authentication or reporting-site access were changed by rollout.

## Rollback

Prior `pao-chat:c98c54f` image and private settings/environment/override copies are retained outside
source. Restore the three matching private configuration files and old image as one operation;
the old parser does not accept the inference table. No database rollback or message replay is
required. Do not publish private backup contents or automatically retry uncertain deliveries.
