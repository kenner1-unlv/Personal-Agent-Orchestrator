"""Synthetic source/reference and authority boundary fixtures only."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from pao.filebot_contracts import (
    ArchivedSource,
    FilebotHandoff,
    FilebotSummary,
    TriageItem,
    WebsiteSource,
    WeeklyPolicy,
    WeeklyRule,
    WorkflowError,
    fingerprint,
)


def policy(**changes):
    if "websites" in changes:
        changes["websites"] = tuple(changes["websites"])
    return WeeklyPolicy.model_validate(
        {
            "policy_id": uuid4(),
            "version": 1,
            "collection_enabled": True,
            "worker_binding": "a" * 64,
            "session_uri": "ahp-session:/" + str(uuid4()),
            **changes,
        }
    )


def source(**changes):
    return ArchivedSource.model_validate(
        {
            "reference_id": "synthetic-email",
            "source_id": "outlook",
            "archive_id": uuid4(),
            "object_ref": "synthetic-object",
            "intake_receipt_sha256": "a" * 64,
            "manifest_sha256": "b" * 64,
            "content_sha256": "c" * 64,
            "collected_at": datetime.now(UTC),
            "byte_size": 25,
            "receipt_verified": True,
            **changes,
        }
    )


def handoff(p=None, **changes):
    p = p or policy()
    if "sources" in changes:
        changes["sources"] = tuple(changes["sources"])
    return FilebotHandoff.model_validate(
        {
            "run_id": uuid4(),
            "policy_sha256": p.digest,
            "session_uri": p.session_uri,
            "turn_id": uuid4(),
            "sources": (source(),),
            "source_outcomes": {"outlook": "archive_verified"},
            **changes,
        }
    )


def summary(h, **changes):
    if "items" in changes:
        changes["items"] = tuple(changes["items"])
    return FilebotSummary.model_validate(
        {
            "run_id": h.run_id,
            "handoff_sha256": h.digest,
            "items": (
                TriageItem(
                    kind="decision",
                    text="Review synthetic receipt.",
                    source_refs=("synthetic-email",),
                ),
            ),
            "duplicates_skipped": 0,
            "ledger_reused": True,
            "external_replies_sent": False,
            "inventory_upload_recorded": False,
            "owner_review_required": True,
            **changes,
        }
    )


def test_schedule_cannot_be_enabled_and_timezone_is_real():
    assert not WeeklyRule().enabled
    with pytest.raises(ValidationError):
        WeeklyRule(enabled=True, weekday=0, hour=8)
    with pytest.raises(ValidationError):
        WeeklyRule(timezone="Invented/Timezone")


@pytest.mark.parametrize(
    "changes",
    [
        {"min_sync_seconds": 59},
        {"sync_timeout_seconds": 60, "min_sync_seconds": 120},
        {"total_timeout_seconds": 20000},
        {"max_files": 20000},
        {"session_uri": "ahp-session:/" + "-" * 36},
        {"worker_binding": "bad-digest"},
        {"allow_cloud": True},
    ],
)
def test_policy_fail_closed(changes):
    with pytest.raises(ValidationError):
        policy(**changes)


def website(**changes):
    return WebsiteSource(
        source_id="synthetic-report",
        provider="park_street",
        **{
            "report": "sales_invoices",
            "origin": "https://reports.example.invalid",
            "report_path": "/reports/invoices",
            "export_button": "Export CSV",
            "format": "csv",
            **changes,
        },
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"report": "inventory_transactions"},
        {"origin": "https://user:password@example.invalid"},
        {"origin": "http://example.invalid"},
        {"origin": "https://example.invalid/?token=synthetic"},
        {"report_path": "//elsewhere.invalid/export"},
        {"report_path": "/../hidden"},
        {"export_button": "Export\nNext"},
    ],
)
def test_report_allowlist_and_routes(changes):
    with pytest.raises(ValidationError):
        website(**changes)


def test_unique_sources_and_policy_hash_changes():
    s = website()
    with pytest.raises(ValidationError):
        policy(websites=[s, s])
    p = policy()
    assert p.digest != p.model_copy(update={"version": 2}).digest
    with pytest.raises(ValidationError, match="website_source_reserved"):
        policy(websites=[s.model_copy(update={"source_id": "outlook"})])


def test_handoff_preserves_partial_outcomes_without_claiming_whole_run_success():
    h = handoff(
        source_outcomes={
            "outlook": "archive_verified",
            "synthetic-report": "authentication_required",
        }
    )
    assert h.source_outcomes["synthetic-report"] == "authentication_required"
    with pytest.raises(ValidationError):
        handoff(source_outcomes={"outlook": "no_new_documents"})
    s = source()
    with pytest.raises(ValidationError):
        handoff(sources=[s, s])


def test_source_dates_and_object_identity_are_required():
    with pytest.raises(ValidationError):
        source(collected_at=datetime(2026, 12, 19))
    with pytest.raises(ValidationError):
        source(object_ref="../private-file")
    with pytest.raises(ValidationError):
        source(receipt_verified=False)


def test_summary_is_run_bound_and_does_not_grant_authority():
    h = handoff()
    summary(h).verify_handoff(h)
    for changes in [{"run_id": uuid4()}, {"handoff_sha256": "d" * 64}]:
        with pytest.raises(WorkflowError):
            summary(h, **changes).verify_handoff(h)
    with pytest.raises(WorkflowError):
        summary(
            h, items=[TriageItem(kind="decision", text="Unrelated.", source_refs=("other-run",))]
        ).verify_handoff(h)
    for changes in [
        {"external_replies_sent": True},
        {"inventory_upload_recorded": True},
        {"owner_review_required": False},
        {"ledger_reused": False},
        {"duplicates_skipped": 200001},
        {"hidden_commands": []},
    ]:
        with pytest.raises(ValidationError):
            summary(h, **changes)


def test_canonical_hash_matches_node_unicode_fixture():
    assert (
        fingerprint({"a": "\u00e9"})
        == "57e512a1ff02f75e939e93d2196b8d29ad3721b70ce25a601402d26410f453a2"
    )


def test_source_date_in_summary_must_be_supported_by_its_references():
    h = handoff()
    item = TriageItem(
        kind="decision",
        text="Synthetic date claim.",
        source_refs=("synthetic-email",),
        source_date=datetime.now(UTC),
    )
    with pytest.raises(WorkflowError, match="source_date_mismatch"):
        summary(h, items=[item]).verify_handoff(h)
