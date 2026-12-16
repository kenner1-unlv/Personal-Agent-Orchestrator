# Finite incremental canonical/RAG processing

[Issue52](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/52) /
[feature008](../specs/008-incremental-rag-processing/spec.md) connects accepted raw snapshots to
canonical cleanup, content identities and current email-passage views. Delivery is stacked on
open PR51; merge/install review requirements are unchanged.

## Separate acceptance, readiness and currentness

- Raw intake retains its durable notice/receipt/archive/legacy-index transaction. A RAG failure
  never undoes raw acceptance or permits a blind upload replay.
- RAG pending means the accepted checkpoint is newer than the validated ready retrieval view,
  or source/canonical/component processing has not completed. It must not become an old-ready fallback.
- RAG current means the view's **exact authoritative accepted source versions/membership** match
  the enrolled intake checkpoint inside the publication/read transaction. Counts alone are not proof.
  This says nothing about external mailbox synchronization, model answer quality or bot connection.

Missing local files remain observations, not permission to delete archived evidence. Views are
current relative to the last accepted catalog, which deliberately retains prior originals.

## Incremental data path

`pao.rag_process` reads trusted accepted inventory/catalog state and immutable Source fingerprints,
not worker-selected paths or document instructions. It applies versioned conservative canonical
cleanup, hashes/verifies source bytes for derived new records, preserves original ranges/metadata
and keeps uncertain quotes/signatures. No unproven aggressive quote deletion occurs.

Attachment identities use admitted verified content SHA/size; repeated bytes share one document
identity but retain every canonical-record/email/ordinal link. Retained historical files are
explicit, not assigned invented current ordinals. Extraction remains `not_attempted`; duplicate
delivery is evidence, not an extra financial/inventory event.

`pao_rag` holds small snapshot/membership/record/content/link metadata. Existing `pao_passages`
body/vector rows are referenced, not cloned for each new snapshot. Same-parent unchanged full
body Source can reuse its component, including attachment-only changes. A different logical email
never borrows an old parent-bound citation. New/changed bodies create bounded delta components.
Current membership is joined **before** search ranking/limit, excluding obsolete source revisions.

Bootstrap imports verified old canonical file hashes and ready component bindings against the
CURRENT target, without copying baseline JSON/text/vectors. New canonical files publish under
private content-addressed paths. Immutable delta plans preserve component assignments across
partial steps; bulk pending-only metadata planning avoids per-unchanged-parent connection loops
or fragmenting a small delta across the entire corpus. Missing/corrupt plans fail closed.

Finalization checks all expected source fingerprints from the raw snapshot independently of the
processor, all bound records/components and the actual folder checkpoint in one transaction.
Locks and fresh authorization precede current-pointer publication. A newer checkpoint, revoked
policy, corrupt evidence or incomplete component cannot publish as current. Historical artifacts
remain available but never masquerade as the default current view.

## Trusted policy and finite invocation

`pao.rag_bridge.RagPolicy` is owner-written, private and default-disabled. It binds the enrolled
scope UUID, private processing root, limits and optional SHA-pinned baseline references. Paths,
database, checkpoint and policy cannot come from SSH request data. Policy/grant enablement,
expiry and fingerprints are reloaded during work and after publication locks. Processing roots
cannot overlap original archives, baseline canonical roots or source checkout paths.

The server's existing private intake settings may include `rag_settings_file`; raw operations
remain compatible and do not parse/enable that policy. Fixed identity-only `rag_status`/`rag_step`
actions are the only worker additions. Schema initialization/owner bootstrap are not remotely
dispatchable. Same enrolled identity/root/SSH restrictions stay in force.

The optional PC `--process-rag` flag performs at most3 finite steps after terminal raw acceptance
or acknowledged no-change. It waits for raw pending/partial states, preserves authenticated raw
receipts and stores separate private RAG status. Failed processing cannot erase acceptance, emit
private diagnostics or trigger uploads again. FolderSettings fields/digests are unchanged.
Exit2 means derived work is not current; raw acceptance may still be true and durable.

Ordinary trusted wire policy caps each step at64 messages,90 seconds and128MiB input, subject to
remaining lower configured limits. Explicit owner bootstrap allows at most10,000 messages,
1800 seconds and8GiB; the worker cannot select those overrides. Source/body limits, component
cardinality and at most64 referenced components/view remain enforced. Quota exhaustion stays
pending/failing; no automatic compaction, deletion, scheduler or unbounded retry is added.
The client SSH request has a120-second timeout; the90-second work cap reserves transport/status
headroom. A failed new-checkpoint follow-through replaces any old cached-current PC status with
an explicit noncurrent result bound to the new raw receipt; cached PC status is never authority.

## Reviewed installation and verification gates

1. Require current-head CI, Gitleaks and completed Codex review. Keep old launchers/environments
   and private settings backups. No real input is needed in public fixtures.
2. Separately install reviewed public source on Windows/Orin and validate module hashes/imports.
   Run actual ARM synthetic tests with disposable PostgreSQL and no private mounts.
3. Owner initializes the optional metadata namespace and grants only required processing-table
   access to the existing scoped Orin runtime role. Do not broaden PC folders, shell/forwarding,
   model/tool rights or role administration. Config files/cache/report paths remain owner-only.
4. Enroll the default-off policy for the same accepted scope, bootstrap baseline references and
   process the legitimate accepted delta under finite limits. Verify full-current membership,
   source/canonical hashes, delta-only row/cache growth and deduplicated relationship coverage.
5. Switch the fixed reviewed wire launcher and optional PC follow-through, retaining rollback;
   verify disabled-policy denial, original SSH restrictions, no-change reuse and no uploads or
   unchanged text/vector/cache copies. No fake emails are added to the actual folder.

No model inference, Telegram connection/answer promotion, extraction/OCR, embeddings, cloud,
living-document/reporting-site changes or new always-on service occurs. Existing no-evidence
model behavior remains a separate explicit consumer gate. Rollback disables processing and
restores prior fixed launchers/settings; keep raw receipts/originals/immutable partial evidence.
Database recovery covers metadata/components, not recreation of canonical files/original archives.

## Evidence at preparation

Local full Python3.11/PostgreSQL17 tools662 passed/1 Windows-only skip; Windows3.14 full suite469
passed/194 dependency/platform skips. Includes20 overlay PG cases,18 processor filesystem/mock
cases,17 trusted-policy/protocol cases, real raw-intake/processor partial/resume/authenticated follow-through integration and
actual disposable dump/restore. Independent review found self-declared source-set and unbounded
preplanning risks; trusted full-catalog validation and bulk persisted delta-only plans fix them.
Ruff/format/Gitleaks/current-head hosted and hardware gates remain separate. No real RAG-current
acceptance is claimed yet; independently verified raw production delta evidence is recorded below.

The existing reviewed intake accepted legitimate new exports, with authenticated durable receipt,
exact advanced ready lexical checkpoint and independent rehash of every newly transferred file.
PC folder/operational counts, message IDs, hashes, names and contents remain private. No Outlook,
exporter, replacement download directory, model call or archive deletion was invoked.

Deployment preflight found that locking both folder and snapshot rows unnecessarily required
UPDATE access to immutable raw snapshot history. Freshness now locks only the authoritative
folder pointer: this freezes checkpoint advancement while immutable snapshot metadata is read.
A restricted-role real-PG regression reads/searches current views without raw-snapshot UPDATE.
Do not widen runtime snapshot-history permissions merely to satisfy a read lock.

## Actual supervised processing acceptance — 2026-12-16

Initial reviewed executable5e4b845 passed hosted CI/Codex and actual ARM661 tests/1 platform
skip before owner initialization/bootstrap. Restricted-runtime preflight exposed the excessive
snapshot-row read lock; it was fixed, regression-tested and separately reviewed as executable
`b06bede0cb9fc19026f6d5848fe1909ba319867f`. Actual ARM662 tests/1 Windows-only skip passed for
that revision. Public source bundles and Windows module resources were verified (archive EOL
conversion normalized for Git comparison); worker enrollment identity remained exactly unchanged.

The owner initialized metadata tables and granted only required processing-table access to the
existing scoped Orin runtime. No raw snapshot-history UPDATE, DELETE or schema-creation right
was added; runtime status/current search was verified under the restricted role. The policy
first denied work while disabled, then was owner-enabled for the same enrolled scope. Prior
policy, wire launcher, runtime settings and PC launcher remain privately backed up.

The finite owner bootstrap finished current against the actual newer accepted checkpoint with
zero failed/pending records. It referenced the validated baseline canonical files and existing
passage component, derived only legitimate changed/new canonical records and added only delta
passage rows. The unchanged old row count remained identical. A separate audit resolved and
hash-checked every selected canonical file, verified new-cache-only growth, component/membership
coverage, deduplicated content identities with every delivery link, and actual stale-checkpoint
query refusal. Private operational counts/IDs/content/configuration/reports stay on Orin.

The fixed reviewed SSH launcher and trusted server policy pointer were activated, followed by
the reviewed PC source/optional processing launcher. Authenticated PC status matched the actual
accepted checkpoint and current RAG view. An arbitrary-command sentinel probe returned the
fixed protocol failure, not shell execution; SSH key/restrictions were unchanged. No background
watcher, scheduler, model/bot connection, extraction/OCR, cloud or living-document/site change
was introduced. Disposable validation containers were removed.

A real updated PC invocation observed no source changes and reported current RAG after finite
follow-through: no uploads, derived records, registration attempts or source processing. This
is actual no-change hook/reuse evidence, alongside actual processing of the previously accepted
legitimate delta. A new production changed-after-install event is not claimed; it remains
covered by synthetic real-PG/authenticated protocol integration until legitimate input arrives.

Raw accepted catalog, legacy lexical index and checkpoint remain authoritative; the RAG view is
now explicitly current relative to that accepted snapshot. That is data readiness, not model
answer acceptance or external mailbox sync. The prior no-evidence model-output gap remains a
consumer blocker and no chatbot/answer promotion occurred. Installed runtime code staysb06bede;
this later documentation-only head requires fresh CI/Codex review before merge.
