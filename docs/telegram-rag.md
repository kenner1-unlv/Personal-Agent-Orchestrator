# Telegram / local Bolt document answers

[Issue56](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/56) /
[feature010](../specs/010-telegram-rag/tasks.md). This is the normal owner chat connection,
not the separate one-shot operator relay in issue54.

## Behavior and authority

The existing single paired-owner Conversation invokes an optional EvidenceProvider. Nontrivial
questions default to read-only retrieval from the one explicitly enrolled current RAG scope.
The current question alone is evidence-query input; previous assistant claims are not facts.
Whole-input greetings may retain ordinary chat. An anchored capability question receives a
deterministic description of enabled read-only retrieval, not a false coverage guarantee.

The reader uses SELECT-only repeatable-read transactions, exact current source/view membership,
integrity checks and original body rehash/range verification. Ranked eight-hit search supplies at
most four whole passages within the existing interactive context/output budget. There is one local
Bolt call, no retry/model-selected search, no hidden context truncation and no cloud. Model output
must match the existing strict status/answer/citation contract. Citations are rendered from the
verified packet, never model-supplied paths. Source binding proves provenance, not general semantic
correctness of every generated assertion; measure model/owner quality separately.

No evidence bypasses inference. Stale/changed/corrupt/unavailable data, revocation, invalid JSON or
invented citation returns fixed failure/missing text, never an uncited model fallback. Latest-sender
ordering and exhaustive collection counts/lists remain unsupported. Attachments are not extracted;
only current indexed email-body text is searchable. Sender SMTP enrichment/backfill is separate.
There is no email sending, filesystem execution, desktop action, new poller or living-document write.

## Trusted configuration

Unconfigured chat remains unchanged. The optional top-level `retrieval_settings_file` points to a
private owner-controlled JSON RetrievalPolicy outside source. Fields: version1, enabled=false by
default, enrolled scope UUID, SELECT-only database credential-file path, read-only original archive
root and paired-owner binding SHA256. Existing token paths remain untouched; token bytes must only
be consumed by deterministic application transport code.

Policy parsing and hashing use the same read. Main settings parsing records its exact stripped-text
fingerprint before connection; the binding rejects a different file, owner or runtime ChatStore
identity. Reader credentials are captured/hash-bound from one read. Every factual request rechecks
policy/settings/reader/owner bindings and source currentness before/after inference. File changes
revoke the current process; deliberate reconfiguration needs a reviewed restart, not silent rebinding.
Hashes cover the UTF8 text returned by private_text (surrounding whitespace stripped).

## Reviewed rollout and rollback

1. Require synthetic reader/provider/Conversation/control tests, disposable PostgreSQL SELECT-only
   integrity tests, Ruff/format/Gitleaks and completed current-head CI/Codex.
2. Install/hash-verify a separate public source bundle and reviewed image. Do not build from dirty
   source or copy credentials into the image. Preserve the prior image, private settings and compose
   invocation; existing accepted/indexed data is unchanged.
3. Provision a dedicated read-only role for the accepted/index metadata, no schema ownership/DDL/
   writes. Mount its private credential file, policy and original archive read-only to the existing
   non-root chat service. Leave other Orin services and the intake worker unchanged.
4. Prepare disabled settings first and prove refusal. Run the synthetic validation helper against
   an explicitly disposable database and actual loopback Bolt; output safe aggregate flags only.
5. Recreate only the existing chat service after checking it is idle, with no competing poller.
   Set graceful stop to exceed the active provider shutdown timeout (retrieval adds45s); the current
   90s inference profile requires at least180s service grace. Preserve all persisted delivery states.
6. Verify process health/scope read access without reading private conversations or printing token,
   DSN, owner identifiers, queries, source text or generated business answers. The owner asks their
   private question in Telegram and confirms receipt/quality separately.
7. Roll back only the chat image/settings/mount configuration if needed, never the accepted corpus
   or original files. Never blindly resend/replay an uncertain outgoing message.

## Current evidence

Implementation and synthetic tests are in progress. Hosted review, separate device/model validation,
installation and owner live-question acceptance remain pending. No successful bot answer is claimed.
