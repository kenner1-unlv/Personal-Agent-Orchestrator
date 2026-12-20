"""Owner-side finite read-only Filebot collection and draft-summary notification."""

import argparse
import json
import re
import tomllib
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

from pao.chat_config import private_text
from pao.chat_identity import Owner
from pao.chat_store import ChatStore
from pao.filebot_contracts import FilebotHandoff, FilebotSummary, WorkflowError, fingerprint
from pao.filebot_material import body_document
from pao.filebot_wire import load_server, verify_material
from pao.ingestion_report import enqueue_control
from pao.intake_wire import load_intake


def prepare(workflows, policy, intake, notice_id, message_ids):
    """One explicitly selected, small verified packet. Never silently truncate the workset."""
    if (
        not policy.agent_profile
        or not policy.collection_enabled
        or policy.agent_profile.transport != "codex_exec"
        or policy.websites
        or not 1 <= len(message_ids) <= 2
        or len(set(message_ids)) != len(message_ids)
        or not isinstance(notice_id, str)
        or not re.fullmatch(r"[a-f0-9]{64}", notice_id)
        or any(not isinstance(m, str) or not re.fullmatch(r"[a-f0-9]{64}", m) for m in message_ids)
    ):
        raise WorkflowError("filebot_review_scope_invalid")
    with workflows.connection() as c:
        collected_at = c.execute("SELECT clock_timestamp()").fetchone()[0]
    documents = []
    bundles = []
    for message_id in message_ids:
        document, sources = body_document(intake, notice_id, message_id, collected_at=collected_at)
        documents.append(document)
        bundles.append(sources)
    sources = tuple(source for bundle in bundles for source in bundle)
    if (
        len(sources) > policy.max_files
        or sum(s.byte_size for s in sources) > policy.max_bytes
        or len({s.reference_id for s in sources}) != len(sources)
        or len(json.dumps([d.model_dump(mode="json") for d in documents]).encode())
        + len(json.dumps([s.model_dump(mode="json") for s in sources]).encode())
        > 50000
    ):
        raise WorkflowError("filebot_material_budget_exceeded")
    # All known data/policy validation is read-only and precedes creating an active slot.
    key = "review-" + fingerprint([notice_id, sorted(message_ids), policy.digest])[:48]
    run_id = workflows.enqueue(policy, key)
    existing = workflows.status(run_id)
    if existing["state"] != "queued":
        return {"code": "filebot_review_already_recorded", "run_id": str(run_id)}
    fence = workflows.claim(run_id, policy.digest)
    for sources in bundles:
        for source in sources:
            # Membership in this independently verified bundle; wire reopens originals again
            # before disclosure/dispatch. Avoid quadratic rehashing of attachment groups.
            def verify(candidate, current=sources):
                return candidate in current

            workflows.record_source(run_id, fence, source, verify)
    workflows.source_outcome(run_id, fence, "outlook", "archive_verified")
    handoff = workflows.seal_intake(run_id, fence, documents=tuple(documents))
    return {"code": "filebot_review_pending", "run_id": str(handoff.run_id)}


def notify(workflows, chat, run_id):
    run_id = UUID(str(run_id))
    with workflows.connection() as c:
        row = c.execute(
            "SELECT h.handoff,h.result,h.ack,h.state,r.state FROM pao_filebot.handoffs h "
            "JOIN pao_filebot.runs r ON r.id=h.run_id WHERE h.run_id=%s",
            (run_id,),
        ).fetchone()
    if not row or row[3:] != ("summary_received", "awaiting_owner_review"):
        raise WorkflowError("filebot_summary_not_ready")
    h = FilebotHandoff.model_validate_json(json.dumps(row[0]))
    if h.run_id != run_id:
        raise WorkflowError("filebot_summary_run_mismatch")
    result = FilebotSummary.model_validate_json(json.dumps(row[1]))
    result.verify_handoff(h)
    if (
        not h.agent_profile
        or h.agent_profile.transport != "codex_exec"
        or not row[2]
        or not isinstance(row[2].get("ledger_snapshot_sha256"), str)
    ):
        raise WorkflowError("filebot_ledger_evidence_missing")
    verify_material(workflows, h)
    lines = ["Filebot draft review — no filing performed. Owner review required."]
    if h.agent_profile.profile_id == "filebot-readonly-synthetic":
        lines = ["Filebot synthetic test — no real business documents reviewed or filed."]
    if not result.items:
        lines.append("No decisions, discrepancies or deadlines proposed from this packet.")
    for item in result.items[:3]:
        preview = " ".join(item.text.split())
        for reference in item.source_refs:
            preview = preview.replace(reference, "[source]")
        if len(preview) > 200:
            preview = preview[:180] + " [display truncated]"
        date = item.source_date.date().isoformat() if item.source_date else "unknown"
        lines.append(f"{item.kind.replace('_', ' ').capitalize()}: {preview} (source date: {date})")
        if item.deadline is not None:
            due = item.deadline.astimezone(ZoneInfo("America/Los_Angeles")).strftime(
                "%Y-%m-%d %H:%M %Z"
            )
            lines.append("Proposed deadline: " + due)
    if len(result.items) > 3:
        lines.append(f"{len(result.items) - 3} more items retained for review.")
    key = "pao-filebot-summary:" + fingerprint(str(run_id))
    return enqueue_control(chat, key, "\n".join(lines))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("prepare")
    collect.add_argument("--notice-id", required=True)
    collect.add_argument("--message-id", required=True, action="append")
    report = commands.add_parser("notify")
    report.add_argument("--run-id", required=True, type=UUID)
    report.add_argument("--chat-settings", required=True, type=Path)
    args = parser.parse_args()
    try:
        workflows, policy, _ = load_server(args.settings)
        if args.command == "prepare":
            path = getattr(workflows, "intake_settings_file", None)
            if not path:
                raise WorkflowError("filebot_source_interface_unconfigured")
            result = prepare(
                workflows, policy, load_intake(Path(path)), args.notice_id, args.message_id
            )
        else:
            config = tomllib.loads(private_text(args.chat_settings))
            owner = json.loads(private_text(Path(config["owner_file"])))
            chat = ChatStore(
                private_text(Path(config["database_url_file"])),
                Owner(owner["user_id"], owner["chat_id"]),
            )
            result = notify(workflows, chat, args.run_id)
        print(json.dumps(result), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- no private data/parser/DB errors cross operator boundary
        print('{"code":"filebot_review_operation_failed"}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
