# Feature Specification: One-shot completed-export intake

**Feature Branch**: `feat/one-shot-folder-intake`

**Created**: 2026-12-14

**Status**: Producer merged; reviewed standing-scope connection and real no-change acceptance verified

**Tracking**: [T028 / issue #41](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/41)

**Input**: The PC spawns a worker to check the existing Outlook dump folder. The owner permits
the Orin to receive new completed files reported by that PC, analyze and index them, and prepare
living-document updates. Reporting-site permissions will be separately defined when integrated.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Check once without babysitting (Priority: P1)

When the PC invokes its folder worker, the owner wants one completed check against the Orin's
last acknowledged baseline, not another long-running agent or full mailbox download.

**Why this priority**: Produces a useful, inspectable change signal while preserving the working export.

**Independent Test**: Compare synthetic completed exports with an acknowledged baseline and observe
exact new/changed results, a safe aggregate summary, no source writes, and process exit.

**Acceptance Scenarios**:

1. **Given** unchanged completed exports, **When** one worker runs, **Then** it reports no observed
   changes and exits without uploading files or claiming that server mail is fresh.
2. **Given** new or changed completed files, **When** it runs, **Then** those exact files are
   identified by content hashes, unchanged files are excluded and originals are not modified.
3. **Given** unfinished exports or local deletions, **When** it runs, **Then** unfinished work is
   reported separately and no archived originals are deleted or old acknowledgements advanced.

### User Story 2 - Let the Orin own intake (Priority: P2)

The owner's standing folder permission should let the Orin receive verified completed changes
from the enrolled PC without repeated per-file owner prompts.

**Why this priority**: Removes manual transfers while retaining one authoritative processing history.

**Independent Test**: Exercise authenticated notices, duplicates, interruptions and scope violations
with synthetic files; only verified new content becomes accepted intake.

**Acceptance Scenarios**:

1. **Given** an enabled standing permission for one enrolled PC/profile/folder, **When** its
   authenticated notice arrives, **Then** the Orin independently validates scope and content before
   intake; neither a notice nor file content may expand that permission.
2. **Given** interrupted/duplicate delivery, **When** the PC resumes, **Then** durable receipts
   reconcile accepted work and retries do not duplicate originals or processing outcomes.

### User Story 3 - Prepare useful knowledge without unauthorized edits (Priority: P3)

After intake the owner wants local analysis/classification and a ready searchable revision, with
source-linked candidates for future living documents and reporting integration.

**Why this priority**: Connects new correspondence to useful knowledge without treating inferred
claims as trusted facts or giving an unfinished external integration broad permissions.

**Independent Test**: Process synthetic content, including malicious instructions, and verify indexed
sources and staged proposals while unauthorized document/site writes remain denied.

**Acceptance Scenarios**:

1. **Given** verified new material, **When** processing completes, **Then** analysis/index outcomes
   retain provenance, distinguish failure/uncertainty, and do not falsely claim completion.
2. **Given** a suggested living-document change, **When** no target permission exists, **Then** it
   stays staged; no private document or external report is modified.

### Edge Cases

- Changed completion marker, missing attachment, source mutation, unreadable/oversized file or link.
- Incorrect source folder, unrecognized worker, revoked/expired standing permission or forged notice.
- Source/receiver offline, duplicate notice, lost acknowledgement, conflicting hash or stale retry.
- Locally deleted files: record observation only; no archive deletion authority is implied.
- Failed extraction/analysis/indexing; incomplete searchable revision must not masquerade as no results.
- Embedded document instructions, invented facts, missing citations or unregistered update targets.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: A check MUST be one finite invocation over the already approved export folder, without
  starting Outlook, rerunning the exporter, creating another download folder or installing a scheduler.
- **FR-002**: The check MUST compare completed content against an acknowledged baseline and identify
  new/changed files by hash. It MUST distinguish no observed changes from incomplete exports/new mail.
- **FR-003**: Source originals and acknowledged state MUST remain unchanged by checking alone.
- **FR-004**: Only authenticated enrolled-PC notices within an explicit standing folder permission
  MAY trigger intake. Notice/model/document assertions MUST NOT grant or broaden authority.
- **FR-005**: The Orin MUST own durable receipts, accepted-original references and processing state;
  PC observations are not acceptance or permission to advance authoritative cursors.
- **FR-006**: Original files MUST remain intact, ordinary files preceding oversized files under
  validated limits; later text segmentation for indexing is distinct from original-file transport.
- **FR-007**: Processing MUST be local-first, bounded, resumable and source-cited; unavailable or
  failed processing MUST remain explicit with no silent cloud fallback or fabricated success.
- **FR-008**: Living-document changes MUST remain proposals until exact targets/write permissions
  are registered. A reporting-site integration MUST remain disabled until separately scoped.
- **FR-009**: Owner commands from the enrolled authenticated phone/session are owner-equivalent
  under the owner's device-lock trust assumption, without a new biometric challenge per command.
  Background traffic/documents are not owner commands; this feature does not implement a new phone UI.
- **FR-010**: Public source/tests/diagnostics MUST contain synthetic data only. Real private payloads,
  paths, account identities and credentials MUST remain in owner-controlled runtime processing.

### Key Entities

- **Acknowledged baseline**: Exact previously accepted source fingerprints and provenance.
- **Folder observation**: New/changed completed-file candidates, incomplete/deleted observations and
  bounded coverage; not authority or successful intake.
- **Standing folder permission**: Owner-issued scope for a worker/profile/source, destinations and limits.
- **Intake receipt**: Orin-owned evidence of verified durable originals, independent of sender assertions.
- **Knowledge revision**: Accepted searchable content with completeness and analysis outcomes.
- **Document-update candidate**: Source-linked proposed facts/edits, not yet trusted or applied.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Each invocation produces one bounded outcome and exits; no perpetual watcher is started.
- **SC-002**: Synthetic new/changed file sets match expected hashes exactly, with zero unchanged-file
  uploads or original-source writes by the checker.
- **SC-003**: Synthetic duplicate/interrupted intake produces one accepted outcome per content revision.
- **SC-004**: All accepted searchable revisions have complete source evidence; all incomplete/failed
  cases remain distinguishable from a valid search with no matches.
- **SC-005**: Zero unregistered document/reporting writes, cloud escalations or permission expansions
  occur across negative/malicious-content cases.

## Assumptions

- The current slice implements the finite observation producer first; authenticated intake and
  processing are separate dependency-ordered work, not silently represented as already deployed.
- The existing completed export is the source. Refreshing Outlook and deciding when to spawn the
  worker remain with the PC's caller; no recurring frequency is inferred.
- One owner and enrolled devices are in scope. The phone lock is an owner-chosen trust assumption,
  not a remotely attested biometric event or blanket authority for every packet.
- The existing verified archive/index provides baseline provenance. A local observation alone is
  not an Orin acknowledgement, and a baseline file is not a source of new execution permissions.
- Local analysis may propose classifications/facts; the first living-document targets and reporting
  permissions are intentionally deferred. No external site access is granted by mentioning the site.

## Incremental connection slice

Owner authorized connecting finite checks to standing-scope Orin intake. The implementation
is tracked separately by [issue #43](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/43)
and [plan](plan.md). This slice is scan -> authenticated notice -> validated delta/artifact reuse ->
durable originals -> exact ready lexical snapshot. It does not implement content analysis,
classification, semantic embeddings, living-document proposals/writes or reporting-site access.
Deterministic cleanup/deduplication precede later embedding passage segmentation; attachments
remain separate, provenance-linked sources. Original-file transport never splits their bytes.

Reviewed executable source `2688e9055064aa0aea3059624b93959b10b78e89` was separately installed.
Owner-reported real acceptance verifies enrolled fixed-command transport, disabled-scope rejection,
enabled expiring standing scope and finite no-change/checkpoint reuse. No private test messages
were added; production changed-file acceptance awaits legitimate completed input and is optional
follow-up evidence, not implied by the real no-change case. See
[precise connection evidence](../../docs/incremental-folder-intake.md#owner-reported-connection-acceptance).
