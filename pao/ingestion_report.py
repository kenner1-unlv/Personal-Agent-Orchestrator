"""Owner-operated receipt report, using the EXISTING Telegram inbox/outbox. No inference."""

import argparse
import hashlib
import json
import re
import tomllib
from pathlib import Path

from pao.chat_config import private_text
from pao.chat_identity import Owner
from pao.chat_store import ChatStore
from pao.intake_models import IntakeError
from pao.intake_wire import load_intake


def render(receipt):
    code = receipt.get("code")
    if code not in {
        "intake_ready",
        "no_observed_changes",
        "incomplete_exports",
        "observed_source_gaps",
    }:
        raise IntakeError("report_receipt_not_terminal")
    counts = {}
    for key in ("accepted_changed_files", "observed_missing_files", "incomplete_exports"):
        value = receipt.get(key)
        if type(value) is not int or not 0 <= value <= 100000:
            raise IntakeError("report_receipt_invalid")
        counts[key] = value
    for key in ("body_decode_failures", "body_read_truncated"):
        value = receipt.get(key, 0)
        if type(value) is not int or not 0 <= value <= 100000:
            raise IntakeError("report_receipt_invalid")
        counts[key] = value
    if any(counts[k] for k in counts if k != "accepted_changed_files") or code in {
        "incomplete_exports",
        "observed_source_gaps",
    }:
        if code == "no_observed_changes" and counts["accepted_changed_files"] == 0:
            return "No new or changed exported files. Existing ingestion/indexing warnings need attention; filing has not run."
        return "Ingestion check needs attention: incomplete, missing or unreadable files were found. Nothing was moved or deleted by this check; filing has not run."
    if code == "no_observed_changes":
        if counts["accepted_changed_files"] != 0 or receipt.get("checkpoint_advanced") is not False:
            raise IntakeError("report_receipt_invalid")
        return "Nothing new—all caught up at this exported-folder check. No files were moved; filing has not run."
    if receipt.get("checkpoint_advanced") is not True:
        raise IntakeError("report_receipt_invalid")
    return (
        f"Ingestion finished: {counts['accepted_changed_files']} new or updated files archived. "
        "This checks the exported folder, not Outlook mailbox freshness. Filing has not run yet."
    )


def verified_report(intake, notice_id):
    if not isinstance(notice_id, str) or not re.fullmatch(r"[a-f0-9]{64}", notice_id):
        raise IntakeError("report_notice_invalid")
    # Only the canonical persisted receipt is trusted, never worker/model-provided report text.
    with intake.connection() as c:
        grant = intake.grant()
        row = intake._notice(c, notice_id, grant)
        if row is None or row[2] not in {"ready", "observed"} or not row[4]:
            raise IntakeError("report_receipt_unavailable")
        notice, _, _, _, receipt = row
        intake._authorize(c, notice)
        snapshot, inventory, _ = intake._folder(c, grant)
        if receipt.get("notice_id") != notice_id or receipt.get("snapshot_sha256") != snapshot:
            raise IntakeError("report_receipt_stale")
        ready = c.execute(
            "SELECT ready FROM pao_knowledge.inventories WHERE inventory_sha256=%s FOR SHARE",
            (snapshot,),
        ).fetchone()
        if ready != (True,):
            raise IntakeError("report_checkpoint_unindexed")
        count, failed, truncated = c.execute(
            "SELECT count(*),count(*) FILTER(WHERE metadata->'body_decode_failed'='true'::jsonb),"
            "count(*) FILTER(WHERE metadata->'body_read_truncated'='true'::jsonb) "
            "FROM pao_knowledge.documents WHERE inventory_sha256=%s",
            (snapshot,),
        ).fetchone()
        if count != len({f.message_id for f in inventory.files}):
            raise IntakeError("report_checkpoint_incomplete")
        # Unchanged messages retain these canonical diagnostics across new receipts/checkpoints.
        # Receipt fields alone count only this intake's changed messages and can omit old failures.
        render(receipt)  # Validate any explicit counters before merging checkpoint diagnostics.
        report = dict(receipt)
        report["body_decode_failures"] = max(failed, receipt.get("body_decode_failures", 0))
        report["body_read_truncated"] = max(truncated, receipt.get("body_read_truncated", 0))
        return render(report)


def enqueue(chat, notice_id, text):
    """Private trusted caller only. Negative IDs cannot collide with Telegram's positive IDs.

    Reuses control notifications so the existing sender needs no upgrade or second outbox.
    Reports contain fixed aggregate observations only and never enter model chat history.
    """
    key = "pao-ingestion-report:" + notice_id
    return enqueue_control(chat, key, text)


def enqueue_control(chat, key, text):
    """Trusted deterministic report renderers only; never a model-exposed send tool."""
    if not re.fullmatch(r"pao-(?:ingestion-report|filebot-summary):[a-f0-9]{64}", key):
        raise IntakeError("report_key_invalid")
    if not isinstance(text, str) or not 1 <= len(text) <= 1000:
        raise IntakeError("report_text_invalid")
    number = -1 - int(hashlib.sha256(key.encode()).hexdigest()[:15], 16)
    with chat.connect() as c:
        settings = c.execute(
            "SELECT paused FROM pao_chat.settings WHERE id=1 FOR UPDATE"
        ).fetchone()
        chat._verify(c)  # Exact owner binding rechecked AFTER acquiring the settings lock.
        prior = c.execute(
            "SELECT content,reply,kind,state FROM pao_chat.inbox WHERE update_id=%s FOR UPDATE",
            (number,),
        ).fetchone()
        if prior:
            if (prior["content"], prior["reply"], prior["kind"]) != (key, text, "control"):
                raise IntakeError("report_identity_conflict")
            return {"code": "report_already_recorded", "state": prior["state"]}
        if settings["paused"]:
            return {"code": "report_paused"}
        pending = c.execute(
            "SELECT count(*) AS n FROM pao_chat.inbox WHERE state IN ('queued','processing','ready','sending')"
        ).fetchone()["n"]
        if pending >= 100:
            raise IntakeError("report_queue_full")
        c.execute(
            "INSERT INTO pao_chat.inbox(update_id,content,kind,state,reply) VALUES(%s,%s,'control','ready',%s)",
            (number, key, text),
        )
    return {"code": "report_queued", "delivery_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--intake-settings", required=True, type=Path)
    parser.add_argument("--chat-settings", required=True, type=Path)
    parser.add_argument("--notice-id", required=True)
    parser.add_argument("--enqueue", action="store_true")
    args = parser.parse_args()
    try:
        intake = load_intake(args.intake_settings)
        text = verified_report(intake, args.notice_id)
        # Read only the existing DSN/owner paths; never load Telegram's token here.
        settings = tomllib.loads(private_text(args.chat_settings))
        identity = json.loads(private_text(Path(settings["owner_file"])))
        chat = ChatStore(
            private_text(Path(settings["database_url_file"])),
            Owner(identity["user_id"], identity["chat_id"]),
        )
        result = (
            enqueue(chat, args.notice_id, text)
            if args.enqueue
            else {"code": "report_verified_preview"}
        )
        print(json.dumps(result), flush=True)  # No report text, IDs, credentials or sources.
        return 0
    except Exception:  # noqa: BLE001 -- private parser/DB/configuration details never leave boundary
        print('{"code":"ingestion_report_failed"}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
