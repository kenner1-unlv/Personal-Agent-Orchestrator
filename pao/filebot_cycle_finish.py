"""Orin finite collection finish, not business-filing completion or delivery proof.

Only existing workflow events/summary and owner outbox receipts are used. Worker
counts and queue digests remain explicitly reported assertions. Current canonical
intake bindings and the owner report receipt are independently checked server-side.
"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from pao.filebot_contracts import WeeklyPolicy, WorkflowError, fingerprint
from pao.filebot_notify_wire import OUTAGE_TEXT
from pao.intake_models import inventory_sha

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Count = Annotated[int, Field(ge=0, le=100000)]


class ReportedCounts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    candidates: Count
    verified_uploads: Count
    duplicates: Count
    held: Count
    uncertain: Count
    pending_auth: Count
    processed: Count


class CycleFinishReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    run_id: UUID
    lease_fence: Annotated[int, Field(ge=1, le=2**31 - 1)]
    intake_notice_id: Digest
    inventory_sha256: Digest
    queue_snapshot_sha256: Digest
    owner_report_key: Annotated[str, Field(pattern=r"^pao-filebot-summary:[a-f0-9]{64}$")]
    status: Literal["awaiting_owner_review", "authentication_required"]
    counts: ReportedCounts
    source_refs: Annotated[tuple[Digest, ...], Field(max_length=25)] = ()


def report_key(run_id: UUID) -> str:
    return "pao-filebot-summary:" + fingerprint(str(run_id))


def _existing(row, finish_key):
    if not row or not isinstance(row[0], list):
        raise WorkflowError("finite_cycle_run_invalid")
    found = [
        event
        for event in row[0]
        if isinstance(event, dict) and event.get("type") == "finite_cycle_outcome"
    ]
    if len(found) > 1:
        raise WorkflowError("finite_cycle_event_conflict")
    if found:
        event = found[0]
        if event.get("finish_key") != finish_key or row[1] != event.get("status"):
            raise WorkflowError("finite_cycle_finish_conflict")
        return event
    return None


def _outbox(chat, c, report):
    settings = c.execute("SELECT paused FROM pao_chat.settings WHERE id=1 FOR SHARE").fetchone()
    if not settings:
        raise WorkflowError("finite_cycle_owner_missing")
    chat._verify(c)
    number = -1 - int(hashlib.sha256(report.owner_report_key.encode()).hexdigest()[:15], 16)
    row = c.execute(
        "SELECT content,reply,kind,state FROM pao_chat.inbox WHERE update_id=%s FOR SHARE",
        (number,),
    ).fetchone()
    if (
        not row
        or row["content"] != report.owner_report_key
        or row["kind"] != "control"
        or row["state"] not in {"ready", "sending", "sent", "uncertain"}
        or not isinstance(row["reply"], str)
        or not 1 <= len(row["reply"]) <= 1000
    ):
        raise WorkflowError("finite_cycle_report_not_recorded")
    if report.status == "authentication_required" and row["reply"] != OUTAGE_TEXT:
        raise WorkflowError("finite_cycle_auth_report_mismatch")
    return row["state"]


def _intake(intake, c, report):
    grant = intake.grant()
    row = intake._notice(c, report.intake_notice_id, grant)
    if row is None:
        raise WorkflowError("finite_cycle_intake_missing")
    notice, _, state, _, receipt = row
    grant, _ = intake._authorize(c, notice)
    current, inventory, catalog = intake._folder(c, grant)
    if (
        not isinstance(receipt, dict)
        or state not in {"ready", "observed"}
        or receipt.get("code") not in {"intake_ready", "no_observed_changes"}
        or receipt.get("notice_id") != report.intake_notice_id
        or receipt.get("snapshot_sha256") != current
        or report.inventory_sha256 != current
        or inventory_sha(inventory) != current
    ):
        raise WorkflowError("finite_cycle_intake_not_current")
    if (
        receipt["code"] == "intake_ready"
        and (state != "ready" or receipt.get("checkpoint_advanced") is not True)
    ) or (
        receipt["code"] == "no_observed_changes"
        and (
            state != "observed"
            or receipt.get("checkpoint_advanced") is not False
            or receipt.get("accepted_changed_files") != 0
        )
    ):
        raise WorkflowError("finite_cycle_receipt_invalid")
    if len(set(report.source_refs)) != len(report.source_refs):
        raise WorkflowError("finite_cycle_source_refs_invalid")
    bindings = []
    for digest in report.source_refs:
        matches = [
            item
            for item in inventory.files
            if item.sha256 == digest and item.name.startswith("attachment-")
        ]
        if not matches:
            raise WorkflowError("finite_cycle_original_reference_missing")
        for item in matches:
            pointer = catalog.get(item.relative)
            if (
                not isinstance(pointer, dict)
                or pointer.get("sha256") != item.sha256
                or pointer.get("filename") != item.name
                or pointer.get("size") != item.size
                or not pointer.get("archive_id")
                or not pointer.get("object_path")
            ):
                raise WorkflowError("finite_cycle_original_binding_invalid")
            bindings.append(
                {
                    "relative": item.relative,
                    "message_id": item.message_id,
                    "sha256": item.sha256,
                    "source": pointer,
                }
            )
            if len(bindings) > 250:
                raise WorkflowError("finite_cycle_source_binding_bound")
    return notice, grant, receipt, bindings


def _recorded(row, report, policy, finish_key):
    event = _existing(row, finish_key)
    if row[2] != policy.digest or row[3] != report.lease_fence:
        raise WorkflowError("finite_cycle_policy_or_fence_mismatch")
    if event is not None and (
        event.get("report") != report.model_dump(mode="json")
        or event.get("status") != report.status
    ):
        raise WorkflowError("finite_cycle_finish_conflict")
    return event


def _historical_intake(intake, c, report, event):
    """Authorize receipt lookup, not new work against a superseded inventory."""
    grant = intake.grant()
    row = intake._notice(c, report.intake_notice_id, grant)
    if row is None:
        raise WorkflowError("finite_cycle_intake_missing")
    notice, _, state, _, receipt = row
    grant, _ = intake._authorize(c, notice)
    if (
        grant.scope_sha256() != event.get("grant_scope_sha256")
        or state not in {"ready", "observed"}
        or not isinstance(receipt, dict)
        or receipt != event.get("receipt")
        or receipt.get("notice_id") != report.intake_notice_id
        or receipt.get("snapshot_sha256") != report.inventory_sha256
    ):
        raise WorkflowError("finite_cycle_historical_receipt_invalid")
    return notice, grant


def finish_cycle(workflows, intake, chat, policy, report):
    """Terminal finite collection receipt; exact lost-ack replay is read-only/idempotent.

    Trusted controller invokes this after candidates/report persistence. Models cannot
    grant authority; reported upload counts do not prove individual remote operations.
    Current intake grant and exact owner outbox are revalidated even on exact replay.
    """
    try:
        report = CycleFinishReport.model_validate_json(
            report.model_dump_json()
            if isinstance(report, CycleFinishReport)
            else json.dumps(report)
        )
        policy = WeeklyPolicy.model_validate_json(policy.model_dump_json())
    except (ValueError, TypeError, AttributeError):
        raise WorkflowError("finite_cycle_report_invalid") from None
    if not policy.collection_enabled or (
        report.status != "authentication_required"
        and report.owner_report_key != report_key(report.run_id)
    ):
        raise WorkflowError("finite_cycle_policy_or_report_key_invalid")
    encoded = report.model_dump(mode="json")
    finish_key = fingerprint(encoded)
    # Peek without a row lock; all authority/row locks below keep the same order:
    # intake notice/folder -> owner settings/report -> workflow run. A historical
    # receipt lookup does not require its superseded inventory to remain current.
    with workflows.connection() as c:
        peek = c.execute(
            "SELECT events,state,policy_sha,lease_fence FROM pao_filebot.runs WHERE id=%s",
            (report.run_id,),
        ).fetchone()
        replay = _recorded(peek, report, policy, finish_key)
    with intake.connection() as ic, chat.connect() as cc, workflows.connection() as wc:
        if replay is not None:
            notice, grant = _historical_intake(intake, ic, report, replay)
        else:
            notice, grant, receipt, bindings = _intake(intake, ic, report)
        outbox_state = _outbox(chat, cc, report)
        row = wc.execute(
            "SELECT events,state,policy_sha,lease_fence FROM pao_filebot.runs "
            "WHERE id=%s FOR UPDATE",
            (report.run_id,),
        ).fetchone()
        existing = _recorded(row, report, policy, finish_key)
        if existing is not None:
            if replay is not None and existing != replay:
                raise WorkflowError("finite_cycle_finish_conflict")
            # Recheck revocable grant settings after outbox/row checks even for the
            # read-only path; no lease extension, event or business action is replayed.
            fresh, _ = intake._authorize(ic, notice)
            if fresh.scope_sha256() != existing.get("grant_scope_sha256"):
                raise WorkflowError("finite_cycle_grant_changed")
            return {"code": "finite_cycle_already_recorded", "outcome": existing}
        if replay is not None:
            raise WorkflowError("finite_cycle_finish_conflict")
        leased = workflows._lease(wc, report.run_id, report.lease_fence)
        if leased.digest != policy.digest:
            raise WorkflowError("finite_cycle_policy_or_fence_mismatch")
        event = {
            "type": "finite_cycle_outcome",
            "finish_key": finish_key,
            "status": report.status,
            "report": encoded,
            "receipt": receipt,
            "source_bindings": bindings,
            "grant_scope_sha256": grant.scope_sha256(),
            "owner_report_state_observed": outbox_state,
            "evidence_level": "reported_worker_not_verified_final",
            "collection_loop_finished": True,
            "business_filing_completed": False,
            "owner_review_required": True,
            "delivery_verified": False,
        }
        summary = {
            "status": report.status,
            "evidence_level": "reported_worker_not_verified_final",
            "worker_reported_counts": report.counts.model_dump(),
            "queue_snapshot_sha256": report.queue_snapshot_sha256,
            "business_filing_completed": False,
            "owner_review_required": True,
            "delivery_verified": False,
            "owner_report_key": report.owner_report_key,
        }
        # Reload revocable trusted settings after all receipt checks, before the final write.
        again, _ = intake._authorize(ic, notice)
        if again.scope_sha256() != grant.scope_sha256():
            raise WorkflowError("finite_cycle_grant_changed")
        workflows._lease(wc, report.run_id, report.lease_fence)
        changed = wc.execute(
            "UPDATE pao_filebot.runs SET state=%s,summary=%s::jsonb,"
            "events=events||%s::jsonb,lease_until=NULL,updated_at=clock_timestamp() "
            "WHERE id=%s AND state='collecting' AND lease_fence=%s "
            "AND lease_until>clock_timestamp() AND collection_started_at+"
            "make_interval(secs=>(policy->>'total_timeout_seconds')::int)>clock_timestamp() "
            "RETURNING id",
            (
                report.status,
                json.dumps(summary),
                json.dumps([event]),
                report.run_id,
                report.lease_fence,
            ),
        ).fetchone()
        if not changed:
            raise WorkflowError("filebot_lease_invalid")
        return {"code": "finite_cycle_recorded", "outcome": event}
