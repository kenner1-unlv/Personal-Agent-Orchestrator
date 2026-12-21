# Personal Agent Orchestrator

A local-first personal executive assistant intended to manage work through durable knowledge,
authorized execution and selective communication. Orin is the planned authoritative control plane;
Windows is an optional execution node. Implementation and supervised deployment evidence are
tracked separately; this is not yet a fully autonomous weekly operations assistant.

## Start here
- [Owner-provided scope](PROJECT_SCOPE.md)
- [Constitution](.specify/memory/constitution.md)
- [Architecture](docs/architecture.md)
- [Implementation status and evidence](docs/STATUS.md)
- [Phased plan](specs/001-foundation/plan.md) and [prioritized tasks](specs/001-foundation/tasks.md)
- [Local synthetic quickstart](specs/001-foundation/quickstart.md)
- [Security](SECURITY.md) and [hardware/service gates](docs/deployment-verification.md)

## Implemented slices and remaining gates

- PostgreSQL task lifecycle, atomic history, idempotency and deny-by-default dispatch.
- Owner Telegram/local inference, Outlook intake and source-verified retrieval: see the dated
  [status/evidence](docs/STATUS.md) for reviewed versions and bounded live validation.
- [Filebot bridge](docs/filebot-bridge.md): Orin-owned durable handoffs to the existing Filing
  session through a restricted Windows worker and authenticated local AHP connection. Host
  acknowledgment, validated summary and owner acceptance are separate; uncertain sends never
  blindly replay. [Issue65](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/65)
  tracks the complete weekly workflow; the bridge alone does not complete it.

**Weekly scheduling and live Filebot dispatch remain disabled.** Verified source access,
restrictive Filebot execution permissions, AllMail sync readiness, six official report exports
and a supervised end-to-end run remain deployment gates. No external replies or inventory uploads
without owner review. Private data, credentials, browser profiles and runtime storage stay outside Git.

The [finite filing candidate and recovery boundary](docs/filebot-finite-filing.md) documents
existing-ledger deduplication, private credentialed uploads and waiting-for-Trello recovery.
Its component tests do not establish an installed end-to-end runner or enable scheduling.
The supported finite `pao.hourly_cycle` route now connects export, archive, filing and the existing
owner outbox/controller receipt in synthetic PostgreSQL integration. Native installation, reusable
upload credentials and supervised same-window recovery remain required; financial comparisons,
website exports and Tower posting are not silently enabled.

[Hourly automation candidate](docs/hourly-filebot-automation.md) adds Orin-owned offline waiting,
weekday Pacific-time slots, a fixed worker-admission protocol and optional owner-only /filebot_run.
These are not an activated timer or completed Outlook-to-Filebot-to-Telegram workflow.

[Fresh read-only Filebot review](docs/filebot-readonly-review.md) is the next candidate: bounded
verified source packets, existing ledger reuse, a restricted fresh worker and draft-summary relay.
It does not enable filing, website/Trello actions or the hourly schedule.
The [supervised native export/raw-intake trial](docs/supervised-hourly-export-validation.md)
passed component validation; same-run Filebot/Telegram integration and full acceptance remain open.

### Website authentication

[Ingestion status reports](docs/ingestion-telegram-report.md) are a separate, deterministic first
loop milestone: existing exported-folder check to the paired-owner Telegram queue, not completed
Filebot filing or an activated hourly schedule.

Provision credentials directly in the Orin's private runtime through an SSH terminal, never chat,
source, issue bodies or logs. Keep report/site permissions separate from credentials. Dedicated
browser sessions persist between jobs. Reviewed adapters may sign in automatically using saved
credentials or supported refresh; owner interaction is only needed for actual MFA/CAPTCHA or
rejected credentials. Credential storage does not itself enable service permissions.
See [private provisioning boundaries](docs/filebot-bridge.md#private-settings-and-installation-after-review).
SSH protects transport; file permissions alone do not provide encryption at rest.

[Job-scoped Filebot contracts](docs/job-scoped-filebot.md) add a fresh, run-bound agent while
retaining the established ledger and persistent private authentication. Service grants and concrete
account adapters remain separate deployment gates; this candidate has not run live account actions.
