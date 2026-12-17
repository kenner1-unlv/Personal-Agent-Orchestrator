# Telegram / local Bolt document answers

**Next improvement:** [issue58 / T034 hybrid retrieval](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/58)
adds meaning-based search alongside the current lexical path. The [concrete plan](hybrid-retrieval-plan.md)
names the proposed embedding model, PostgreSQL extension, incremental vector backfill, rank fusion
and no-identifier quality tests. It is not installed or enabled by this documentation update.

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

Immediately before Telegram network I/O, factual delivery rechecks the bound policy and source
snapshot using a single in-memory reply-digest proof. Revoked/stale replies become known `failed`
without a network attempt or retry, not uncertain sends. Control replies remain available. A queued
answer surviving restart has no current proof and is withheld; the owner can ask again. Its origin
is atomically persisted in the existing unconstrained inbox.kind as `evidence`, so removing the
retrieval setting cannot bypass the delivery gate. Pause/history/uncertain-turn barriers handle
both ordinary chat and evidence kinds. Existing
uncertain sends are never replayed. This adds no schema or reconstructed authority from answer text.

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
   writes. Mount the private settings/policy/reader directory and original archive read-only to the
   existing non-root chat service. Run with the settings path inside that directory. Directory
   mounting is essential: atomic host file replacement must be visible to the running process;
   individual file binds can retain an old inode. Leave other services/intake worker unchanged.
4. Prepare disabled settings first and prove refusal. Run the synthetic validation helper against
   an explicitly disposable database and actual loopback Bolt; output safe aggregate flags only.
5. Recreate only the existing chat service after checking it is idle, with no competing poller.
   Set graceful stop to exceed the active provider shutdown timeout (retrieval adds45s); the current
   90s inference profile requires at least180s service grace. Preserve all persisted delivery states.
6. Verify process health/scope read access without reading private conversations or printing token,
   DSN, owner identifiers, queries, source text or generated business answers. The owner asks their
   private question in Telegram and confirms receipt/quality separately.
7. Roll back only the chat image/settings/mount configuration if needed, never the accepted corpus
   or original files. Before starting a pre-feature binary, stop the only sender and reconcile
   `evidence` rows in known-unsent queued/processing/ready states to failed; preserve sent/uncertain
   evidence and reconcile sending as uncertain. Old binaries do not understand the new origin tag.
   Do not start an old sender while a ready evidence row remains. Never blindly resend/replay an
   uncertain outgoing message.

## Current evidence

Full local disposable PostgreSQL17 suite:808 passed/1 Windows-only skip. Windows Python3.14:
594 passed/215 database/platform skips. Ruff/format and Gitleaks hooks/history pass. Synthetic tests
cover SELECT-only source integrity, full Conversation answer/control behavior, same-read policy/
settings/reader snapshots, runtime-recipient binding and send-time/restart proof rejection.
The finite synthetic device helper checks two supported facts (one hostile source) and no-evidence
zero additional model calls, with explicit disposable-database prefix and cleanup verification.
Hosted review, separate actual device/model validation, installation and owner live-question
acceptance remain pending. No successful live bot answer is claimed.

### Actual supervised deployment — 2026-12-16

Executable519cd7e passed all hosted jobs and completed clean current-head Codex review, with zero
unresolved threads, before separate hash-verified Orin installation. All90 new synthetic cases
passed on ARM, including disposable SELECT-only PG, privacy and delivery/restart controls. The
actual loopback Bolt answered both finite synthetic fact cases correctly, including a hostile
source. Missing evidence added zero calls; total model calls2, no retries; temporary DB/role cleanup
passed. This is bounded synthetic quality evidence, not proof of arbitrary business-answer accuracy.

The actual runtime image passed default-disabled refusal with networking disabled and no Telegram
token mounted. Dedicated role grants were verified SELECT-only. Current accepted source metadata
and access/hash verification for one original body passed in the runtime container without printing
private values. The existing single chat service was switched to the reviewed image, with a readonly
config directory/reader credentials/archive, no tools/cloud and unchanged local context profile.
The previous image/settings remain available for guarded rollback; no corpus re-ingestion occurred.

Controlled same-image restart restored the single-poller lock and unless-stopped startup policy;
this was not a host reboot/power-loss test. Directory-mounted configuration was separately verified
to observe atomic host policy replacement, then restored enabled. Final service health passed and
the temporary synthetic PG container was removed. Normal owner document questions are now routed
to retrieval/Bolt. Owner receipt/answer-quality confirmation remains pending, requested separately;
no private source, question, answer, owner IDs or token bytes entered coding diagnostics.

This evidence-only documentation head needs fresh CI/Codex; installed executable remains519cd7e.
