# Fresh Filebot agents, persistent permissions

Candidate linked to [issue65](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/65).
This replaces the requirement to keep one particular Filing chat open. It does not activate a
schedule, grant account access, or establish complete-loop live evidence.

## Job contract and recovery

The trusted [AgentProfile](../pao/agent_contracts.py) pins the Filebot role bytes, provider config,
workspace, existing ledger binding and service-scope digest. One Orin run produces one stable AHP
session URI. [Orin's creation journal](../pao/agent_sessions.py) commits create_requested BEFORE
the Windows bridge calls the supported createSession method. Reconnect observes that exact URI;
a lost creation reply or missing retained session never starts a replacement agent. A ready,
scope-checked session is required before the existing turn-dispatch fence permits delivery.

Job turnover does not reset the existing Filebot ledger, checkpoints or reporting outbox. The
[role](../pao/roles/filebot.md) asks for deduplication, descriptive filing copies, original
preservation and source-linked discrepancy/deadline summaries. These instructions are NOT an
authorization mechanism. The enrolled native host/provider/tool configuration must independently
enforce restrictions. Do not assume a custom agent's tools frontmatter restricts Codex tools.

If session creation fails before any turn starts, inspect the native host, then the owner-only
abandon-unstarted-agent operator command can fence the run incomplete without deleting evidence.
It refuses dispatched turns; uncertain external work still requires reconciliation.

## Provision credentials once, not once per job

Credentials and browser state live in owner-only private Orin runtime storage outside Git.
Persistent browser profiles are tied to the service credential handle, NOT the agent/run ID.
An already authenticated session is reused. A reviewed adapter may perform normal sign-in with
saved credentials or supported refresh automatically. Actual MFA/CAPTCHA or rejected credentials
stop that source as authentication_required. No MFA bypass, guessed credentials or retry loop.

[Private provisioning](../pao/agent_permissions.py) uses hidden terminal prompts and prints only
an opaque handle. Never paste credentials into chat, a command argument, model input or Git.
Do not record Playwright traces, request headers or browser-state exports containing secrets.
SSH encrypts transport; mode0700/0600 is access control, not disk encryption. Windows enrollment
also requires restrictive owner/System ACLs; POSIX mode checks do not establish Windows ACLs.

After the reviewed package is installed in the existing hourly runtime, the SSH-terminal command
shape is (use that installation's Python path, not a source checkout):

```sh
<installed-python> -m pao.agent_permissions --runtime-root /data/pao/config/filebot-access init
<installed-python> -m pao.agent_permissions --runtime-root /data/pao/config/filebot-access provision --service park_street
```

Repeat provision once for distill_x5, trello and bev_ops_tower as needed. Browser services save
username/password plus a reusable private profile; Trello saves API credentials; Tower currently
accepts a supported bearer credential. Refresh/browser integration for Tower must be verified
against its actual authentication contract before activation. These are command templates, not a
claim that this candidate is installed. Expired credentials may need replacement; ordinary jobs
must not ask the owner to log in repeatedly.

## Separate permissions and adapter readiness

Storing credentials does not enable a grant. Owner-reviewed private grants specify exact origin,
resource IDs, allowed operations and expiry; they are reloaded on EVERY action before credential
resolution. The capability-scope digest excludes secret handles, activation flags and expiry;
it is separate from the complete workflow policy digest, avoiding a circular policy dependency.

| Service | Proposed bounded standing scope | Still needed privately |
| --- | --- | --- |
| Trello | Read cards; approved routine create/move/attach | Exact boards, lists, transitions and artifact destinations |
| Park Street | Sales Invoices, Inventory Overview, Sales Orders Summary, Shipments | Exact origin, account/report IDs, reviewed official controls/API |
| DISTILL x5 | Finished Products Inventory, Supplies Inventory | Exact origin, account/report IDs, reviewed official controls/API |
| Bev Ops Tower | Read inventory/production/reports, download report, propose import | Stable origin and resource IDs, supported authentication contract |

No operation in this contract sends external replies or commits inventory uploads. Those need
owner review and separately reviewed functionality; a document or model cannot add permissions.

[ServiceBroker](../pao/service_broker.py) requires an injected adapter and the EXISTING durable
ledger/outbox. Missing grants return permissions_required; a missing concrete adapter returns
integration_unavailable before secret loading. The ledger must atomically reserve effect keys,
independently verify provider receipts, confirm only accepted results, and retain uncertainty.
Cross-job duplicate writes are suppressed; uncertain sends are not retried. No second business
ledger or outbox is introduced here. The original Filebot adapter must be bound and reviewed;
an in-memory test ledger is not a production implementation.

## Evidence and remaining activation gates

Synthetic tests cover session creation/reconnect/lost replies, policy scopes/revocation, existing-
ledger broker deduplication and saved-session/automatic-login behavior. They do not establish
real site selector compatibility, download coverage, credential validity or connected filing.
Concrete service/report adapters, persistent-browser supervisor and Filebot ledger/source tools
must still be verified. No authenticated website, private business document or credential was
used for this candidate. The schedule and live Filebot dispatch remain disabled pending reviewed
installation and a supervised export/archive/handoff/summary/Telegram/restart acceptance run.
