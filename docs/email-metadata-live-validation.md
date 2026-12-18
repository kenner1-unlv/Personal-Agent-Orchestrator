# Email metadata supervised rollout — 2026-12-17

[Issue60](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/60) /
[PR61](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/pull/61) /
[operator contract](email-metadata.md). Private source data, configurations, backups and reports
remain outside source on Orin. No real questions, answers, subjects, addresses or corpus identifiers
are reproduced here.

## Reviewed executable and local checks

Executable `dbe375b1f106720fa2920eda3f8157a2547f75a6` passed every current-head CI job, including
x86/ARM PostgreSQL/vector recovery, and completed clean Codex review. All three inline findings
(fractional precision, delivery footer budget, whole-address query tokens) were fixed/resolved.
Native pilot also caught safe empty-missing-result classification; five regressions verify that
only the no-fact outcome becomes the fixed missing response, not an unsupported factual answer.
Local full disposable PG/vector1158 passed/1 platform skip; Windows873 passed/286 explicit skips;
Ruff/format and Gitleaks clean. Any later evidence-only commit needs its own current-head checks.

## Native preparation and data validation

- Current source database custom backup passed a disposable restore with exact current accepted
  snapshot/RAG validation; the temporary restored database was dropped, never restored over live.
- Reviewed source archive SHA verified before image build; native runtime image revision verified.
- Finite metadata operator job independently read/hashed original accepted completion markers,
  reached complete current coverage and finalized exact membership/source freshness. Body archive,
  passage identities and existing vectors were not rewritten or re-embedded.
- Read-only runtime role successfully validated/read the generation; privilege flags, connection
  limit and default read-only setting remained unchanged. Only USAGE/SELECT on the new metadata
  namespace were added, not CREATE/write or worker/tool permissions.
- Received timestamps were available in the accepted export; sent timestamps were not recorded
  and remain explicitly unknown. Missing subjects/addresses remain unknown, never reconstructed
  from quoted headers, display names or filesystem time.

## Model and provider evidence

Three actual Bolt synthetic metadata checks passed: sender/subject/received-time extraction,
event-versus-received date distinction, and parent sender versus a quoted sender. Synthetic archive
and reader were mocked; this is actual model quality on those fixtures, not original-file proof.
Synthetic first cold case14.842s; warm cases1.219s and1.206s.

Three final private **direct-provider** natural-language probes returned cited answers with
metadata footers, current delivery proof and replies within3500 UTF-16 units:45.440s,44.743s,
43.654s. No reference numbers were supplied. Earlier composite probe returned empty structured
missing; classification was corrected and the reviewed final image was retested. Private answers
were not exposed to the coding agent, so these observations do NOT certify factual entailment or
owner usefulness. No Telegram test messages or synthetic owner inbox entries were sent/created.

## Controlled service switch

Only the idle chat service was recreated with reviewed metadata image/config. Prior exact image,
command, compose provenance and mounts were recorded privately for rollback. Database container,
archive/config mounts, pairing and inference configuration were unchanged. New metadata policy
uses a separate private settings/policy file; old hybrid settings remain available for rollback.
Service grace360s exceeds computed provider shutdown allowance320s. Source/runtime imports and
complete metadata readiness were independently rechecked inside the active non-root container;
service running, restart count0 and no fixed worker/startup-failure marker observed.

This is not a whole-host reboot test, unattended source-update processor, attachment/PDF parser,
SMTP/.msg recovery, cost calculator, exhaustive timeline or latest-mailbox guarantee. Source advance
still requires a complete new current generation; stale metadata fails closed.

## Remaining acceptance

- [x] Reviewed code, synthetic/full DB checks, backups/restore, private complete coverage and read-only access.
- [x] Actual synthetic model checks, private direct-provider checks and controlled active-service readiness.
- [ ] Owner-originated Telegram question, physical receipt and useful/correct source-attributed answer.
- [ ] Owner decision to merge/close; PR59/61 and issue58/60 remain open.

Do not infer owner acceptance from a provider return or valid citation. Tools/cloud remain disabled;
no worker capability or new external integration was enabled.
