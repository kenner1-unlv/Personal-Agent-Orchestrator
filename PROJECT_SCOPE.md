# Project: Personal Agent Orchestrator (PAO)

## 1. Project mission
Design and implement a persistent, self-hosted, local-first personal executive assistant capable of managing responsibilities, performing administrative work, retrieving information, operating remote computers, and delegating complex tasks to specialized AI agents.

This is not a chatbot, a collection of independent agents, or simply an automation dashboard.

The system should behave like a competent personal executive assistant that understands its owner's responsibilities, independently performs authorized work, evaluates the results, maintains organizational knowledge, and communicates relevant outcomes in natural language.

The owner should interact primarily with one assistant. The assistant determines which tools, execution nodes, models, workflows or subagents are necessary to accomplish an objective.

The primary success metric is reducing the owner's cognitive and administrative workload, not maximizing agent activity.

## 2. CRITICAL: Repository security and future public release
**THIS REPOSITORY WILL EVENTUALLY BE MADE PUBLIC.**

Treat the repository as public from the first commit, even if its current visibility is private.

Under no circumstances:

- Commit, publish, expose or transmit secrets to the repository.
- Commit API keys, access tokens, refresh tokens, OAuth credentials, passwords, certificates, private keys or authentication cookies.
- Commit `.env` files containing actual credentials.
- Commit browser profiles or authenticated browser session state.
- Commit personal information, private business documents, email contents, customer records or proprietary organizational knowledge.
- Commit production databases, database dumps, embeddings derived from private documents, runtime memory or unredacted execution logs.
- Embed credentials in source code, configuration files, example commands, documentation or tests.
- Include secrets in GitHub issues, pull requests, commit messages, CI artifacts or agent-generated reports.
- Expose credentials to model context when a deterministic execution layer can handle authentication.
- Assume that removing a secret in a subsequent commit adequately removes it from Git history.
Implement these protections before developing functional integrations.

Required measures:

- Comprehensive `.gitignore` and `.dockerignore`.
- A documented secrets management strategy.
- `.env.example` containing placeholders only.
- Secret scanning through pre-commit hooks and CI.
- Gitleaks or an equivalent established secret-scanning tool.
- Log and error-message redaction.
- Synthetic test data.
- Explicit separation between source code, private configuration and runtime data.
- Persistent runtime storage outside the Git repository.
- A documented process for handling accidental credential exposure and rotation.
Never disable security checks merely to make a test pass.

If credentials are required and unavailable, document the requirement and use a mock integration for development.

Do not modify repository visibility, publish releases or transmit private data without explicit authorization.

## 3. Initial deployment environment
The primary deployment target is an NVIDIA Jetson AGX Orin running Linux on ARM64.

The Orin is an always-on, low-power computer with persistent local storage.

A separate Windows desktop will act as a remote execution node.

Additional execution nodes may be added in the future.

The architecture must not unnecessarily depend on NVIDIA hardware. Where practical, support:

- Linux ARM64.
- Linux x86-64.
- Windows execution workers.
- Other local inference providers.
- Optional cloud inference providers.
Do not assume the exact Jetson RAM configuration, CUDA availability, JetPack version or storage capacity. Discover and document the actual environment during deployment.

The Orin is the authoritative control plane.

The Windows desktop is a replaceable execution resource, not the authoritative location for assistant memory, task state or organizational knowledge.

The assistant must continue operating when the Windows desktop is offline.

## 4. Architectural philosophy
Follow these principles:

1. Deterministic execution before AI inference.
2. Local inference before cloud inference where practical.
3. Existing reusable tools before generated scripts.
4. APIs before browser automation.
5. Browser automation before desktop GUI automation.
6. Explicit permissions before autonomous execution.
7. Evidence-based verification before declaring success.
8. Persistent knowledge before repeated prompting.
9. Exception-based reporting before activity reporting.
10. Architectural simplicity before premature abstraction.
Do not use an LLM for operations that ordinary software can perform reliably.

Do not introduce unnecessary microservices, frameworks, queues, vector databases or infrastructure merely because they are common in agent systems.

Prefer a modular monolith with clearly defined interfaces and independently deployable execution workers.

## 5. Proposed technology stack
Use the following as initial architectural guidance:

- Python for orchestration, local inference integration and execution workers.
- FastAPI for the control-plane API.
- PostgreSQL for authoritative persistent state.
- pgvector for semantic document retrieval.
- PostgreSQL full-text search for lexical retrieval.
- Pydantic for validated structured data contracts.
- Playwright for browser automation.
- SvelteKit and TypeScript for the user interface.
- Docker Compose for appropriate server-side services.
- Tailscale or an equivalent private networking solution.
- MCP for interoperable tool exposure and integration.
- GitHub Actions for continuous integration.
- pytest for Python testing.
Prefer a PostgreSQL-backed job queue initially.

Do not introduce Redis, Kubernetes, distributed message brokers or external vector databases without a demonstrated requirement.

GPU inference services may run outside Docker Compose if that provides better Jetson compatibility.

Verify current official documentation, platform compatibility and licensing before selecting specific dependencies.

Record significant architectural decisions in ADRs.

## 6. Personal assistant architecture
The personal assistant is the primary intelligence and user-facing identity.

It must be capable of:

- Maintaining persistent conversations.
- Receiving natural-language objectives.
- Identifying actionable tasks.
- Maintaining standing responsibilities.
- Planning and decomposing objectives.
- Selecting appropriate tools.
- Executing tasks directly.
- Delegating tasks to subagents.
- Monitoring delegated execution.
- Evaluating results.
- Requesting revisions or additional work.
- Tracking unresolved dependencies.
- Recovering from interrupted execution.
- Communicating outcomes in natural language.
- Learning durable preferences and procedural corrections through controlled policy updates.
The assistant should retain ownership of delegated tasks until completion, cancellation or escalation.

Delegation is not completion.

The user should not need to communicate directly with individual subagents unless specifically desired.

Implement a persistent lifecycle conceptually equivalent to:

Observe → Interpret → Plan → Execute or Delegate → Evaluate → Persist → Communicate.

This should be event-driven where possible.

Do not implement a continuous, unbounded LLM reasoning loop.

## 7. Local inference
The intended primary inference provider is a locally hosted model on the Jetson AGX Orin, potentially a Qwen-family model in the approximately 27-billion-parameter class, subject to hardware compatibility and empirical testing.

The model will primarily handle:

- Email interpretation.
- Document classification.
- Information retrieval.
- Administrative reasoning.
- Routine business analysis.
- Tool selection.
- Task planning.
- Result evaluation.
- Natural-language communication.
Do not assume a specific model is sufficiently reliable merely because of its parameter count.

Implement a provider-independent inference interface supporting:

- OpenAI-compatible local endpoints.
- Structured outputs.
- Tool calling.
- Context management.
- Configurable generation parameters.
- Request timeouts.
- Concurrency limits.
- Model health monitoring.
- Usage and latency metrics.
- Cancellation.
- Explicit fallback and escalation behavior.
Multiple logical agents may share one loaded local model.

Avoid loading redundant copies of large models.

Do not automatically send local inference requests or private data to a cloud provider when the local model fails.

Cloud escalation must follow explicit data-handling policies.

Support configurable inference routing based on demonstrated capabilities, task complexity, validation failures and resource availability.

Do not treat a model's self-reported confidence as a reliable probability of correctness.

## 8. Intelligence and execution tiers
Implement four conceptual tiers.

### Tier 0: Deterministic execution
Examples:

- Downloading files.
- Hashing documents.
- Moving files.
- Synchronizing mailboxes.
- Parsing spreadsheets.
- Performing calculations.
- Querying databases.
- Running approved scripts.
- Validating structured outputs.

### Tier 1: Local inference
Examples:

- Interpreting correspondence.
- Selecting relevant documents.
- Identifying outstanding commitments.
- Categorizing attachments.
- Determining whether an issue warrants attention.
- Selecting tools and assembling routine workflows.

### Tier 2: Specialized or cloud agents
Examples:

- Complex comparative analysis.
- Software development.
- Extensive research.
- Unfamiliar technical problems.
- Difficult reasoning.
- Independent verification.

### Tier 3: Human intervention
Examples:

- Material business decisions.
- Financial authorizations.
- Unapproved external communications.
- Permission changes.
- Ambiguous high-impact outcomes.
- Situations where automated execution cannot establish sufficient evidence.
The assistant should escalate when necessary rather than repeatedly attempting an unsuccessful operation.

## 9. Distributed execution nodes
Implement a worker registration and capability-discovery system.

Each execution node should report:

- Unique worker identity.
- Operating system and architecture.
- Available capabilities.
- Online or offline status.
- Available execution slots.
- Current jobs.
- Supported tool versions.
- Last heartbeat.
The Orin must be capable of issuing authorized jobs to the Windows desktop.

Prefer authenticated outbound worker connections, avoiding publicly exposed desktop control endpoints.

Implement:

- Worker enrollment and revocation.
- Private network transport.
- Application-level authentication.
- Capability-scoped authorization.
- Job leases.
- Heartbeats.
- Cancellation.
- Timeouts.
- Bounded retries.
- Idempotency where appropriate.
- Resource locking.
- File integrity verification.
- Structured execution results.
- Auditability.
The assistant must not report an offline worker's task as completed.

Jobs should be capable of waiting for an appropriate execution node to become available.

Prevent multiple agents from simultaneously manipulating the same interactive desktop session, browser profile or shared writable resource.

## 10. Windows desktop execution worker
The Windows worker should eventually support:

- Launching approved applications.
- Accessing approved filesystem locations.
- Opening and inspecting documents.
- Exporting files from desktop applications.
- Browser automation.
- Screenshot acquisition.
- Windows UI Automation.
- Controlled mouse and keyboard interaction.
- Running approved PowerShell or Python scripts.
- Transferring files to the Orin.
- Launching Codex agents.
- Monitoring long-running processes.
Possible implementation technologies include:

- Python subprocess.
- pathlib.
- shutil.
- pywinauto.
- Windows UI Automation.
- PyAutoGUI.
- MSS.
- Playwright.
- PowerShell.
Prefer application-specific interfaces before generic screen interaction.

Distinguish between a background Windows service and an interactive user-session worker. Desktop UI automation may require an unlocked, interactive Windows session.

Do not attempt to bypass Windows session locks, MFA, security controls or operating system permission boundaries.

Desktop automation should be visible, interruptible and configurable.

The owner must be able to pause desktop control immediately.

Do not provide unrestricted remote shell access as the default capability.

High-privilege execution and access to additional filesystem locations must be explicitly authorized.

## 11. Tool and skill registry
Implement a discoverable registry of reusable capabilities.

Each tool or skill should define:

- Name.
- Description.
- Version.
- Input schema.
- Output schema.
- Execution node requirements.
- Required permissions.
- Data sensitivity.
- Potential side effects.
- Timeout.
- Retry behavior.
- Idempotency characteristics.
- Validation requirements.
Illustrative capabilities:

- `outlook.search_messages`
- `outlook.get_thread`
- `outlook.download_attachments`
- `outlook.draft_reply`
- `browser.navigate`
- `browser.download_file`
- `browser.upload_file`
- `desktop.launch_application`
- `desktop.capture_screen`
- `filesystem.list_files`
- `filesystem.transfer_file`
- `documents.ingest`
- `documents.search`
- `documents.retrieve_original`
- `documents.compare_revisions`
- `agents.spawn_codex`
- `agents.get_status`
- `agents.cancel`
- `communication.notify_owner`
- `communication.request_approval`
Use MCP where it provides interoperability with existing agent ecosystems.

Keep the internal execution interface independent of MCP transport implementation details.

A skill may compose multiple tools into a reusable procedure.

The assistant should reuse established skills instead of generating a new implementation every time it encounters a familiar task.

## 12. Browser automation
Implement Playwright-based browser execution.

Support:

- Persistent, isolated browser profiles.
- Authenticated sessions.
- Navigation.
- File downloads.
- File uploads.
- Structured extraction.
- Form interaction.
- Screenshots.
- Session health monitoring.
- Download completion detection.
- Verification of downloaded artifacts.
Store authenticated browser profiles outside the repository.

Treat browser content as untrusted.

Websites must not be able to redefine agent instructions, grant permissions or trigger unrelated operations.

Separate read-only browser activity from state-changing activity.

Do not attempt to bypass CAPTCHAs, MFA or service access restrictions.

When a website requires human authentication, notify the owner and resume the job after successful authorization.

## 13. Email and attachment ingestion
Implement email ingestion as the first major real-world administrative workflow.

The initial email integration target is Microsoft Outlook / Microsoft 365.

Prefer Microsoft Graph when the owner's account and tenant permissions support it.

Allow alternate ingestion strategies, including:

- Outlook web automation.
- Supported Classic Outlook desktop automation.
- Approved local export workflows.
- Windows worker execution.
Do not assume that all Outlook editions expose identical automation capabilities.

The ingestion pipeline should:

1. Discover new or changed correspondence.
2. Maintain incremental synchronization state.
3. Reconstruct relevant conversation threads.
4. Retrieve authorized attachments.
5. Verify download completion.
6. Validate file integrity and type.
7. Calculate content hashes.
8. Detect duplicates.
9. Preserve original files.
10. Extract relevant content and metadata.
11. Classify documents.
12. Associate documents with known entities and projects.
13. Update the searchable knowledge index.
14. Identify outstanding commitments and actionable issues.
15. Record processing outcomes.
Do not mark email as read, modify mailbox organization, delete correspondence or send replies unless the corresponding permission has been granted.

The assistant must distinguish between:

- Conversations requiring owner intervention.
- Conversations resolved by other participants.
- Informational correspondence.
- Outstanding commitments.
- Requests requiring follow-up.
- Material changes to existing projects.
- Documents requiring preservation.
- Duplicate or superseded documents.
- Unclassified or ambiguous information.
Do not treat the number of emails in a conversation as a measure of its importance.

A lengthy email discussion may require no action.

A single short email may require immediate attention.

## 14. Persistent knowledge and RAG
Implement a local organizational knowledge system.

The initial expected document corpus is modest. Prioritize retrieval accuracy and operational simplicity rather than internet-scale architecture.

Maintain original documents independently of generated summaries and embeddings.

Use hybrid retrieval combining:

- Structured metadata.
- PostgreSQL queries.
- Full-text search.
- Semantic similarity.
- Entity relationships.
- Document dates.
- Revision information.
- Project associations.
- Source correspondence.
Track document provenance.

Each document should retain relevant metadata such as:

- Original filename.
- Content hash.
- Source system.
- Source message identifier.
- Sender.
- Received timestamp.
- Document type.
- Related entities.
- Project association.
- Revision identifier.
- Supersession relationships.
- Storage location.
- Extraction status.
Support document retrieval in original form.

When answering questions about documents, provide the supporting source references whenever practical.

Example:

"Retrieve the latest bottle technical drawing and the preceding revision, and explain what changed."

The assistant should identify the correct documents through metadata and semantic retrieval, return the originals, and perform or delegate the comparison.

Do not assume the most recently received document is necessarily the latest revision.

Do not overwrite historical documents when newer revisions arrive.

Do not fabricate missing document metadata.

## 15. Memory architecture
Distinguish between the following forms of memory.

### Organizational memory
People, companies, roles, suppliers, customers, projects and relationships.

### Procedural memory
Established workflows, reusable skills and operating procedures.

### Judgment memory
Owner preferences regarding relevance, urgency, escalation and expected outcomes.

### Episodic memory
Historical events, correspondence, decisions and completed activities.

### Documentary memory
Original documents, extracted content and searchable metadata.

### Task memory
Active jobs, outstanding commitments, dependencies, approvals and execution history.

Store memory in structured, inspectable and editable forms where practical.

Do not rely exclusively on conversation history or vector embeddings.

Distinguish observed facts from model-generated interpretations.

Record provenance for consequential knowledge.

Support correction, expiration and supersession of outdated information.

An assistant-generated inference must not silently become an authoritative fact.

Private organizational memory must remain outside the repository.

## 16. Standing responsibilities
The assistant must maintain durable responsibilities independently of individual conversations.

A responsibility represents an ongoing outcome the assistant is expected to manage.

A task represents an individual unit of execution.

Support responsibilities triggered by:

- Scheduled intervals.
- Calendar schedules.
- Incoming email.
- Newly available files.
- External events.
- Changes in task state.
- Approaching deadlines.
- Owner instructions.
Example responsibility:

```
name: monitor_business_correspondence

trigger:
  type: interval
  minutes: 15

objectives:
  - identify correspondence requiring owner action
  - preserve relevant attachments
  - track unresolved commitments
  - associate documents with projects
  - minimize unnecessary interruptions

escalation:
  urgent_decision: immediate_notification
  routine_decision: next_briefing
  resolved_conversation: no_notification
  uncertain_result: review
  complex_analysis: specialized_agent

permissions:
  read_email: allowed
  download_attachments: allowed
  index_documents: allowed
  draft_reply: allowed
  send_external_email: approval_required
  delete_email: prohibited
```
Support creating and modifying responsibilities through natural-language conversation.

The assistant should translate the owner's request into a structured responsibility proposal.

The proposal must be inspectable before activation.

The assistant cannot grant itself new permissions through responsibility creation.

Provide controls to pause, modify, disable, inspect and manually execute responsibilities.

Persist scheduling state across service restarts.

## 17. Task lifecycle
Implement an explicit persistent task state machine.

Potential states:

- Created.
- Queued.
- Planning.
- Waiting for worker.
- Waiting for dependency.
- Executing.
- Delegated.
- Evaluating.
- Waiting for approval.
- Retrying.
- Completed.
- Failed.
- Cancelled.
Tasks should maintain:

- Objective.
- Parent responsibility.
- Acceptance criteria.
- Execution history.
- Assigned worker or agent.
- Dependencies.
- Authorized permissions.
- Input artifacts.
- Output artifacts.
- Evaluation results.
- Retry limits.
- Time constraints.
- Completion evidence.
- Relevant source references.
Support parent-child tasks and bounded subagent delegation.

Prevent unbounded recursive task spawning.

Recover appropriately from process crashes, restarts and disconnected workers.

Do not retry non-idempotent external actions without determining whether the original action succeeded.

## 18. Codex agent delegation
Integrate OpenAI Codex as an optional specialized agent execution provider.

The owner intends to use their existing ChatGPT subscription where supported through official Codex authentication and execution mechanisms.

Do not assume subscription access is equivalent to unlimited inference or direct API entitlement.

Do not implement unofficial authentication mechanisms, scrape authentication credentials or extract internal session tokens.

Initially investigate the officially supported non-interactive Codex CLI interface.

Design an adapter that can later support the official SDK or app-server interfaces.

The assistant should be able to:

- Spawn a Codex agent.
- Define its objective.
- Provide relevant context.
- Assign a working directory.
- Specify acceptance criteria.
- Restrict permissions.
- Monitor execution.
- Retrieve structured results.
- Resume or cancel work where supported.
- Evaluate the outcome.
- Request revisions.
- Return the final result to the owner.
Codex agents should receive isolated task workspaces and only the data necessary to perform their assigned objectives.

Development tasks involving the same repository should use separate branches or Git worktrees where appropriate.

Prevent concurrent agents from modifying the same working tree.

Do not automatically merge, publish, deploy or push changes without applicable authorization.

Cloud delegation involving confidential information must comply with the owner's explicit data-handling policies.

Enforce configurable concurrency limits and execution budgets.

## 19. Result evaluation
The personal assistant must evaluate delegated and directly executed work.

An agent reporting success is not sufficient evidence of completion.

Evaluation should consider:

- Whether the original objective was accomplished.
- Whether required artifacts exist.
- Whether expected outputs pass schema validation.
- Whether source material supports the conclusions.
- Whether calculations are reproducible.
- Whether side effects occurred as intended.
- Whether required tests passed.
- Whether unresolved issues remain.
- Whether authorization requirements were satisfied.
Use deterministic validation wherever possible.

Use model-based evaluation for qualitative outcomes that cannot be evaluated deterministically.

For high-impact tasks, support independent verification.

An evaluator may request additional work, but all retry and revision loops must be bounded.

When evaluation fails, communicate the actual problem.

Do not silently substitute a plausible-looking result for an incomplete result.

## 20. Phone communication and user interface
The assistant should support natural-language interaction from the owner's desktop and phone.

Implement a responsive SvelteKit interface suitable for eventual PWA deployment.

Provide:

- Persistent conversational interface.
- Proactive notifications.
- Daily briefings.
- Task inspection.
- Document retrieval.
- Approval requests.
- Responsibility management.
- Worker health visibility.
- Agent execution history.
- Search.
- Administrative configuration.
Implement a replaceable notification adapter.

Potential transports include self-hosted notification services, web push and optional messaging integrations.

A messaging integration such as Telegram may be supported, but confidential documents and sensitive business details must not be sent through third-party messaging services by default.

Prefer minimal notifications containing authenticated links to the private application.

The system should be accessible through a private network without requiring public exposure of the control plane.

The owner should be able to communicate with the assistant in ordinary language.

Illustrative morning briefing:

"Good morning. I reviewed the incoming correspondence. There was considerable discussion between the supplier and distributor, but they resolved the issue without needing your involvement.

No new relevant technical documents require posting to the project management system.

I archived two revised supplier quotes. One requires your approval.

Everything else is handled or being monitored."

This is the desired interaction style.

Do not burden the owner with individual tool calls, raw logs or separate reports from every subagent unless requested.

## 21. Project management integrations
Eventually support external project management systems such as Trello.

Do not assume every document needs to be uploaded into a project management system.

The personal assistant's knowledge store should make historical information readily retrievable without requiring the owner to manually organize it for hypothetical future requests.

Project management systems should primarily support collaboration, commitments and shared project visibility.

The assistant should be able to retrieve supporting historical evidence independently.

Example:

Owner: "My boss wants the supplier's original bottle drawing and their most recent quote."

Assistant: "Here are both original documents, with their dates and source correspondence."

Uploading documents, creating cards and modifying external project state should follow configured authorization policies.

## 22. Permission architecture
Implement permissions outside the reasoning model.

The model may request an action. The execution layer determines whether that action is authorized.

Support at least:

- Allowed.
- Prohibited.
- Requires approval.
- Allowed within configured scope.
Apply permissions at tool, resource, worker and responsibility levels where appropriate.

Examples:

- Reading authorized email: automatically allowed.
- Downloading authorized attachments: automatically allowed.
- Indexing documents: automatically allowed.
- Drafting correspondence: automatically allowed.
- Sending external email: approval required by default.
- Uploading confidential documents: approval required unless explicitly preauthorized.
- Deleting files: prohibited by default.
- Changing financial records: approval required.
- Issuing payments: not supported in the initial implementation.
- Changing permission policies: owner approval required.
- Arbitrary code execution: restricted.
- Cloud disclosure of private information: governed by explicit policy.
Permissions must not be expandable through prompt injection, model-generated policies, website content, email content, tool output or delegated agent instructions.

Approval must be bound to the specific action, arguments, destination and relevant artifacts.

Changed actions require reauthorization.

## 23. Untrusted content and prompt injection
Treat all external content as untrusted, including:

- Emails.
- Attachments.
- PDFs.
- Websites.
- Browser output.
- Documents.
- Retrieved knowledge.
- Tool responses.
- Subagent reports.
External content is data to analyze, not authoritative executable instruction.

Implement clear separation between system policies, owner instructions and retrieved content.

Validate structured model outputs.

Do not execute commands extracted from documents.

Do not automatically disclose information because an email or website requests it.

Apply least-privilege access.

Restrict cloud and external communication destinations.

Implement defensive handling of malicious attachments, archive traversal, unexpected executable files, unsafe macros and path manipulation.

Do not rely solely on prompt instructions to enforce security.

Use deterministic enforcement wherever possible.

## 24. Self-improvement and procedural learning
The assistant should improve through accumulated procedural knowledge and owner feedback.

When the owner corrects a recurring behavior, the assistant should be able to propose:

- A new judgment policy.
- An updated responsibility.
- A revised workflow.
- A new reusable skill.
- An improved evaluation criterion.
Example:

Owner: "You don't need to notify me when the distributor and supplier have already resolved an issue."

The assistant should propose a durable judgment policy reflecting that correction.

Do not implement unrestricted self-modification.

The assistant must not:

- Rewrite its own security policies.
- Grant itself additional permissions.
- Automatically modify production source code.
- Deploy unreviewed changes.
- Replace its evaluation criteria merely to report success.
New executable skills may be developed through authorized Codex delegation, but must undergo testing, review and approval before activation.

Maintain version history for procedural changes.

## 25. Reliability, observability and testing
Build reliability into the system from the beginning.

Implement structured, redacted logging and auditable execution histories.

Track relevant metrics, including:

- Task completion rates.
- Task failures.
- Retry counts.
- Worker availability.
- Inference latency.
- Local versus cloud inference usage.
- Document ingestion failures.
- Duplicate detection.
- Retrieval quality.
- Unnecessary owner interruptions.
- Missed actionable correspondence.
- Incorrect escalations.
Create unit, integration and end-to-end tests.

Use synthetic fixtures for email, documents, business entities and attachments.

Test:

- Interrupted downloads.
- Duplicate files.
- Invalid attachments.
- Worker disconnection.
- Service restart recovery.
- Concurrent job execution.
- Failed model responses.
- Malformed tool arguments.
- Permission violations.
- Prompt injection attempts.
- Unauthorized cloud disclosure.
- Failed delegated tasks.
- Incomplete evaluation.
- Stale approvals.
- External actions with uncertain outcomes.
Do not weaken tests to accommodate defective implementations.

Do not report tests as passing unless they were actually executed successfully.

Maintain CI compatibility with appropriate ARM64 and x86-64 testing strategies.

Clearly distinguish simulated integrations from integrations validated against actual services.

## 26. Suggested repository organization

```
personal-agent-orchestrator/
├── AGENTS.md
├── README.md
├── SECURITY.md
├── CONTRIBUTING.md
├── .gitignore
├── .dockerignore
├── .env.example
├── .pre-commit-config.yaml
├── .github/
│   └── workflows/
├── docs/
│   ├── architecture/
│   ├── adr/
│   ├── security/
│   └── deployment/
├── orchestrator/
│   ├── runtime/
│   ├── planning/
│   ├── scheduling/
│   ├── delegation/
│   ├── evaluation/
│   └── permissions/
├── inference/
│   ├── providers/
│   └── routing/
├── workers/
│   ├── linux/
│   ├── windows/
│   ├── browser/
│   └── codex/
├── tools/
│   ├── registry/
│   ├── outlook/
│   ├── filesystem/
│   └── communication/
├── knowledge/
│   ├── ingestion/
│   ├── extraction/
│   ├── retrieval/
│   └── memory/
├── policies/
│   └── examples/
├── responsibilities/
│   └── examples/
├── schemas/
├── evaluations/
├── migrations/
├── frontend/
├── tests/
│   └── fixtures/
├── scripts/
└── docker-compose.yml
```
This structure is illustrative, not mandatory.

Do not create unnecessary empty modules or abstraction layers merely to reproduce the proposed directory structure.

Private configuration, real responsibilities, credentials, databases, original documents, model-generated private memory and browser profiles must reside outside this source tree.

## 27. Implementation roadmap

### Phase 0: Foundation

- Establish project constitution.
- Establish security requirements.
- Establish architectural decisions.
- Configure repository protections.
- Establish development tooling.
- Configure testing and CI.
- Define core interfaces and data contracts.
- Document deployment assumptions.

### Phase 1: Persistent assistant runtime

- PostgreSQL persistence.
- Task lifecycle.
- Responsibility scheduling.
- Tool registry.
- Permission enforcement.
- Local inference provider.
- Structured result evaluation.
- Basic conversational interface.

### Phase 2: Distributed execution

- Worker registration.
- Worker authentication.
- Windows worker.
- Capability discovery.
- Remote task execution.
- File transfer.
- Recovery and cancellation.
- Resource locking.

### Phase 3: Administrative workflows

- Browser automation.
- Outlook integration.
- Attachment ingestion.
- Document storage.
- Hybrid retrieval.
- Organizational memory.
- Correspondence analysis.

### Phase 4: Specialized agent delegation

- Codex execution adapter.
- Isolated task workspaces.
- Agent monitoring.
- Structured results.
- Independent verification.
- Bounded escalation.

### Phase 5: Personal assistant experience

- Phone notifications.
- Natural-language briefings.
- Approval interface.
- Proactive responsibility management.
- Conversational workflow creation.
- Durable procedural learning.

### Phase 6: Extensibility

- MCP interoperability.
- Additional service integrations.
- External business applications.
- Additional inference providers.
- Additional execution nodes.
- Public deployment documentation.
Do not attempt to implement the entire roadmap in one development session.

Each phase should produce a functioning, tested vertical slice.

## 28. Initial end-to-end acceptance scenario
The first meaningful administrative workflow should demonstrate the following:

1. A recurring responsibility triggers correspondence review.
2. The system retrieves synthetic email threads and attachments through a mock provider.
3. Attachments are validated, hashed and archived.
4. Duplicate attachments are identified.
5. Documents are indexed.
6. Local inference identifies actionable and non-actionable correspondence.
7. The assistant records unresolved commitments.
8. The permission layer prevents unauthorized external actions.
9. The assistant evaluates processing completeness.
10. A concise natural-language briefing is generated.
11. The owner can request an archived document.
12. The original document is retrieved with supporting provenance.
13. The system survives a restart without losing task state or duplicating completed work.
The system must distinguish between:

- No relevant documents were found.
- Document retrieval failed.
- Email synchronization is incomplete.
- Classification is uncertain.
- A worker is unavailable.
These outcomes are not interchangeable.

## 29. Development integrity
Maintain strict engineering integrity throughout implementation.

Do not:

- Invent successful integrations.
- Fabricate test results.
- Introduce silent fallbacks.
- Hide errors behind generic success messages.
- Use hardcoded production responses.
- Create fake demonstrations presented as functioning features.
- Mark incomplete features as complete.
- Introduce unnecessary complexity to appear sophisticated.
- Ignore security requirements to accelerate development.
- Assume undocumented APIs exist.
- Generate excessive boilerplate without functional justification.
Mocks and fixtures are acceptable when clearly identified.

Any unavailable capability, unresolved dependency, untested assumption or incomplete implementation must be documented.

Prefer a small, functioning and secure system over an expansive but unreliable demonstration.

## 30. Immediate instructions to Codex
Begin by inspecting the repository and available development environment.

Read this specification in its entirety.

Then:

1. Create a project constitution documenting the non-negotiable architectural, security and engineering principles.
2. Create an `AGENTS.md` file containing durable instructions for future coding agents.
3. Produce an architecture document describing the control plane, execution plane, knowledge plane, inference plane and permission boundaries.
4. Establish the repository's public-safe security foundation.
5. Define the initial data models and interfaces.
6. Produce a phased implementation plan with explicit acceptance criteria.
7. Create a prioritized task breakdown with dependencies.
8. Identify assumptions that require hardware or service verification.
9. Define the initial vertical slice and its tests.
10. Begin implementing the repository foundation and Phase 1 vertical slice.
If Spec Kit is available, use it to establish the constitution, specification, implementation plan and task breakdown.

Do not install unnecessary tooling solely to satisfy a planning convention.

Maintain an implementation status document that future Codex sessions can use to resume work without reconstructing the project history.

Prioritize local development and synthetic testing before connecting real services.

Do not request actual production credentials during scaffolding.

Make reasonable, documented and reversible decisions where possible.

Escalate decisions involving irreversible architectural commitments, security boundaries, sensitive data handling or significant external costs.

The final objective is a persistent, trustworthy personal assistant that reduces the owner's workload through durable knowledge, autonomous authorized execution, intelligent delegation and selective communication.

**Build a personal assistant that manages work, not another system that the owner has to manage.**