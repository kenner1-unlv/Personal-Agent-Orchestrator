# Finite filing candidate and deployment boundary

[Issue80](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/80) extends
[the existing workflow](../specs/014-weekly-filebot/spec.md). **Not installed or scheduled.**
The approved calendar is weekdays, hourly from06:00 through17:00 America/Los_Angeles;
18:00 is the exclusive end. Date-specific daylight saving applies. Legacy default5am
serialization is preserved so an old policy cannot silently acquire a different identity.
New private policy must explicitly select `schedule.start_hour=6`.

## Actual route, not an imagined existing runner

The Windows classic-Outlook user-session exporter is finite with AllMail. Its shortcut is
not executable on Linux and does not itself implement synchronization, classification,
Trello upload or reporting. Reuse the pinned Windows adapter's minimum60-second wait,
bounded local downloaded-coverage check and final complete-marker/hash verification.
Elapsed time and exporter exit status alone are not a durable Orin archive receipt.

The historical snapshot/index/staging/reconciliation scripts are not an unattended runner.
Do not replay hardcoded historical finalizers or rebuild the established success ledger.
The chat/session message interface is not an unattended worker RPC. A connected read-only
Trello tool is not evidence of upload support. Browser cookies/state must not be copied.

## Implemented candidate boundaries

- [Candidate state](../pao/filebot_candidates.py) adds only namespaced tables to the existing
  SQLite filing index after explicit installation. Missing index is an error, not an invitation
  to create a replacement. It preserves legacy messages, attachments, success rows and reviewed
  boundary. Stable source-SHA identity retains all original source references.
- States distinguish discovered/classified, waiting_trello, held_review, upload_uncertain,
  uploaded_verified and duplicate_verified. Auth failure preserves held/uncertain outcomes.
  A persisted fair scan timestamp prevents old unresolved candidates starving newer ones.
  Per-run verified outcomes commit atomically with candidate completion in this same index.
  Restart reconstructs counts, source references and destination labels/links from those rows;
  it does not erase completed work from the owner report or reset the run's file/card budgets.
- [Finite coordinator](../pao/filebot_cycle.py) performs authenticated intake first, validates
  the receipt's inventory hash, then works on at most25 candidates. Trusted private planning
  identity plus current catalog bind a cached validated proposal. No repeated model work merely
  because an upload is disabled or a readback was incomplete. Changed bindings require review.
  A pass covers at most eight distinct destination cards so every human-readable per-card
  count/link fits the existing1000-character owner-report limit. Remaining candidates stay
  durable for the next pass; reports do not drop required links to fit a totals-only fallback.
- [Fresh planner](../pao/filebot_planner.py) receives bounded complete text/PDF evidence and
  allowlisted catalog, no credentials/tools. Unsupported, inline, partial or overlarge evidence
  is held. Deterministic revision/approval checks cannot be overridden by the proposal.
  The complete catalog is bounded to256 cards and the full prompt remains limited to64000 bytes;
  an excessive catalog/context is held rather than silently dropping possible destinations.
  The hash-verified completion metadata supplies the original filename, not the export basename;
  missing/conflicting names or changed cached-plan provenance require review. Private excluded
  company aliases stop matching material before model invocation. Financial material remains
  held by default. Explicit private supplier routing can admit a first, unambiguous reference
  under the rules below. This is filing, not payment, approval or inventory posting.

### Routine financial documents (default off)

An operator may enroll exact supplier names and existing card IDs in the private filing
settings, for example `"financial_routes":[{"supplier":"Example Glass","card_id":"card1"}]`.
Use only the intended company's existing open cards on the granted board. The proposal must
still pass the company, approval, revision and ambiguity checks. The worker independently
checks the hash-verified original for a single configured supplier and a single explicit
invoice, PO, receipt or statement number line matching the classification. Missing,
conflicting, revised, unsupported or unparseable evidence stays for review. This is not
OCR, a monetary reconciliation, or an assertion that an invoice is correct or current.

Compare normalized references against the existing ledger before admission and recheck
under its writer lock immediately before upload. Similar references may conservatively
hold. Other writers must use that same lock or stop during the run. Unresolved uploads
on the card block new financial posts. Recovery rechecks remote bytes and reconstructs
supplier/reference from the original; never use a model filename as a financial reference.
External completed rows missing PAO remote proof count as review, not verified success or
permission to retry. Existing held items are not reset. Changes to route policy invalidate
previous plans; finish pending jobs before changing the worker configuration.

### Scheduling acceptance

Use the exact reviewed release directory as the Windows task working directory. Validate
the command, interactive owner principal, IgnoreNew and disabled state before registration.
The Orin timer owns weekday Pacific business slots; the Windows poll only checks for work.
Prove the installed route with one manual intent, an exact current attachment readback,
ledger/index match, restart without duplicate upload, and an owner-confirmed summary.
Keep both triggers disabled if any of these gates remain open. Never use a second poller
or enable a second scheduled exporter to work around an unresolved journal.

### Transport safeguards

- The existing common credential-assignment guard also blocks marked attachment/rule text before
  inference. This is not a comprehensive DLP classifier; credential files are never inputs.
- [Official Trello adapter](../pao/trello_client.py) verifies actual card board membership and
  downloaded attachment SHA before considering a duplicate or upload verified. Whole-operation
  time/call/byte bounds apply. No automatic POST retry.
- [Forced-SSH broker](../pao/trello_wire.py) resolves private credentials only after fresh
  enabled/unexpired server-side origin/resource/action grants. `upload_enabled` defaults false.
  The authenticated principal must come from a fixed sshd forced command, not JSON. Disable
  PTY/forwarding and all unrestricted command access for its enrolled key. No cookie import.
- [Verified commit](../pao/filebot_verified_commit.py) writes the existing success ledger
  atomically before mirroring the existing index. A matching historical identity can repair
  a missing index mirror without rewriting old metadata. Unknown counters remain unchanged.
  Current remote proof is required; a broken ledger lookup stops rather than becoming absence.
  New records use actual remote readback display/file names, MIME and clean card links, not
  proposed filenames or guessed observed metadata. Signed download URLs are never returned by
  the broker; attachment references use the exact official API route and observed basename.
- [Concrete finite adapters](../pao/filebot_cycle_worker.py) connect the actual intake client,
  accepted-notice journal plus fresh current checkpoint, SSH broker, fresh planner and existing
  verified stores. Its standalone CLI is not an alternative to controller admission.
- [Supported entry point](../pao/hourly_cycle.py) connects one fixed Orin-admitted export to
  authenticated intake, finite filing, the [notification wire](../pao/filebot_notify_wire.py),
  [authoritative finish receipt](../pao/filebot_cycle_finish.py) and pending-journal retirement.
  The notification bridge uses the existing owner inbox/outbox, not session RPC, Gmail replay or
  a second queue. Typed per-card counts/links are rendered server-side; no source filenames/hashes.
  An existing sending/uncertain notification is never reset or automatically resent.
  Intake precedes the owner-outbox readiness/pause probe and all model/filing work.

## Crash and access recovery

Persist `upload_uncertain` before POST. After process death, a missing response, denial or
network failure, use remote readback only. Even a later ABSENT response does not authorize
another POST. An owner must resolve uncertain negative evidence explicitly.

When Trello is unavailable, safe intake happens first and candidates remain waiting with
their original paths. A stable access-transition key is enqueued idempotently to the existing
owner outbox; retry the same key after an uncertain enqueue, never reset a sending row.
Do not create another report outbox, resend an old manual report or replay a sending/uncertain
legacy report. Held or uncertain work prevents an 'all caught up' assertion.

Ledger/index updates and candidate verification are ordered so replay can repair the mirror
before marking the candidate finished. Cooperating writers must use the same ledger sidecar
lock; an older writer that ignores that protocol must not run concurrently. Originals remain
unchanged. Neither this migration nor a pass advances the legacy reviewed-mail boundary.

## Still-required activation gates

The actual Orin parsed `Mon..Fri *-*-* 06..17:00:00 America/Los_Angeles` successfully,
with next eligibility Monday2026-12-21 at06:00PST. This read-only validation did not install a timer.

1. Current-head platform CI, secret scans and genuine Codex review; reviewed main before install.
   Reconcile any previous disabled export journal against its actual controller outcome first;
   an exported journal is not a filing receipt and must not be blindly replayed.
2. Reusable Trello machine upload credential provisioned privately on Orin, exact board/action
   grants and forced-key enrollment, then authenticated read and verified upload/readback.
3. Install and enroll the supported same-run route on both nodes. Synthetic PostgreSQL integration
   passes the actual code chain and lost finish acknowledgment, but is not native installation.
4. Scheduled-equivalent supervised run, process restart, PC-offline catch-up and same-window
   Trello-auth failure/recovery; one concise owner report verified separately from API acceptance.
5. Only then install/enable the approved calendar. Keep website downloads and Tower posting
   disabled until their distinct permissions and export/import acceptance gates pass.

No attachment source bytes, live auth, private ledger rows or operational report contents
belong in public source, fixtures, CI or issue evidence. All candidate tests are synthetic.

## Operator sequence (private settings only)

1. Preserve/back up the existing index, ledger and runtime configuration using the established
   recovery procedure. Install only reviewed main on both nodes, with all schedules disabled.
2. Prepare exact source/profile/exporter pins, company scope and excluded aliases, existing-index
   and ledger bindings, fresh-worker rules/executable pins, fixed board/card grants and separate
   enrolled forced-SSH identities for controller, Trello and owner notifications.
3. Explicitly initialize namespaced retry tables on Windows using the reviewed interpreter and
   `-m pao.hourly_cycle --settings PRIVATE_SETTINGS --init-candidates`. Missing/incorrect index,
   unknown schema or PAO-source paths fail closed; this does not create another ledger/outbox.
4. Configure Orin `cycle_finish_enabled` and its private notification-settings reference. Enable
   only the supervised fixed worker/collection grants, not the timer. Request the owner controller's
   `run-now` intent, then invoke `-m pao.hourly_cycle --settings PRIVATE_SETTINGS` in the enrolled
   logged-in Windows user session. The existing Windows availability gate may defer while locked.
5. Verify canonical archive, candidate/ledger/mirror state, actual remote attachment readback,
   exact controller finish receipt and existing owner outbox/send result separately. Confirm phone
   receipt independently. Test access loss/restart/recovery before enabling the approved timer.

Within the original total job budget, a lost/expired lease reacquires a fresh fence without
re-exporting or extending that total budget. Every guarded action confirms current ownership.
Exact finish receipts can replay after later intake advances, still enforcing current grants and
owner binding. Exceeding the original total deadline requires operator resolution of the retained
pending record; it never authorizes an uncertain exporter/upload replay. Offline PCs before claim
simply leave the Orin intent waiting and coalesced, with no execution deadline yet.

Attachment API download routing follows the [official authorization announcement](https://community.developer.atlassian.com/t/update-authenticated-access-to-s3/43681):
website metadata download paths are mapped only to the exact official API card/attachment route;
OAuth is never sent to website/CDN hosts, and authenticated browser state is not used.
