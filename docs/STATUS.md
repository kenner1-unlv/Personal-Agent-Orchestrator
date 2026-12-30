# Implementation status — 2026-12-30

## Document lookup — local candidate, not deployed

Material lookup now ranks glass/bottle aliases and subject matches, retaining size and
reference filters. Bare units require an explicitly configured bottle supplier; inferred
results are labeled and cannot establish packing or labeling. No live policy change.

The production email reader searches body passages plus message metadata. It does not
present attachment text to the answer model. A live diagnostic found relevant terms spread
across more messages than the final packet represented, but did not establish that the
requested decision was ever recorded. A missing answer is not evidence of a parser failure.

[Document lookup](document-lookup.md) uses only the authorized local email repository.
No board queries, filing ledger, card URLs or model calls in this route. Synthetic tests
verified content-only matches, duplicate handling, original verification and revocation.
The isolated parser passed local PNG, JPEG, mixed text/scanned PDF, DOCX and XLSX tests.
No live index build, chat deployment, attachment delivery, new permissions, training or
automatic refresh. This locates files, not verified financial answers from their contents.

## Outlook startup follow-up

PR83 merged and the reviewed release was staged. A supervised Windows job opened classic
Outlook but stopped before export: the active-object lookup was unavailable despite an
online matching profile/store via ordinary COM activation. No ready marker or export proof.
The new adapter requires a single matching process in the current session, validates the
registered local server before fallback and checks process continuity. Synthetic Windows
startup, reuse and changed-process checks passed. No unattended activation is claimed.

## Automation-only candidate — 2026-12-29

The existing worker lacked a financial comparison adapter. The [filing changes](filebot-finite-filing.md)
add opt-in supplier/card routing and original-reference checks, guard ledger races before
POST, and separate externally marked rows without PAO proof from verified outcomes.
Synthetic tests include lost upload response and restart without a repeat POST.

Read-only installation checks passed for the Windows desktop and export pins, reviewer
version/login/features, current Trello catalog, notification probe and idle Orin controller.
Some external historical filings passed exact readback; others were outside the permitted
open catalog. Do not retry those or count them as PAO filings. A disabled task definition
was staged against the existing reviewed compatibility fix. This candidate is not deployed.
No new supervised export, upload, Telegram delivery or scheduler activation is claimed.
The installed Windows worker received an idle response from the enrolled controller.
Local Linux disposable PostgreSQL/vector/recovery: 1,686 passed, two Windows-only skips.
Focused Windows checks: 130 passed, including both platform cases. Ruff, formatting,
diff checks and Gitleaks directory scan passed. Hosted review and CI remain outstanding.

## Native finite-cycle rollout — 2026-12-21

PR81 merged after current-head CI/Codex and resolved conversations. Reviewed main9faacb2
was staged in separate hash-locked Windows/Orin environments; native entry-point imports passed.
The existing bot and previous disabled worker were preserved. The existing filing audit/index/
ledger/checkpoint received a private verified backup before additive namespaced candidate state.
Dedicated restricted SSH controller, Trello and owner-notification routes were enrolled.

One supervised native failure-path run passed the actual fixed Windows export/readiness proof,
raw Orin archive/intake, durable waiting candidates, existing owner notification queue and Orin
finish receipt. The owner confirmed the deliberately unavailable-Trello notice on the phone.
Restoring approved service access passed the native read-only recovery probe. Subsequent bounded
filing trials held unsupported/financial-review material and then stopped safely at legacy identity
compatibility: established ledger IDs use valid connector ARIs rather than raw REST object IDs.
No actual upload is claimed. Pending evidence remains preserved; uploads were paused for the
reviewed compatibility correction rather than bypassing deduplication or replaying old scripts.

The fix must canonicalize supported identity representations only at the API comparison boundary,
validate ARI resource/workspace/card parents and preserve the original ledger/index representation.
Public fixtures use synthetic IDs, never native records. The reviewed-mail boundary is unchanged.
Native write/readback and restart acceptance remain open. Windows/Orin schedule definitions were
staged and validated only; neither scheduler is registered/enabled. W015/W016/W017/W030 remain open.

## Finite filing and access recovery candidate — 2026-12-20

[Issue80](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/80) tracks the
[finite filing candidate](filebot-finite-filing.md). The existing exporter/reader is not an
end-to-end filing runner. Candidate code adds private current-grant official Trello upload and
actual-byte readback, fresh bounded no-tools attachment proposals, existing-index retry states,
existing-ledger dedup/commit and repair without historical metadata replacement. Safe intake
precedes access probing. Intent-before-POST plus remote-only recovery prevents blind replay.
Validated classification is cached under trusted planning/catalog scope; fair scans bound retry work.

Direct Orin inspection: no user timers, schedule_enabled=false and no pending automation intent.
No private permission-store Trello credential was provisioned at that inspection. Existing native
export/intake and earlier synthetic draft acceptance are component evidence, not this full loop.
Owner clarified weekdays hourly06:00 through17:00 Pacific; new policy must explicitly select6am.
The previous disabled Windows worker still retains an exported pending journal. Its actual Orin
run is already incomplete, with no handoff or received summary. Preserve/reconcile that journal
before switching private policy; it is not evidence that Filebot ran or filed anything.
No live configuration, migration, upload, report replay, deployment or schedule activation occurred.

Local candidate tests are synthetic. Current-head hosted CI/Codex, reviewed main/install,
credential enrollment and supervised scheduled-equivalent plus
same-window recovery remain gates. W015/W016/W017 stay incomplete.

Final full local validation before the report-card bounding adjustment: Linux disposable
PostgreSQL/vector/recovery1617 passed/2 skipped; Windows1242 passed/377 unconfigured-database/
platform skips. Focused tests cover the final bounded per-card count/link renderer and fair
candidate scheduling adjustment. The actual-PostgreSQL integrated route covers finish receipts,
lease recovery, outbox and the full supported hourly chain.
One earlier Docker Desktop host-bridge database connection was refused; the complete rerun
using direct disposable-container networking passed. Ruff/format and Gitleaks directory scan pass.
The supported hourly_cycle entry point now connects fixed export, real intake, finite filing,
the implemented existing-outbox SSH bridge, Orin finish and pending retirement. Two synthetic
end-to-end PostgreSQL cases verify one fixed export, actual archive bytes, durable hold, one
owner report and same run ID; a lost finish acknowledgment does not replay work. Read-only owner
readiness/pause probing loads no bot token. No full native business run is claimed.

Codex review fixes preserve hash-verified original filenames, mark scan timestamps only on
visited candidates and reconcile exact historical attachment identity. Further regression guards
restrict existing backlog to current export proof, reconfirm current lease before each guarded
action and replay immutable completed receipts after later intake advances. Known excluded-company
aliases stop before inference when configured privately. Financial material without independently
verified prior comparison stays held; no new financial/current-state assertion is invented.

Follow-up Codex restart finding: per-run reporting evidence now commits atomically with candidate
verification in the existing SQLite index. A crash before the parent checkpoint no longer loses
completed sources/card counts; restart reconstructs them and preserves total25-file/eight-card
budgets rather than granting a new budget. Five additional synthetic regressions cover atomic
rollback, interrupted multi-file reporting, auth outages and cumulative restart limits. Private
configuration is pinned for each unfinished run; catalog/context consumption remains bounded.

## Existing-ledger read-only input finding — 2026-12-20

PR78 merged after green CI/Codex and the reviewed admission update installed. Next native
preflight stopped before process creation: the established legacy ledger is in an operational
Git workspace, so the generic writable-runtime root guard rejected it. Follow-up uses a pinned,
canonical read-only input check, keeps PAO source/build paths excluded, refuses links and never
rewrites the ledger. All writable runtime paths still use the unchanged private_root guard.
No native Filebot model job, business-source disclosure or draft send has occurred yet.

## Native Filebot fixture setup finding — 2026-12-20

PR77 merged into main after all CI/current-head Codex passed; reviewed code installed privately.
First isolated native fixture setup stopped before a model call because the initializer seeded
intake before finalizing its empty knowledge baseline. No source/business model processing or
draft notification occurred. Follow-up corrects ordering and adds a fresh disposable-database
happy-path fixture test. No production schema, ledger, source or schedule change is needed.

After satisfying the existing empty-baseline readiness API, the synthetic job prepared correctly.
The first worker attempt then stopped at its executable admission gate: the pinned binary hash
matched, but CLI0.162.1 measures318MiB versus the candidate's256MiB cap. Follow-up uses a512MiB
bounded cap with streaming hash verification. No native process/model started and no uncertainty
or business action was replayed; tool/permission restrictions are unchanged.

## Packet-only Filebot review candidate — 2026-12-20

After owner-confirmed ingestion notification (#74/#75), [issue76](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/76)
adds an explicit CLI transport for fresh read-only jobs. [Contract](filebot-readonly-review.md)
binds verified bounded original text/metadata, the existing ledger's read-only projection and
native process/result evidence. Historical ledger observations are not current remote proof.
Draft summaries reuse the existing owner Telegram queue; no filing, credentials in model context,
new outbox, website/Trello access or hourly activation. Legacy AHP remains explicit and unchanged.
Native configuration probes were metadata-only; no Filebot model job or business-source disclosure
has run yet. Current-head CI/Codex/main merge and native synthetic capability testing are gates.

Local checks: Windows993 passed/339 unconfigured-database/platform skips before one final native-
fixture safety case; existing AHP Node21 passed/1 platform skip. Earlier full Linux disposable
PostgreSQL/vector/recovery1325 passed/2 skips preceded final metadata/capability hardening; focused
worker/material/DB regressions cover those changes. Ruff/format and Gitleaks directory/hook pass.

PR77 review follow-up: packet/body/scope/budget validation now completes before any active run
is enqueued/claimed. Five PostgreSQL regressions cover empty, invalid, credential-marked, revoked
and stale material, then prove a valid later review still queues. Draft notifications explicitly
include structured proposed deadlines in Pacific time. Latest focused worker/PG21 passed;
Windows994 passed/344 explicit database/platform skips. Fresh exact-head CI/Codex required.

## Ingestion-to-Telegram candidate — 2026-12-20

Owner requested the first live loop test report, including a plain no-change notification.
[Receipt reporter](ingestion-telegram-report.md) reopens canonical Orin intake receipts with
current grant/checkpoint validation and reuses the existing paired-owner control queue. Fixed
aggregate text, no inference or new outbox/schema. Incomplete/gap/unreadable results cannot claim
all caught up; uncertain/sent attempts cannot be reset. No live notification or activation yet.

Local tests: full Linux PostgreSQL/vector/recovery1312 passed/2 skipped before the final concurrent
admission case; final targeted PostgreSQL reporter suite19 passed. Windows983 passed/331 skips
before that additional database case. Ruff/format and Gitleaks pass. One supervised existing-folder
check using the already-reviewed installed intake returned no_observed_changes with zero changed,
missing or incomplete files. No new export directory, Outlook launch, optional RAG step or report
send was performed by that check. CI/Codex/main merge must precede installing this reporter.

PR75 review found that no-change receipts omit prior decode/read-truncation warnings. The reporter
now checks canonical current-checkpoint message diagnostics, including retained/reused documents,
before issuing all caught up. Two actual PostgreSQL regressions cover both warning types on an
unchanged check and after clean new mail advances the checkpoint. Targeted reporter suite21 passes;
no live report sent pending fresh current-head review.

## Mainline reconciliation — 2026-12-20

Owner requires GitHub/main ahead of deployment: push, current-head CI/Codex review, merge into
main, then deploy that exact reviewed revision. PR55,57,59,61,64 and72 are now merged into main;
the remaining context-rollout evidence is reconciled in PR44. Stacked feature-branch merges alone
are not releases. No runtime deployment, permission change or schedule activation during cleanup.

## Reviewed side-by-side installation — 2026-12-20

PR73 merged into the conversational-evidence feature branch after current-head CI/Codex passed
and its finding was resolved. Reviewed executable bd7e1f9 was installed separately on Orin and
Windows, with a matching archive hash. Native permission init/status, automation status and the
installed Windows bridge's synthetic tests passed (21 passed/1 POSIX-permission skip).
Private grants remain empty and scheduling/dispatch remain disabled. The owner SSH run-now entry
point queues intent only; existing-ledger/source/host-policy wiring and supervised complete-loop
acceptance are still open. This installation is not unattended email automation or a main merge.

## Native supervised export / raw archive passed — 2026-12-19

After two stopped/fenced attempts and reviewed diagnostic/summary compatibility fixes (PR70/71),
a new owner-supervised job passed actual Windows AllMail/local snapshot/marker/hash acceptance.
Existing raw intake then returned accepted intake_ready; reopened Orin receipt and archived
manifest/original byte hashes independently verified. No optional derived-RAG hook requested;
existing raw intake keeps its normal lightweight indexing. [Bounded evidence](supervised-hourly-export-validation.md)
separates those component observations from the still-incomplete automated workflow. All execution,
dispatch and scheduling flags off again; journals/originals preserved. No Filebot posting or Telegram
result delivery performed. Next: same-run transfer/receipt retirement and scoped Filebot/report relay.

## Job-scoped Filebot / reusable authentication candidate — 2026-12-20

Owner replaced the fixed-chat dependency with one fresh agent per job, while retaining the
established ledger/checkpoints/outbox. [Contracts and permission gates](job-scoped-filebot.md)
now implement versioned profiles, deterministic session identity, explicit optional PostgreSQL
creation journal and supported AHP creation/reconciliation. No uncertain replacement session.
Private service grants/broker deny before credential access; the broker injects the existing
ledger and requires independently verified adapter receipts. No second business ledger is created.

One-time hidden-terminal credential provisioning and saved-session/automatic-login helper are
candidate code. Repeated interactive login is NOT required; actual MFA/CAPTCHA/rejected credentials
stop the source. Synthetic tests cover saved login, automatic expired-session login, no-retry
challenges, secret-output absence, scope/revocation and cross-job deduplication. Concrete account
adapters, existing-ledger binding and verified host restrictions remain open. No live account
credentials, authenticated browser state, business agent turn or schedule were used/activated.

Local candidate checks: Windows965 passed/327 skipped without disposable-DB configuration;
targeted PostgreSQL17 session/bridge suite17 passed; Linux full PostgreSQL17/vector/recovery suite
1288 passed/2 skipped before two extra origin-guard cases (those pass in the final targeted suite).
Node21 passed/1 Windows POSIX-permission skip; Ruff/format and Gitleaks hook/directory scans pass.
Hosted current-head CI/Codex review and reviewed installation remain required.

PR73 review follow-up: normalize equivalent trailing-slash origins before permission checking,
effect-key derivation and adapter execution. Four synthetic regressions cover both spellings,
verified writes and lost-response uncertainty across jobs. Windows969 passed/327 skips; Ruff
passes. Fresh current-head hosted checks/review are required; no activation.

## Native completion-summary compatibility finding — 2026-12-19

The reviewed diagnostic update was merged/installed and a separate supervised job again passed
readiness but stopped at export_completion_unverified. No success/replay inferred; dispatch off.
Static inspection of the pinned exporter's summary template (no mail contents) showed an extra
explanatory sentence, which the adapter's bare-line regex rejected. Compatibility candidate parses
exactly one anchored nonnegative failure counter with optional suffix, still rejects nonzero,
missing/duplicate/malformed markers, and is tested in isolated PowerShell without Outlook.

## Supervised Windows enrollment / stopped export — 2026-12-19

PR69 merged into its existing feature target after green CI/Codex. Reviewed release installed
privately on Windows/Orin; dedicated restricted worker key, isolated automation DB/schema and
private profile/store/hash binding verified. The installed adapter's package-cache hardlink was
replaced with identical private bytes without weakening pin checks. No secret values were printed.

Owner confirmed ready for one supervised attempt. Worker claimed once and passed Outlook readiness,
but final export proof was absent; the attempt was NOT accepted. Local journal retained for
reconciliation; local execution and server dispatch disabled, schedule/Filebot dispatch off. No
Filebot, Telegram report, archive receipt or complete-loop success inferred. A diagnostics-only
candidate now records fixed run/fence-bound stage/error enums, not raw errors or mail data.

## Fixed Windows hourly export-stage candidate — 2026-12-19

PR68 merged into its existing feature base after all CI/current-head Codex passed. Its reviewed
release d198298 is installed separately on ARM64 Orin; all archived release files and native
imports/operator CLI were verified. No runtime settings, timer, worker key or chat configuration
was activated; existing services stayed running.

The next branch adds a disabled one-shot Windows client and pinned AllMail adapter with private
scope/hash binding, atomic claim/export journal, profile/store checks,60s online observation,
bounded local snapshot readiness and independent completed-file verification. Fifteen synthetic
tests and Windows PowerShell parse checks pass. No actual Outlook/export/filing/Telegram action
has been performed by this candidate. Archive transfer, Filebot grant and result-return integration
remain open; neither local export proof nor a delegated assertion counts as workflow completion.

## Hourly offline-safe Filebot queue candidate — 2026-12-19

Owner prioritized deterministic Orin automation over Bolt inference. New intent-store/owner-CLI
candidate coalesces hourly Pacific weekday checks and manual requests, waits without execution
leases while PC is offline, and admits a stable-key workflow only after trusted availability.
Explicit workflow migration v2 starts total execution budget at claim while preserving creation
history and existing active-run deadlines conservatively. Quiet Windows console children avoid
new terminal windows; actual foreground behavior still needs Windows trial.
[Automation scope](hourly-filebot-automation.md) separates these components from the still-unbuilt
Windows polling client/enrollment, AllMail runner and end-to-end Filebot/Telegram report wiring.
An optional owner-only /filebot_run control queues work without inference and deduplicates by
persisted Telegram update identity; it is not enabled in live chat settings.
Schedule remains disabled; no new live timer, permissions, worker job or tool action installed.

## Filebot verified-source resolver candidate — 2026-12-19

Follow-up to merged PR66, on `feat/filebot-verified-sources`, refs issue65/W010. A read-only
incremental resolver verifies current final-ready snapshot, receipt/manifest/original identity and
complete message/attachment membership with bounded I/O and redacted exceptions. Six synthetic
disposable-PostgreSQL cases pass locally. Baseline-only archives fail closed pending separate proof
support. This is not a live source tool or completed W010/W015: Filing's existing instructions
require ledger reuse but do not establish deterministic tool permissions. No native processing,
credentials, permission grants, model disclosure or schedule activation occurred.

## Weekly Filebot bridge candidate — 2026-12-19

[Issue65](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/65) /
[feature014](../specs/014-weekly-filebot/tasks.md): first bridge slice on `feat/weekly-filebot`,
stacked on the conversational-evidence branch. Strict source/handoff/summary contracts, optional
Orin PostgreSQL outbox and restricted SSH wire, bounded Windows AHP worker and non-replaying
reconciliation are implemented as a candidate. Read-only native probe verified the exact existing
Filing session/default chat and negotiated AHP1.0.0; no business turn sent. Synthetic host/DB tests
are not a live filing run. [Bridge/deployment gates](filebot-bridge.md) distinguish actual local
evidence from reviewed installation, which remains pending. Executable27b92b2 passed all hosted
CI and current-head Codex review without findings/unresolved threads; subsequent documentation
heads require fresh review before merge. PR66 targets the conversational-evidence feature branch,
not main; upstream PRs remain separate. Latest Linux suite with
actual disposable PostgreSQL17/pgvector:1224 passed/1 platform skip, including all31 new Python
cases. Windows full run1153 passed/70 platform/vector skips before the final two regressions;
latest Node Windows17 passed/1 POSIX permission skip. Ruff/format and Gitleaks directory/hook
scans pass. An initial concurrent DB run invalidated global-topology assertions; the complete
sequential Linux rerun passed. No application workaround or test suppression was introduced.

No new native schema, source processing, service, SSH key or weekly schedule is installed. Schedule
activation is rejected by this slice. Remaining gates: final-ready receipt/source resolver, actual
restrictive Filing tool policy, pinned AllMail with >=60s and bounded readiness, official four
Park Street/two DISTILL x5 exports, supervised complete run and owner-selected weekly time. No
external replies, inventory upload, new ledger or copied private data is authorized by a handoff.

## Conversational evidence candidate — 2026-12-18

Owner rejected technical hash-heavy default replies and reported a component-specific miss.
[Issue63](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/63) /
[feature013](../specs/013-conversational-evidence/tasks.md), separate stacked branch. Candidate
keeps raw verified provenance in existing reply storage, sends natural text by default, and resolves
stored sources on explicit request with fresh original/current-scope checks, including after restart.
No schema/permission change. Bounded prior owner-question context helps explicit follow-ups; prior
assistant claims are not evidence. Component ambiguity/partial support is not treated as success.
Reviewed9580a88 passed all current-head CI/Codex, full local PG/vector1193 passed/1 skip and
Windows902 passed/292 skips. Native synthetic explicit-component and source-request checks passed;
ambiguity required a narrow deterministic cue, not model-only reasoning. Private probes verified
plain wire/retained raw proof and recorded-source resolution after restart. The idle chat switched
to reviewed9580a88 with settings/mounts/schemas/pairing unchanged; healthy service observed.
[Live evidence](conversational-evidence-live-validation.md) separates those checks from pending
owner readability/source receipt and the particular missed-fact correctness. No semantic success
or full owner acceptance is inferred from word overlap, component mentions or citation validity.

An owner trial also exposed uncertain-send queue blocking. Operator abandoned the earlier attempt
without resending or asserting its external outcome, retained a private audit, and later owner
question produced a cited reply with Telegram API acknowledgement. Physical receipt/semantic
usefulness remain separate. [Issue62](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/62)
tracks permanent visible owner-controlled recovery; no automatic replay or barrier bypass added.

## Source-verified email metadata candidate — 2026-12-17

[Issue60](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/60) /
[feature012](../specs/012-email-metadata/tasks.md): separate branch `feat/email-metadata`, stacked
on unmerged59. Candidate code adds bounded original-marker normalization, immutable current-snapshot
metadata builds, sender/subject candidate fusion, and source-verified budgeted metadata/citations.
Missing SMTP/sent timestamps remain unknown; received time is never called sent time. Existing body
passage/vector IDs remain unchanged. Synthetic full disposable PG/vector suite1158 passed/1 platform
skip. Windows873 passed/286 database-platform skips.
Ruff/format pass; hosted checks/review remain pending.
Codex identified fractional timestamp compatibility: parser now accepts existing1..9-digit export
precision and preserves original fractional digits while converting the integral second to UTC.
The subsequent delivery-budget finding is fixed with per-parent metadata deduplication, full
source hashes/timestamps, and explicitly truncated display previews inside a reserved UTF-16 budget;
full evidence fields remain unmodified in the model packet. Native metadata adoption remains gated.
The subsequent address-token finding is fixed by preserving complete mailbox tokens in metadata
queries only; existing body tokenization is unchanged. Actual PG address-only/uppercase/tagged
sender regressions pass. Source snapshots/metadata columns are not inferred from names or bodies.
Reviewed2eef8a0 passed current-head CI/Codex with all three review threads resolved. Native DB backup
passed a disposable restore; a finite original-marker backfill reached complete verified current
coverage, and the runtime role's SELECT-only access/connection limit were independently checked.
Reviewed final executabledbe375b passed all current-head CI and clean Codex review, including the
pilot-driven empty-missing-result classification fix and five regressions. Final native probes
returned three cited attributed answers within delivery bounds; no private answers were inspected
or published. The chat-only switch to the reviewed metadata image/policy is complete; active
container independently revalidated complete current readiness. Database/mounts/pairing unchanged;
grace360s exceeds computed320s. [Live validation](email-metadata-live-validation.md) distinguishes
direct-provider and actual synthetic-model evidence from pending owner Telegram receipt/usefulness.
Attachment extraction, cost
calculation, full SMTP/.msg recovery and exhaustive/latest temporal queries remain separate.

### Updated preceding hybrid rollout evidence

Reviewed executable8fda20e passed all current-head CI/Codex; the private generation completed full
coverage and independent final validation. The hybrid chat image is now active; two of three broad
native natural-language pipeline probes produced cited answers, while pricing hit structured-answer
validation and returned safe unavailable. Owner notes prices generally require still-unextracted PDF
attachments; this is not a pricing-accuracy benchmark. Private answers were not exposed to the coding
agent. These were direct calls through the activated provider configuration, NOT owner-originated
Telegram messages; owner Telegram usefulness/receipt remains pending. The initial read-only role
needed pgvector schema USAGE (no public-table SELECT/CREATE/write) in addition to hybrid SELECT.
PR59/issue58 remain open. Earlier lexical-only/no-live-change statements below describe prior stages.

## Hybrid semantic retrieval implementation candidate — 2026-12-17

Owner subsequently authorized a supervised pre-merge rollout. PR59/issue58 remain open.
Actual pinned EmbeddingGemma on Orin achieved held-out fact Recall@8 and final-packet recall
12/12 versus lexical4/12, with calibration frozen before held-out queries. Four synthetic
end-to-end Bolt answers passed after a trusted-prompt paraphrase correction; warm answers were
about3s, first cold answer15s. These are synthetic results, not private-answer acceptance.
Private backups of all application databases were verified by disposable restore. The same
PostgreSQL17.12 cluster now uses the reviewed vector-capable image; originals remain unchanged.
The bot remains on its prior lexical image while private vector backfill is incomplete.
Measured backfill overhead prompted bounded bulk transactions and an operator-only pinned
metadata cache; each selected original still requires independent filesystem/content proof.
These optimizations need fresh current-head CI/Codex before installation. No pooling, new
permissions, cloud, tool execution or unattended semantic promotion is enabled.

Earlier code-only evidence follows; its no-live-change statements describe that earlier stage.

[Issue58 / T034](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/58) records the
owner-requested improvement from identifier/word-matching toward natural document questions.
[Concrete plan](hybrid-retrieval-plan.md) and [feature011](../specs/011-hybrid-retrieval/tasks.md): candidate EmbeddingGemma on existing Ollama,
versioned vectors in pgvector/PostgreSQL17, retained lexical search and deterministic rank fusion
into the existing bounded/cited Bolt path. Proposed gates include no-identifier/paraphrase recall,
correct-answer evaluation, complete current-source coverage, memory/latency/residency and reviewed
DB migration/restore/rollback. Owner authorized code on PR59: pinned local embedding/math,
versioned exact pgvector store/image, resumable finite backfill/CLI, calibrated opt-in reader and
synthetic fact-span plus final-packet evaluation are implemented as a candidate. Local Linux tests
with actual disposable PG17+pgvector:1055 passed/1 platform skip; Windows802 passed/254 database/
platform skips. Ruff/format pass. Review found and fixed slow-stream HTTP cancellation and shared
finalization/metadata/cache deadline propagation; six awaiting-header/drip cases verify cleanup.
Fresh current-head CI/Codex remains the external merge gate. Mocked vectors are not real semantic/
model quality. No LIVE model/database/runtime
change. [Scoring formulas](hybrid-scoring.md) and [operator contract](hybrid-operations.md) are explicit.
Metadata identity/chronology and living documents remain separate; existing owner acceptance is
not marked complete by this plan.

Executable cda836c subsequently passed all hosted jobs including x86/ARM vector tests and clean
completed Codex review; first-review deadline findings are fixed/resolved. This evidence-only
follow-up changes no executable or live state and needs its own current-head checks before merge.

## Normal Telegram document retrieval candidate — 2026-12-16

[Issue56](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/56) /
[feature010](../specs/010-telegram-rag/tasks.md) connects the existing owner chat to bounded,
original-verified current SELECT-only retrieval and one local Bolt call. Deterministic empty-evidence,
invalid-citation/currentness/revocation handling prevents uncited fallback. Old chat assertions are
not evidence; no tools/cloud/attachments/latest-sender or exhaustive coverage are implied.
Local disposable PostgreSQL17 suite808 passed/1 Windows-only skip; Windows594 passed/215
database/platform skips. Ruff/format and Gitleaks pass. Same-read policy/settings/credential and
runtime-owner races were fixed with regressions. Send-time scope/currentness checks reject queued
revoked/stale replies and restart-without-proof as known unsent, leaving owner controls available.
Current-head review, separate installation and actual owner/model acceptance remain gates.
The initial candidate kept the prior chat-only image until those gates passed. See
[operator contract](telegram-rag.md). No corpus re-ingestion or source mutation occurs.

Executable519cd7e subsequently passed hosted CI/clean completed current-head Codex and separate
hash-verified Orin installation. Actual ARM90 synthetic tests passed; actual local Bolt passed both
synthetic supported/hostile-source facts, with missing evidence bypassing inference (2 calls total,
no retries). Default-off runtime refusal, SELECT-only grants, current source/original access,
readonly directory/credential/archive mounts, controlled restart/single-poller/startup policy and
atomic policy-replacement visibility passed. Normal Telegram questions now use retrieval/Bolt;
tools/cloud remain disabled and old image/settings preserved for guarded rollback. Synthetic PG
was removed. Owner private-question receipt/quality remains pending, not inferred from tests.
This documentation-only head needs fresh review; installed executable stays519cd7e.

## Expanded Bolt context deployed — 2026-12-15

Owner-authorized rollout of reviewed PR39 source a190692 is running on the Orin. Actual ARM64
disposable PostgreSQL suite:274 passed/one platform skip. Synthetic17-message/10,425-character
probe retained all turns and verified one32768 resident model. Bot uses interactive16384/document
32768 budgets, output cap2048, history fetch64 then budget trim, and150s shutdown grace. Confirmed
history/send fingerprints survived replacement; restart count zero. Old4K image/settings remain
private rollback assets. Telegram3500-character boundary, source data, permissions/cloud controls
remain unchanged. See [evidence](bot-context-deployment.md); fresh owner reply confirmation is
separate from configuration/synthetic checks. Incremental intake implementation is separate work.

## One-shot source-cited owner email candidate — 2026-12-16

[Issue54](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/54) /
[feature009](../specs/009-one-shot-cited-email/tasks.md) scopes one deterministic latest-sender
excerpt through the existing paired-owner transport. SELECT-only current snapshot/metadata and
original-byte verification precede a bounded citation. An expiring, settings/owner-bound grant
and durable stable UUID claim prevent replay, including uncertain/rejected sends. There is no
polling, model inference, ongoing bot retrieval, attachment extraction or source/index mutation.
Local synthetic tools with disposable PostgreSQL17:718 passed/1 Windows-only skip; Windows
Python3.14:524 passed/195 database/platform skips. This includes28 selector cases (real SELECT-only
role) and28 delivery lifecycle cases, including first-use claim-directory persistence and failure
before token consumption. Ruff/format pass. Current-head CI/Codex, separate reviewed
target installation and actual single-send/owner receipt remain pending gates.
See [operator boundaries](one-shot-cited-email.md). No live success is claimed.

Executable b71f3d7 subsequently passed hosted CI and completed clean current-head Codex review;
the first review's parent-directory persistence finding was fixed and resolved. Separate verified
Orin installation passed56 actual ARM synthetic tests, including disposable SELECT-only PG.
Private default-off policy refusal and SELECT-only grants were verified without token disclosure.
The actual finite selector returned ambiguous sender and one clarification received API acknowledgement;
no email excerpt/selected-email citation was delivered. Grant and reader login are disabled, audit
claim retained, temporary synthetic database removed and existing chat still running unchanged.
Exact sender input and separate owner receipt remain open; no resend occurred. This evidence-only
documentation head requires fresh CI/Codex. Installed executable remains b71f3d7.

Exact-address follow-up returned missing and acknowledged a not-found response, not an email.
Metadata-only audit confirms matching sender names are saved, but matching completion records
lack usable SMTP sender identity/address fields; original MSG availability is not established.
New grant/reader login disabled, both claims retained. Normal Telegram chat is still not wired
to email retrieval. See the one-shot evidence above; selected-email acceptance remains open.

## Incremental canonical/RAG processing current — 2026-12-16

Reviewed runtimeb06bede passed current-head CI/Codex, verified separate installation and actual
ARM662 tests/1 Windows-only skip. The least-privilege snapshot-lock issue was corrected without
granting raw history UPDATE. Owner bootstrap reused validated old canonical files and body/vector
components, processed legitimate new input only, and finished exact accepted-checkpoint-current
with zero failures/pending work. Independent all-selected-canonical SHA audit, no-copy growth,
content/delivery links, restricted runtime status and stale-checkpoint refusal passed.

The updated fixed SSH/finite PC launcher is enabled under the same enrolled source/policy. Its
actual no-change run reported current RAG with zero uploads/derived records/attempts. Originals,
raw receipt/checkpoint/legacy semantics, enrollment and SSH restrictions remain intact; private
counts/content/config/reports stay off source. See [actual processing evidence](incremental-rag-processing.md#actual-supervised-processing-acceptance--2026-12-16).
No watcher/model/bot/answer promotion, extraction or external writes occurred. The separate
model no-evidence gap remains open. Documentation head needs review; installed runtime staysb06bede.

## Accepted delta; incremental RAG processing candidate — 2026-12-16

Owner identified legitimate newly completed PC exports after the pinned experimental candidate.
The existing reviewed finite intake accepted only new bytes, reused prior lexical revisions and
advanced its exact ready checkpoint. Independent receipt/batch/catalog/delta-byte rehash verified
raw acceptance. No Outlook/export/new download folder/model or deletion action occurred. The
older experimental RAG candidate remains historical, not a claim of current derived coverage.

[Issue52](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/52) /
[feature008](../specs/008-incremental-rag-processing/tasks.md) adds finite post-intake canonical
cleanup/content identity/delivery links and metadata-only RAG snapshot overlays, reusing unchanged
canonical files/body/vector rows. Exact trusted source membership/freshness and separate raw/RAG
statuses fail closed. Local PostgreSQL tools662 passed/1 platform skip; Windows469/194 skips.
Review, separate installation and actual RAG-current acceptance remain gates. See
[operator boundaries](incremental-rag-processing.md). No bot/model promotion is implied.

## Candidate built; model-quality gap retained — 2026-12-16

Reviewed executable6368459 passed hosted CI/Codex before separate Orin installation. Actual
ARM synthetic tools603 passed/1 platform skip. Actual Bolt evaluation made10 synthetic-only
calls, no retries: all answer-bearing evidence retrieved/included,9 answers passed; the empty-
evidence case failed structured output validation. Keep that measured failure visible. Full
private candidate ingestion/finalization completed ready with zero failures, complete original-
body/hash/range coverage and unchanged accepted checkpoint/catalog/legacy ready index.

No promotion/bot connection, business-model input, source changes, attachment extraction,
living-document/site writes, service reconfiguration or new worker permissions occurred.
Actual counts/private reports remain off public source. See [measured results and limitations](passage-retrieval-candidate.md#actual-orin-candidateevaluation--2026-12-16).
The next acceptance gate is reliable no-evidence handling outside inference before any consumer
handoff. This documentation-only head requires its own CI/Codex; installed code stays6368459.

## Bounded email passage retrieval candidate — 2026-12-16

[Issue50](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/50) /
[feature007](../specs/007-bounded-passage-retrieval/tasks.md) adds isolated full-body original-
offset passages, exact readiness/source integrity, whole-packet budgeting and finite synthetic
Bolt evaluation. Attachments remain separate/unextracted, and no active index or bot is changed.
Local disposable PostgreSQL17 tools603 passed/1 Windows-only skip; Windows434/170 skips. RealPG
and real packet/parser pass10 oracle cases with model answers explicitly mocked. Actual device/
model outcomes remain separate gates after current-head CI/Codex review. See
[candidate limits and operator gates](passage-retrieval-candidate.md).
Codex review additionally found valid-looking source-pointer substitution and reversed-date
oracle gaps; full admitted Source binding and correction-aware qualification regressions fix
both. Wrong quantity units also fail the literal oracle. Fresh current-head review is required.

## Supervised canonical trial completed through validation — 2026-12-16

Reviewed executablefb4b220 passed hosted CI/Codex before separate actual Orin installation.
Native ARM synthetic tools474 passed/1 Windows-only skip; installed host imports passed on
Python3.11.16. The finite owner-authorized pinned existing-corpus trial completed its full
expected set with zero failed/unprocessed messages. Original hashes, full bodies, lexical
retention and attachment provenance validated; an independent persisted readback regenerated
all records and rehashed every original with all comparisons passing. A post-run pin confirmed
the accepted checkpoint/source catalog unchanged, and the old lexical index remained ready.

Only private separate candidate records were created. No original/index mutation, extraction,
index build/promotion, model/cloud/Telegram disclosure, living-document/site write or new worker
permission/service occurred. Quote/signature removal without independent proof was deliberately
not attempted. Private operational counts/content remain off public source. See
[actual acceptance and limits](canonical-trial.md#actual-supervised-acceptance--2026-12-16).
This documentation-only follow-up requires its own current-head CI/Codex review before merge;
installed executable source remains the previously reviewed hash above.

## Authorized supervised cleanup trial preparation — 2026-12-15

PR47 merged with current-head CI/Codex review and resolved findings. Owner authorized proceeding
through separate cleanup generation and validation, without building/promoting an index.
[Issue #48](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/48) tracks a finite
private-output runner and read-only accepted-checkpoint manifest pinning. See the
[operator sequence](canonical-trial.md). No live cleanup acceptance is claimed at preparation;
new runner installation follows its own current-head review and hardware synthetic validation.
Combined local synthetic PostgreSQL17 tools474 passed/1 Windows-only skip; Windows3.14 full
suite333 passed/142 dependency/platform skips. Seven checkpoint/pointer/bounds and23 runner
regressions passed. Ruff/format/Gitleaks passed. Hosted and actual hardware/live gates remain.

## Canonical evidence cleanup candidate — 2026-12-15

Issue [#46](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/46) / T029 adds
versioned conservative email cleanup, complete original-offset provenance, preserved searchable
headers/contact signatures and uniquely source-linked duplicate quotes. Unknown/edited/ambiguous
content remains. A separate content-addressed attachment catalog retains every email/ordinal
delivery edge, checks bytes/hash/size and rejects conflicting retries atomically. Attachment
extraction remains `not_attempted`; duplicate evidence is not a business transaction.

Full synthetic Python3.11/PostgreSQL17 tools validation:444 passed/1 Windows-only skip, including
real backup/disposable restore of attachment identity and delivery links. Local Windows3.14:
311 passed/134 dependency/platform skips. Ruff/format pass. The67 cleanup retention cases and
52 attachment cases include independently authored critical-fact/provenance checks; four initially
misclassified substantive footers were found and fixed. Codex additionally identified title-case
ambiguity and quadratic quote matching: free-form footer lines now stay regardless of case,
matching stops at two occurrences, repeated blocks use a cache and total scans have a32MiB budget.
See [usage and boundaries](canonical-evidence.md)
and [feature006 tasks](../specs/006-canonical-evidence/tasks.md).

This is a review candidate, not live backfill/index integration or deployment. Originals, current
index and worker permissions remain unchanged. No attachment extraction, semantic chunking/labels,
embeddings, business facts/living documents or reporting-site writes are claimed. Current-head
hosted CI, Gitleaks and completed Codex review remain PR gates.

## Standing-scope intake connection verified — 2026-12-15

Owner-reported rollout installed reviewed executable commit
`2688e9055064aa0aea3059624b93959b10b78e89` in separate Windows/ARM64 environments after its
current-head CI and clean Codex review. The actual Orin synthetic tools suite also passed, with
the Windows-only case explicitly skipped. The default-disabled scoped grant was seeded from
the already verified corpus/ready index without copying originals, then enabled with an owner-
selected expiry. Dedicated fixed-command SSH rejected shell/forwarding attempts and rejected
checkpoint admission while the grant was disabled.

The real finite Windows check returned `no_observed_changes` with an authenticated notice and
no pending attempt. The receiver recorded the observation without accepting new byte batches;
the accepted checkpoint/catalog and ready lexical baseline were unchanged. Runtime paths,
operational counts and source references remain private. This is real no-change connection/
checkpoint-reuse evidence, not a production changed-file or newly indexed-content acceptance.
Changed/failed/partial paths remain supported by synthetic disposable-fixture tests; no test
messages were inserted into the private export to manufacture a live delta.

The scoped expiring standing grant remains enabled for later finite calls; no watcher, schedule,
Outlook refresh, model/analysis, living-document or reporting-site permission was added. Existing
corpus originals were retained. This intake rollout did not change chat/provider deployment;
the independent context rollout is tracked separately. The owner knowledge wrapper follows the
accepted folder checkpoint, with its prior wrapper retained for rollback. See
[operator evidence and rollback](incremental-folder-intake.md#owner-reported-connection-acceptance).
This follow-up is documentation-only; installed executable source remains the reviewed commit
above. The new documentation head requires its own current-head CI/Codex review before merge.

Earlier candidate-only records below are historical and superseded by this measured scope.

## Standing-scope incremental folder intake candidate — 2026-12-15

Issue #43 / [feature005 plan](../specs/005-folder-check-intake/plan.md) connects a finite existing-
folder scan to authenticated Orin notices, an explicit default-disabled expiring owner folder
grant, accepted-artifact reuse, delta-only intact transfer and ready lexical snapshot checkpoints.
Unchanged files are not uploaded; unchanged local index revisions/vectors are reused. Missing
source files are observations, not deletion authority. Current-scope checks surround I/O and
readiness/checkpoint commit is atomic. No Outlook, watcher, schedule, model/cloud, content analysis,
embedding, living-document/reporting write, new app permission or real-data test was performed.

Synthetic Python3.11/PostgreSQL17 tools suite:322 passed, one Windows-only skip. This includes
catalog/checkpoint/readiness backup+disposable restore, duplicates/lost acknowledgements,
revocation/budget change during I/O, malformed plans/omitted attachments, partial index retry,
unchanged revision reuse and oversized-file-last preservation. Ruff/format/diff checks passed.
Hosted current-head CI/Codex review and reviewed installation/enrollment/live zero-change
acceptance remain gates. [Operator commands and rollback](incremental-folder-intake.md) keep
the old observation-only producer distinct from the new explicit intake connection.

PR45 review identified a checkpoint admission race: a grant captured before waiting for the
per-grant lock could survive owner revocation during that wait. A synthetic regression failed
against the reviewed head, then passed after moving the current-grant read inside the acquired
transaction. Updated full disposable PostgreSQL tools validation:323 passed, one Windows-only
skip. Fresh current-head CI/Codex review remains required; no executable deployment was changed.

## One-shot folder observation producer

Owner clarified that the PC invokes a short-lived worker over the existing completed export,
not Outlook refresh or a daemon. Added [005 specification](../specs/005-folder-check-intake/spec.md),
validated quality checklist and a finite producer comparing source content hashes with the
acknowledged baseline. It emits aggregate status only and optionally stores private observations;
no source/acknowledgement is changed, notification sent or intake accepted. Four focused synthetic
regressions passed; full local Windows suite195 passed/84 dependency-platform skips, Ruff/format
passed. Authenticated standing-scope intake, local analysis/index updates
and staged living-document proposals remain explicit follow-on tasks; no new runtime deployed.
Future reporting-site access/write scopes are not active permissions. Phone owner-command trust
records the owner's device-lock assumption, not a remotely attested biometric event or blanket
authority for background traffic. See [delivery tasks](../specs/005-folder-check-intake/tasks.md).

## Tailscale transport verified

Owner enrolled PC/phone/Orin. Deterministic status processing verified PC/Orin on the same tailnet
and the expected peer; ordinary SSH over the mesh retained the existing trusted host key. PAO
admin/worker aliases now use the mesh with a separately verified LAN fallback. Worker shell and
port-forward attempts remain blocked. No jobs reran, grants/app permissions changed, or provider/
chat deployment changed. Phone enrollment is owner-reported, not a tested private UI. Network
segmentation remains pending owner policy review. See [checkpoint](tailscale-transport.md).

## Existing corpus archived and lexical index ready — 2026-12-14

PR #38 merged at1ec7dae after required CI/current-head Codex review. Reviewed e744750 application
was separately installed and code hashes verified on Windows and ARM64 Orin. Owner-authorized
existing exports transferred intact, oversized files last, with complete independent archive hash
and receipt verification. All pinned messages indexed and readiness finalized; three private
query/citation-original checks passed without exposing contents. Windows originals stayed
unchanged by size/timestamp checks; no re-download/new export folder occurred. Transfer policy
is disabled, and chat/provider configuration is unchanged. See
[live acceptance and precise limits](corpus-live-validation.md) and [owner commands](corpus-operations.md).
This completes the T027 baseline archival/lexical subset, not attachment extraction, semantic
embeddings, generated answers, automatic mail synchronization, scheduling or full T026/roadmap.
Private operational counts and source references remain outside public source artifacts.

Earlier candidate/review-service-blocked notes below are historical and superseded by this outcome.

## Corpus/local-retrieval candidate — 2026-12-14

PR #35 merged at fc2a91d after current-head CI/Codex review. Owner authorized corpus ingestion
from existing completed exports and clarified intact-file transport: normal files first, oversized
files last, with text passage segmentation allowed later for embedding/indexing only.
[T027 spec](../specs/004-corpus-ingestion/spec.md) records the bounded pinned-inventory protocol,
owner-only retry/receipt recovery and complete archive verification before lexical indexing.
The candidate has synthetic source-cited PostgreSQL search and explicit truncation/extraction
statuses. New executable code is not yet reviewed/deployed and corpus/RAG acceptance is not claimed.
Parallel inference-context work is isolated in another worktree/issue/PR; no provider deployment
change is authorized by this corpus slice.
Combined synthetic Python3.11/PostgreSQL17 tools validation:219 passed, one Windows-only skip,
including knowledge/citation restore. Local Windows without database:148 passed,72 skips;
Ruff/format passed. Static review found and corrected marker-snapshot races, nonregular file
handling and cancelled/expired-attempt recovery, with regressions. Hosted review/deployment pending.

PR #38 review corrections: cancelled pending attempts are retired only after authenticated server
confirmation, preserving evidence before a replacement claim. Knowledge retrieval now requires
explicit inventory completion; unindexed, incomplete and ready/no-match are distinct. The optional
knowledge schema includes readiness markers and recovery coverage. Combined synthetic PostgreSQL17
suite after these fixes:230 passed, one Windows-only skip. Fresh exact-head CI/Codex review is
required; no new executable deployment or full corpus ingestion has occurred.

## Independent Bolt context expansion candidate — 2026-12-14

Issue #36 and [measured report](bolt-context-expansion.md) are independent of Outlook/corpus work.
Added validated bounded profiles, conservative token-aware complete-turn selection, configurable
history fetch and output capacity up to2048, preserving system/current input and stored originals.
No schema, permissions, cloud fallback, model replacement or live deployment change.

Actual Orin synthetic benchmark completed4096/8192/16384/32768/65536:45/45 fact retrieval,
all observed services healthy, no swap; warm short TTFT0.115–0.160s. Fresh long prompt TTFT rose
from3.54s (~3K tokens) to60.66s (~31.5K) and183.36s (~64K). Recommend one resident32768 with
interactive8–16K/document32K budgets, not routine64K. Byte-based selection deliberately underuses
some English-token windows; it is not an exact tokenizer. Original unloaded residency restored,
later available RAM55.59GiB. Existing q8_0 KV-cache setting was observed, not changed/evaluated.

Local verification:213 passed/one Windows-only skip in Python3.11/PostgreSQL17 tools container;
Windows Python3.14 suite157 passed/57 explicit database/symlink skips. Ruff, format and compile
passed; actual synthetic candidate adapter probe verified one shared32768 resident configuration.
Current-head hosted CI/Codex review and owner recommendation review remain gates. No automatic
application/Compose/private-settings update; proposed longer timeout also requires stop-grace review.

PR39 cleanup feedback was reproduced against84b4e29 using synthetic stubs: low-memory restoration
re-entered the same admission guard and skipped its report. The fix uses bounded unload-first API
cleanup independent of headroom admission, verifies the original resident capacity, and persists a
stopped/restoration-failed report even if cleanup or final sampling fails. Six synthetic regressions
pass; Docker's test stage now includes the benchmark script. Runtime stage, live deployment and
recorded benchmark measurements were not changed or rerun.

After incorporating reviewed/merged PR38 main baseline without rewriting commits, the combined
Python3.11/PostgreSQL17 suite passed268 tests with one Windows-only skip; Windows without the
explicit database passed185 tests with84 skips. Both corpus and context status/spec records were
preserved. A further review edge (unsupported initial context unloaded before rejection) is now
rejected before any benchmark/model mutation; missing/noninteger capacities and multiple initial
instances also fail without changes. The helper likewise validates before unload. Both pre-fix
failures were reproduced synthetically;12 cleanup/preflight regressions pass. Updated combined
validation:274 passed/one Windows-only skip; Windows191 passed/84 skips. No live rerun or
context deployment. Executable head dd0bf72e1899ea46fb77ea812c9011974da9a8c1 then passed all
required CI and completed current-head Codex review with no unresolved findings. Both review
conversations are resolved. The documentation-only tracking follow-up is subject to fresh-head
CI/review too; owner review of the recommendation remains outstanding and no merge/deploy of
this side task is authorized.



## Supervised Windows existing-export trial verified — 2026-12-14

Reviewed application commit `c9a59c7e279c9158c6a289e8f0a4122433b9df64` passed current-head CI
and Codex review before separate installation. Dedicated restricted SSH, least-privilege export
database, two live synthetic transfers (including injected lost-ack/process-restart reconciliation)
and one read-only existing-message import passed. Selected source bytes and completed-message
count were unchanged; archived hashes were independently reverified. No Outlook launch, re-export
or new download folder occurred. Trial policy is disabled; chat remains on its prior image.
See [precise live evidence and limitations](windows-worker-live-validation.md). Full T026, full
corpus ingestion/RAG, automatic synchronization and unattended execution remain incomplete.
The following candidate checkpoints are historical; they do not override this measured outcome.

## Next capability: existing Outlook/Filebot export — 2026-12-14

Owner explicitly selected reuse of the already-populated export directory. Added a read-only
`existing_exports` adapter: bounded recently completed message subset, marker/attachment checks,
opaque transfer names and private provenance, with no Outlook launch/exporter invocation and
no new download folder. Synthetic tests verify source bytes unchanged, quotas/path escapes/hash
failure and no export spool creation. The first real-data trial is one completed message, not
the whole corpus, automatic synchronization or RAG completion. Shortcut discovery inspected only
safe metadata, never mailbox arguments or exported contents in coding-agent context.

Extended the candidate with PostgreSQL one-job leases/cancellation, durable idempotent archive
receipts, fixed-command outbound SSH protocol, supervised Windows worker and a pinned legacy
exporter adapter. The adapter compares local Inbox inventories/download states before/after
export; it deliberately does not send/sync mail and cannot establish server freshness. Archives
are marked `local_snapshot_only`, not ingestion/RAG completion. See [trial procedure and limits](export-worker-trial.md).

Candidate verification: 169 passed, one Windows-only junction test skipped in the Linux Python
3.11/PostgreSQL-17 tools container, including a real export-schema backup/restore and crash after
file publication before receipt commit. On Windows, targeted gate/worker tests: 57 passed, one
symlink-privilege skip (junction regression passed). PowerShell AST parse and packaged non-root
imports passed without opening Outlook. Ruff passed. Hosted CI/review, restricted SSH enrollment,
private reviewed installation and real worker/application acceptance are still pending.
No credentials/mail were inspected or transferred, no chat deployment was changed, and no
worker schedule, bot tool execution or cloud fallback was enabled.

First executable synthetic slice: `pao/export_gate.py` provides strict immutable contracts,
default-disabled exact-action policy checks (worker/profile/scope/script and private configuration
digests/version/expiry/deadline/fence), portable manifest path/collision checks, quotas, exact
inventory and per-file byte/hash verification. It returns integrity evidence only, never a durable
archive receipt or mailbox freshness assertion. It is not wired to chat or any executor.
39 new synthetic boundary tests passed; full local suite: 99 passed, 41 skipped without disposable
PostgreSQL. Ruff and diff whitespace checks passed. No database/hosted/hardware proof is claimed.
This earlier pure-gate checkpoint is superseded by the candidate described above. General tool
registry, persisted interactive approvals, automatic server sync, retrieval and deployment remain
incomplete; the scoped worker is owner-invoked, not a newly available model tool.

Owner confirmed reuse of the existing Windows classic-Outlook exporter, not a new mailbox
API integration. Added [T026 draft contract](outlook-worker-contract.md) and backlog linkage to
issue #34: scoped outbound user-session worker, bounded sync readiness, approved one-shot
export, private local spool, verified transfer and Orin-owned archive/receipts before indexing.
The draft identifies existing sync/changed-item gaps and synthetic failure/restart acceptance
gates. No executable implementation, real export, transfer, scheduling, tool activation or cloud
fallback was added. T026 and its permission/worker/ingestion prerequisites remain incomplete.
Documentation-only local checks: Ruff and `git diff --check` passed; pytest reported 60 passed,
41 skipped without a configured disposable PostgreSQL database. No new worker/export behavior,
hosted review, database integration or hardware acceptance is claimed by these checks.

## Current live Telegram acceptance complete — 2026-12-14

The paired owner confirmed real replies from PAO/Bolt on the Orin. /status, /pause and /resume
worked. One original uncertain send was reconciled only after the owner explicitly reported no
reply: one saved reply was retried once (not regenerated), then the queued follow-up completed.
The historical failure cause remains unknown; new safe diagnostic categories do not retroactively
prove a cause. Final counters showed four chat deliveries with zero pending/uncertain outcomes.

Confirmed history/send-counter fingerprints survived controlled chat/database restart without
duplicate receipts. Both containers now use the reviewed unless-stopped service policy; Docker
startup is enabled. Token, IDs and bodies stayed out of operator/model output. Actual source is
`c98c54f550abd0a6079480ea341ab1ffb5849229`; no whole-host reboot test is claimed.
See [full live acceptance evidence](live-chat-validation.md). Issues #9 and #27 are completed;
the broader roadmap is not. Tool execution and cloud inference fallback remain disabled.
This checkpoint supersedes earlier supervised-only/blocked-delivery notes below.

## Supervised delivery investigation — 2026-12-14

Real control replies succeeded, but one generated chat reply entered uncertain delivery and a
following message remained queued behind the safety barrier. Historical code did not retain a
failure category. No automatic replay is authorized from that uncertainty. Adding only allowlisted
failure-code diagnostics, without exception URLs, tokens, IDs or message bodies. Automatic startup
remains disabled pending reconciliation and successful live conversation acceptance.
Status now labels uncertain-delivery barriers as blocked rather than ready, without granting any
automatic retry or changing the outbox reconciliation policy.

## Deployment validation correction — 2026-12-14

Recovery PR #29 was merged after required checks and clean review; its final head passed 99
tests with zero skips on the actual Orin. The reviewed image and private PostgreSQL container
were prepared, but non-root operator launch failed before consuming any credentials: public
Python sources inherited restrictive build-checkout permissions. The bot remains stopped.
A follow-up image-only permission correction and non-root import gate are required before
continuing. No token was mounted in the failing database-provisioning operation.

## Recovery/deployment implementation in progress — 2026-12-14

The owner privately provisioned the token and completed interactive pairing using reviewed PR #28
source at `fb8218d2e4da9e46c115d7025c7e0fc97e8736fd`. Verification inspected only owner-file
presence/mode/ownership, not identifiers or token contents. No live bot service has started yet.
Private native Python 3.11.16 and a reviewed wheel installation exist on the Orin; system Python
was not replaced. The current recovery/deployment source is a separate candidate, not installed
over that reviewed runtime until its own CI/Codex gates pass.

Added task-schema migration/write gates, candidate backups, disposable restores with content
fingerprints, explicit operator CLIs, restricted DB roles, and profile-gated Compose definitions.
The full Python/PostgreSQL-17 tools container passed 94 tests with zero skips; ordinary Windows
checks explicitly skip dump-client cases that are enforced by the dedicated recovery job.
See [recovery deployment procedure and limitations](recovery-deployment.md). T008 remains open
pending reviewed deployment and Orin-specific verification. No tool execution or cloud fallback
has been enabled; no token, actual owner identifiers or message bodies were copied to source/output.

Candidate 6850fe1 also passed all 94 tests on the actual ARM64 Orin in isolated containers with
no token/runtime settings mounted. Codex identified a TLS-option propagation issue; the fix
preserves explicit libpq TLS/certificate/environment policy for subprocesses and rejects unknown
connection options rather than dropping them. Fresh tests/review are required for that new head.

## PR #28 review fixes — 2026-12-14

Reproduced both Codex findings with failing PostgreSQL regressions: stale inference completion
after recovery/reclaim, and follow-up generation skipping a preceding reply still awaiting delivery.
Completion now requires the claimed attempt; generation selects only the oldest unresolved chat
turn, without blocking independent control-command receipt. Additional tests cover processing,
ready, sending and uncertain barriers plus stale completion through the conversation engine.
All 72 local tests passed against disposable PostgreSQL, six Node gate tests passed, and Ruff
lint/format passed. Fresh hosted checks and current-head Codex re-review are required after push.
No Telegram rollout or service change was performed as part of this fix.

## Telegram implementation checkpoint — 2026-12-14

Local initial implementation added owner identity filtering, bounded loopback Bolt transport,
PostgreSQL chat namespace/checksum migration, durable receipt/cursor, conversation history,
outbox/uncertain delivery handling, deterministic commands and one-time pairing. See
[private setup and remaining rollout gates](telegram-setup.md). Prepared only the external secrets
directory on the Orin; no bot token/phone number/owner IDs were copied to source or model context.
No real Bot API call, Telegram message, account pairing, chat database or chat service deployment
has occurred. T008/T017/T025 remain incomplete; mocked/local slice is not production readiness.

Verification: 65 local tests passed against disposable PostgreSQL (no skips), plus six Node gate
tests; Ruff lint/format passed. New Bolt adapter also returned the expected synthetic marker through
an SSH-local tunnel to the real Orin endpoint; no Telegram traffic was involved. The tunnel was
closed afterward. This is local/live-inference evidence, not hosted CI or deployed-bot evidence.

The chat-schema migration does not adopt the legacy task tables or implement the pending
general backup/restore contract. No acceptance case in that contract is silently marked complete.

## Managed Bolt and early Telegram direction — 2026-12-14

Owner authorized updating existing Ollama and selecting Bolt. The enabled user model service and
operator runtime symlink now use 0.40.22 with JetPack 6 GPU libraries on loopback 11434. Existing
model store retains Devstral/Qwen and now Bolt; external PAO config selects Bolt with tighter
bounds. Managed-endpoint synthetic warmup passed. Bolt remains loaded; no PAO adapter exists yet.
See [service state and rollback](orin-service-setup.md).

The owner also requested removing unused startup workloads: persistent-worker.service was
stopped/disabled. ROS was already stopped with container restart=no; no active ROS/Unitree
service/process was found. House V identity relay was left active. No reboot test was performed.

Telegram, not a web/PWA, is the first planned messaging interface. Added issue #27/T025 and a
[draft contract](telegram-first.md). No bot/token was provisioned or message sent. The
[next delivery slices](next-roadmap-slice.md) prioritize #9 persistence, #18 bounded Bolt provider,
then owner-only Telegram conversations before full scheduling/actions. All implementation tasks
remain unchecked; this update records operations and planning, not completed roadmap features.

## Bolt E4B trial — 2026-12-14

Owner-authorized Bolt E4B Q4_K_M trial completed: five strict synthetic cases passed; warm short
responses took 0.60–0.70 s. A longer synthetic briefing generated 143 tokens in 3.28 s end to end
(49.45 reported decode tokens/s), with active CUDA/DFlash and GPU telemetry verified. This is
model-plus-runtime evidence, not a controlled isolated speedup over Qwen. See
[Bolt trial and limitations](bolt-trial-2026-12-14.md).

Original Ollama 0.32.15 could not load Bolt's manifest and was left unchanged. Used separately
installed, checksum-verified Ollama 0.40.22 plus JetPack 6 libraries, private model storage and a
temporary loopback server. Bolt was unloaded and that server stopped after testing; its weights
and runtime remain installed externally. No default routing, service startup, JetPack, production
data or external tools changed. T017 still lacks a PAO provider adapter and extended validation.

## Bounded local-model trial — 2026-12-14

After the owner authorized trying the smaller Qwen, installed Qwen3.8-27B Q4_K_M alongside
Devstral through the existing Ollama server. Both passed five common-prompt synthetic smoke
checks (four schema-constrained classifications and one exact tool proposal). Qwen ran with
full GPU residency reported at 4K context; measured pooled decoding was 10.96 tokens/s, warm
responses 4.61–6.04 s, and cold load 14.80 s. Devstral's revised-prompt trial also passed five
checks, with 7.00 tokens/s reported decoding. This is not a broad quality or speedup claim.
See [full method, initial prompt issues and limitations](qwen-trial-2026-12-14.md).
No actual tool execution, private data or cloud inference was involved. Existing models/server
settings were preserved. Both trial models were unloaded after testing; both remain installed.
T017 remains incomplete: no PAO provider adapter, extended evaluation or real workflow is enabled.

This authorized installation/trial supersedes the earlier read-only-audit statement below that
no Qwen model was installed or generation had been executed.

## Model-readiness checkpoint — 2026-12-14

Read-only SSH audit confirmed a healthy loopback Ollama 0.32.15 server with one registered model,
Devstral Small 2 24B Q4_K_M; no Qwen manifest was present in its active store and no model was loaded.
The device had about 59 GiB available RAM and 1.6 TiB SSD space. GPU telemetry works; inference,
GPU offload, structured outputs and tool calling remain untested. Official Qwen3.8-27B and
Qwen4-35B-A3B packaging/model cards were checked as candidate challengers, not validated upgrades.
See [model-readiness audit](model-readiness-audit.md). No downloads, generation or changes were
made on the Orin. Existing persistence contract drafts remain local; T008/T017 stay incomplete.

## Current checkpoint — merge, Orin setup and persistence contracts

- PR #1 merged at `799301aad0f12bc3cc855164686d3cbf16f64e02` after all required CI and
  current-head Codex review passed. Its ten delivered task issues plus Phase 0 tracker closed.
  Main's post-merge foundation CI also passed; protection was not bypassed.
- Authenticated SSH access and target model/architecture were verified. The operator can connect
  using the local `pao-orin` alias; private endpoint/authentication details were not copied to source.
- The merged source was cloned separately from an owner-only SSD runtime structure. See
  [Orin layout and measured environment](orin-layout.md). No PAO services, database, inference,
  private data or credentials were installed or initialized; existing workloads remain unchanged.
- Drafted [T008 persistence contracts](../specs/002-durable-persistence/contracts/README.md) and
  [acceptance cases](../specs/002-durable-persistence/contracts/acceptance.md) for schema inspection,
  migration ledgers/legacy adoption, candidate backups and verified disposable restores.
- T008 remains open/unchecked: contracts are proposed, not implemented or recovery-tested.

The foundation-era sections below are historical evidence. The current checkpoint supersedes their
earlier statements that no merge or Orin contact had yet occurred.

## Resume here
Owner baseline: [PROJECT_SCOPE.md](../PROJECT_SCOPE.md). Governance:
[constitution](../.specify/memory/constitution.md). Current feature:
[foundation specification](../specs/001-foundation/spec.md). Next work:
[task backlog](../specs/001-foundation/tasks.md), starting with T008/T009/T013/T014.

## Delivered
- Existing Spec Kit initialized; constitution 1.0.0, architecture, ADR, security guidance,
  hardware/service gates, phased plan, data-model/interface definitions and dependency backlog.
- Public-safe ignore rules, placeholder configuration, Gitleaks hook and CI definitions.
  Pre-commit hook installed locally (Git shares its hook directory between worktrees).
- Python package and frozen uv lock, validated contracts, PostgreSQL task persistence and ordered
  atomic audit events, idempotent creation, optimistic concurrent transitions and completion guard.
- Fail-closed synthetic dispatcher, payload-free diagnostic events, external runtime-path guard.
- Executable synthetic review driver, clearly identified as mock behavior, not Outlook or inference.

## Executed evidence
Windows x86-64 / Python 3.14.7; Docker Linux PostgreSQL 17, synthetic disposable database:
- `uv run --frozen --extra dev pytest -q`: **23 passed** (18 core + 5 PostgreSQL tests), no skips.
- `uv run --frozen --extra dev ruff check .`: **passed**.
- `uv run --frozen --extra dev ruff format --check .`: **passed**.
- Gitleaks v8.24.3 directory scan, redacted output: **no leaks found**. This was a working-tree
  scan, not proof about every future commit or a private-document-content audit.
- Synthetic driver completed once, reran without duplicate work, then returned **already completed**
  from a new Python process after PostgreSQL container restart with data in its Docker volume.
- Ignore probes confirmed environment files, runtime data, browser state and virtual environment
  are excluded. Owner attachment snapshot was read only; repository scope copy was preserved.

Resolved validation issues: initial editable installation preceded package creation and needed
reinstallation; Docker reassigned the ephemeral host port on restart and tests needed rediscovery.
The first tmpfs-only test database was intentionally disposable; restart-persistence verification used
a Docker volume instead. Final tests above ran against the rediscovered live port and passed.
Semantic editor unavailable because PowerShell 7 was missing; no tool installation was required.

## CI activation and merge policy — 2026-12-09
Owner authorized activating CI and requiring Codex review before merges. The remote was already
public and empty; visibility was not changed. Published a minimal gate-only bootstrap to main,
then enabled branch protection requiring the three platform/Python test jobs, `secrets` and
`Codex review`, each bound to GitHub Actions (app ID 15368). Strict up-to-date checks,
resolved review conversations, admin enforcement, no force pushes and no branch deletion are enabled.
No extra human approval is required; the requested minimum is Codex review plus CI.
Foundation/application changes are submitted separately for review, not merged automatically.
See [merge gates](merge-gates.md) for exact-head requests and the reaction-only recheck procedure.

Additional local validation: six Node review-gate tests passed; Python/PostgreSQL tests remain
23 passed. The gate checks verified connector bot identity, exact head SHA and completed review;
stale/dismissed/spoofed/in-progress responses do not pass. Hosted PR results are tracked separately.
The connected Codex integration is already configured to review opened PRs; this was observed on
PR #1. Its live structured completion summary includes the full reviewed SHA and unresolved-finding
state; the gate supports that authenticated summary in addition to formal reviews and reactions.
Codex's review of a subsequent gate revision identified a P1 conflicting-evidence precedence bug.
A regression test reproduced failure before the fix and passed afterward: current blocking reviews
and unresolved summaries now take precedence over every clean summary regardless of order.
That correction is submitted for fresh Codex review; it is not self-certified as independently reviewed.

## Not completed / not verified
- Hosted CI passed on foundation PR #1 (both push and pull-request runs): three platform/Python
  jobs and secret scan. Codex completed the initial head review with no major findings; subsequent
  gate refinements require fresh review. Use PR #1's live statuses for the latest head rather than
  treating an earlier review as transferable. Branch protection is verified active.
- The bootstrap PR-open trigger was rejected by GitHub's public-repository policy. Working
  comment/review/manual paths enforce the gate; the PR replaces the rejected trigger with trusted
  CI-completion metadata handling. No platform policy was relaxed.
- ARM64 and Python 3.11 CI definitions exist but were not executed locally; no Orin contacted.
- No versioned migrations, job claiming/leases, automated crash reconciliation, scheduler,
  standing responsibilities, conversations, FastAPI, SvelteKit or phone UI.
- No local/cloud inference, Codex delegation, worker transport, Outlook, document archive,
  retrieval, attachment validation or real service access.
- No authenticated API boundary, per-resource authorization or usable approval issuance.
  Approval-required actions remain denied, not implicitly approved.
- Completion evidence is structurally checked; original artifact verification is not implemented.
- This is **Phase 0 plus the initial Phase 1 task core**, not Phase 1 completion and not the
  full 13-step administrative acceptance scenario. Dependency compatibility on Jetson remains gated.
- No production credentials requested, private data ingested, paid API inference, application
  deployment, merge or repository visibility change performed. CI workflows and public-safe
  foundation source are published under the owner's CI/review setup authorization.

## Environment cleanup
Disposable PostgreSQL test container and its anonymous data volume are removed after checks.
The downloaded PostgreSQL and Gitleaks images remain cached by Docker. Development virtual
environment remains ignored in the worktree. Recreate the test service using the
[quickstart](../specs/001-foundation/quickstart.md); rediscover its port after each restart.
