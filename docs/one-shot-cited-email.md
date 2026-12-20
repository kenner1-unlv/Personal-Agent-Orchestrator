# One source-cited email trial

[Issue54](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/54) /
[feature009](../specs/009-one-shot-cited-email/tasks.md) is a finite operator invocation,
not general bot retrieval or permission to execute document instructions.

The selector reads the exact current accepted source and ready derived view in SELECT-only
repeatable-read transactions. It verifies canonical record fingerprints and original completion
metadata, matches envelope sender identity, orders aware received timestamps, and refuses ambiguous
identities/latest ties. The chosen original body/container bytes are rehashed before formatting.
The plain-text message includes a bounded excerpt, explicit truncation where needed, original
message identity and container SHA256. Missing/ambiguous selection produces one clarification,
not an invented email. No attachment extraction or inference occurs.

## Deployment gates

- Current-head CI and completed Codex review before separate installation.
- Source release hash verification and synthetic tests on the target interpreter.
- Private reader credentials with schema USAGE and SELECT only; no ownership, DDL, writes or locks.
- Existing paired-owner and settings files remain unchanged. A private host settings adapter may
  map existing container secret mount paths to their host sources without reading token bytes.
- A private, disabled-by-default JSON grant binds the sender query, enrolled scope, source/cache
  paths, settings hash and paired-owner file hash. Enabled grants expire within one hour.
- Runtime credentials, policies, claims and reports remain outside the source tree and never enter
  coding-model context, GitHub, tests or CI. Only deterministic application code consumes them.

Run the reviewed release with its existing interpreter:

```sh
python -I -B -m pao.email_trial --grant /private/operator/one-shot.json
```

An installed package is required for that command; an operator may instead use a fixed, verified
release import path with the same isolated interpreter. Do not point at an unreviewed checkout.

## One attempt and evidence

A stable grant UUID is exclusively claimed under the paired-owner directory before querying.
The claims directory's parent entry is fsynced before claim publication; failure stops before
selection, token consumption or delivery. Claim-file/directory fsync precedes any send.
Copying the grant to another path cannot reset the claim. Grant bytes, owner/settings bindings,
expiry and source currentness are checked again before a durable `send_started` record and exactly
one send through the existing Telegram transport. No polling or chat-service changes occur.

Every existing claim blocks replay, including failed, rejected, partial and uncertain attempts.
HTTP rate limiting does not trigger retries. Preserve claims across installation/rollback. A positive
API receipt means Telegram acknowledged the send, not that the owner read it. Owner receipt is a
separate manual observation. Never resend an uncertain message merely to obtain evidence.

The CLI emits only fixed status codes, selection state and verification/acknowledgement flags.
It never emits message text, sender, recipient identifiers, subject, credentials or raw exceptions.
The command does not enable ongoing bot RAG, cloud fallback, tools or index mutation.

## Acceptance status

Local tools with disposable PostgreSQL17:718 passed/1 Windows-only skip; Windows Python3.14:
524 passed/195 database/platform skips. The56 new cases include the real SELECT-only reader,
original/metadata corruption, ambiguity/date ordering, late revocation and one-attempt lifecycle.
Ruff, format and full-history Gitleaks checks pass.

Executable b71f3d7 passed hosted CI and completed clean Codex review after the first review's
parent-directory durability finding was fixed/resolved. The separate hash-verified Orin release
passed56 actual ARM synthetic cases, including a disposable SELECT-only PostgreSQL role. Private
reader grants and disabled-policy refusal were verified; no token bytes entered diagnostics.

The supervised finite invocation returned ambiguous sender, and Telegram acknowledged one
clarification. **No email excerpt or selected-email citation was delivered.** Exact sender input
is required before a subsequent authorized trial. The used grant and reader login are disabled;
the non-replayable claim/audit remain private. Temporary synthetic PG was removed; the existing
chat service remains running without upgrade/restart. Physical owner receipt is unconfirmed.
This evidence-only documentation head requires fresh CI/Codex; installed code stays b71f3d7.

An owner-supplied exact-address follow-up used a new expiring grant and returned `missing`;
Telegram acknowledged one not-found response, not an email excerpt. The new grant and reader
login were disabled afterward, with both claims retained. A deterministic metadata-only audit
confirmed matching sender names are saved, but those matching completion records have no usable
SMTP identity in the current sender field and no additional address-like metadata field. This
does not establish that the original MSG containers lack addresses. No private names, addresses,
subjects or bodies entered diagnostics. Verified sender enrichment and a normal Telegram
retrieval route remain unimplemented; the normal chat still receives no email evidence.
