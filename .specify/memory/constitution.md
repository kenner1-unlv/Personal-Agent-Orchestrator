<!-- Sync impact: initial scaffold -> 1.0.0. Five principles established; security and
delivery sections added. No governance placeholders remain. Templates read this at runtime. -->
# Personal Agent Orchestrator Constitution

## Core Principles

### I. Work ownership and low cognitive load
The assistant MUST own authorized objectives through evaluation, persistence and selective
communication. Delegation MUST NOT count as completion. Success means reduced owner workload,
not agent activity. Every loop MUST have time, retry, concurrency and cost bounds.

### II. Local authority and simple architecture
The Orin MUST retain authoritative task and knowledge state independently of Windows availability.
Use a modular monolith, PostgreSQL and replaceable workers. Prefer deterministic operations,
existing tools, APIs, browser automation, then desktop automation, in that order.
Cloud disclosure MUST be explicit; local-provider failure MUST NOT silently trigger cloud use.

### III. Public-safe source and private runtime
Source, fixtures, issues and artifacts MUST contain no real secrets or private operational data.
Persist originals, logs, databases, browser sessions and memory outside source. Secret scanning,
safe diagnostics and synthetic fixtures MUST precede functional integrations.

### IV. Deterministic authorization
The execution layer MUST enforce permissions independently of models. Deny unknown capabilities.
Approvals MUST bind exact action, arguments, destination and artifact hashes, expire, and become
invalid on change. Untrusted content MUST NOT expand permissions. Desktop control MUST be
interruptible; operating-system locks and authentication controls MUST NOT be bypassed.

### V. Evidence and honest recovery
Completion MUST require validated acceptance evidence. Preserve originals and provenance;
distinguish observation from inference. Persist lifecycle changes and audit events atomically.
Never blindly retry an uncertain external side effect. Tests and integrations MUST be reported
as executed, simulated, unavailable or unverified, never as invented success.

## Security boundaries
External communications, financial changes, permission changes and confidential cloud disclosure
require applicable owner authorization. Payments are outside initial implementation. No unrestricted
self-modification or unreviewed executable-skill activation. Privacy controls precede live ingestion.

## Delivery workflow
Deliver small tested vertical slices. Check current official dependency documentation, licensing,
platform compatibility and actual deployment hardware. Keep status, dependencies, ADRs and
acceptance criteria current. Do not reproduce illustrative modules as empty scaffolding.

## Governance
Every review MUST check these principles. Amendments require a recorded rationale, owner review,
impact analysis and migration plan where applicable. Use semantic versioning: breaking principles
are major, expanded principles minor, clarifications patch. Agent proposals cannot grant authority.

**Version**: 1.0.0 | **Ratified**: 2026-12-09 | **Last Amended**: 2026-12-09
