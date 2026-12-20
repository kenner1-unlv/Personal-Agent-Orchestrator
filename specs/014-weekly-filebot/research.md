# Research and decisions

## Supported bridge

Decision: official AHP client plus VS Code's published authenticated local endpoint. A read-only
native probe found the exact existing Filing session/default chat and negotiated AHP1.0.0.
No business turn was sent by that probe.

Sources: [agent host](https://code.visualstudio.com/docs/agents/concepts/agent-host),
[local endpoint contract](https://github.com/microsoft/vscode/blob/main/src/vs/platform/agentHost/LOCAL_ENDPOINT.md),
[SDK](https://github.com/microsoft/agent-host-protocol/tree/main/clients/typescript).
Discovery contains secrets; consume only inside application memory. Never log endpoint output,
WebSocket errors, frames or chat snapshots. Rejected: guessed endpoints/pipe paths, public listener,
new Codex threads masquerading as the existing session, harness-only messaging as a native API.
`dispatch()` returns a local sequence, NOT acceptance. Match the host echo's exact turn/channel/
client identity or reconcile the retained exact turn. Missing history does not prove absence.
No tool confirmation, permission change or authentication response is implemented.

## Source integrity and Outlook

Read-only research confirmed [verified_sources](../../pao/corpus_cli.py) verifies the whole corpus.
Incremental [accept/finish](../../pao/intake_store.py) has receipts but needs a reusable final-ready
receipt/original resolver. Pure byte validation is not durable acceptance. An opaque ref must bind
final-ready snapshot membership, receipt, exact object, manifest and bytes; equal hashes alone do
not identify the original object.

The existing Outlook adapter is an Inbox/lookback local snapshot, not an AllMail sync barrier.
Add a separate pinned capability and preserve the populated destination. Mailbox address is not
necessarily profile name. Wrong running profile fails closed. Never invoke send/receive methods
that could send queued mail. Elapsed time or one sync-end event alone is not server completeness.

## Reporting and existing ledger

Current Tower workflow's four routine Park Street imports: Sales Invoices, Inventory Management
Overview, Sales Orders, Shipments. Per-SKU Inventory Transactions is not a fifth routine import.
DISTILL x5: Finished Products Inventory, Supplies Inventory. Official controls/auth still require
verification; no API or report URL is invented.
Filing technical preflight confirmed an existing source/upload ledger and reporting outbox.
Reporting `prepare/claim/confirm` is NOT an intake endpoint. Do not copy the ledger into PAO.
