"""Fixed weekly collection contracts. All operational values are private runtime inputs."""

import hashlib
import json
from datetime import datetime
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, model_validator

from pao.agent_contracts import AgentProfile, TriageDocument
from pao.export_gate import Digest, ExportContract, Identifier

REPORTS = {
    "park_street": frozenset(
        {"sales_invoices", "inventory_overview", "sales_orders_summary", "shipments"}
    ),
    "distill_x5": frozenset({"finished_products_inventory", "supplies_inventory"}),
}


class WorkflowError(ValueError):
    """Fixed code only; never credentials, URLs, private names, source text or exceptions."""


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    ).hexdigest()


class WeeklyRule(ExportContract):
    start_hour: int = Field(default=5, ge=0, le=23, exclude_if=lambda v: v == 5)
    end_hour: int = Field(default=18, ge=1, le=24, exclude_if=lambda v: v == 18)
    # This slice deliberately has no activation path. Acceptance comes first.
    enabled: Literal[False] = False
    timezone: str = "America/Los_Angeles"
    weekday: int | None = Field(default=None, ge=0, le=6)
    hour: int | None = Field(default=None, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)

    @model_validator(mode="after")
    def activation_fields(self):
        if self.start_hour >= self.end_hour:
            raise ValueError("weekly_window_invalid")
        if len(self.timezone) > 64 or not self.timezone or "\x00" in self.timezone:
            raise ValueError("weekly_timezone_invalid")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("weekly_timezone_invalid") from None
        return self


class WebsiteSource(ExportContract):
    source_id: Identifier
    provider: Literal["park_street", "distill_x5"]
    report: Identifier
    origin: str
    report_path: str
    export_button: str
    format: Literal["csv", "pdf"]

    @model_validator(mode="after")
    def fixed_report(self):
        from urllib.parse import urlsplit

        parsed = urlsplit(self.origin)
        if self.report not in REPORTS[self.provider]:
            raise ValueError("website_report_not_allowed")
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ValueError("website_origin_invalid")
        if (
            not self.report_path.startswith("/")
            or self.report_path.startswith("//")
            or any(x in self.report_path for x in ["..", "\\", "\x00", "?", "#"])
        ):
            raise ValueError("website_report_path_invalid")
        if not 1 <= len(self.export_button) <= 128 or any(ord(c) < 32 for c in self.export_button):
            raise ValueError("website_export_control_invalid")
        return self


class WeeklyPolicy(ExportContract):
    policy_id: UUID
    version: int = Field(ge=1)
    collection_enabled: bool = False
    schedule: WeeklyRule = WeeklyRule()
    worker_binding: Digest
    session_uri: str | None = None
    agent_profile: AgentProfile | None = Field(default=None, exclude_if=lambda value: value is None)
    websites: tuple[WebsiteSource, ...] = Field(default=(), max_length=6)
    min_sync_seconds: int = Field(default=60, ge=60, le=600)
    sync_timeout_seconds: int = Field(default=600, ge=60, le=1800)
    export_timeout_seconds: int = Field(default=1800, ge=60, le=3600)
    total_timeout_seconds: int = Field(default=7200, ge=300, le=14400)
    max_files: int = Field(default=10000, ge=1, le=10000)
    max_bytes: int = Field(default=32 * 1024**3, ge=1, le=128 * 1024**3)

    @model_validator(mode="after")
    def bound_sources(self):
        import re

        if any(s.source_id == "outlook" for s in self.websites):
            raise ValueError("website_source_reserved")

        if self.agent_profile is not None and self.session_uri is not None:
            raise ValueError("agent_target_ambiguous")
        if self.agent_profile is None and (
            self.session_uri is None
            or not re.fullmatch(
                r"ahp-session:/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", self.session_uri
            )
        ):
            raise ValueError("filebot_session_invalid")
        pairs = [(s.provider, s.report) for s in self.websites]
        if len(set(pairs)) != len(pairs) or len({s.source_id for s in self.websites}) != len(
            self.websites
        ):
            raise ValueError("website_source_duplicate")
        if self.sync_timeout_seconds < self.min_sync_seconds:
            raise ValueError("sync_budget_invalid")
        return self

    @property
    def digest(self):
        return fingerprint(self.model_dump(mode="json"))


class ArchivedSource(ExportContract):
    reference_id: Identifier
    source_id: Identifier
    archive_id: UUID
    intake_receipt_sha256: Digest
    object_ref: Identifier
    manifest_sha256: Digest
    content_sha256: Digest
    source_date: datetime | None = None
    collected_at: datetime
    byte_size: int = Field(ge=0, le=128 * 1024**3)
    receipt_verified: Literal[True]

    @model_validator(mode="after")
    def aware_dates(self):
        for value in (self.source_date, self.collected_at):
            if value is not None and value.utcoffset() is None:
                raise ValueError("source_date_timezone_required")
        return self


SourceOutcome = Literal[
    "archive_verified",
    "authentication_required",
    "incomplete",
    "waiting_worker",
    "failed",
    "no_new_documents",
]


class FilebotHandoff(ExportContract):
    documents: tuple[TriageDocument, ...] = Field(
        default=(), max_length=4, exclude_if=lambda v: not v
    )
    run_id: UUID
    policy_sha256: Digest
    session_uri: str
    agent_profile: AgentProfile | None = Field(default=None, exclude_if=lambda value: value is None)
    turn_id: UUID
    sources: tuple[ArchivedSource, ...] = Field(min_length=1, max_length=10000)
    source_outcomes: dict[Identifier, SourceOutcome]
    requires_owner_review: Literal[True] = True
    external_replies_allowed: Literal[False] = False
    inventory_upload_allowed: Literal[False] = False

    @model_validator(mode="after")
    def references(self):
        import re

        prefix = (
            "pao-codex-exec:/"
            if self.agent_profile and self.agent_profile.transport == "codex_exec"
            else "ahp-session:/"
        )
        if not re.fullmatch(
            re.escape(prefix) + r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", self.session_uri
        ):
            raise ValueError("filebot_session_invalid")
        refs = [s.reference_id for s in self.sources]
        if len(refs) != len(set(refs)):
            raise ValueError("filebot_source_duplicate")
        if len({d.source_ref for d in self.documents}) != len(self.documents) or any(
            not any(
                s.reference_id == d.source_ref and s.content_sha256 == d.source_sha256
                for s in self.sources
            )
            for d in self.documents
        ):
            raise ValueError("filebot_material_reference_mismatch")
        if (
            self.agent_profile
            and self.agent_profile.transport == "codex_exec"
            and not self.documents
        ):
            raise ValueError("filebot_material_required")
        if len(self.source_outcomes) > 7 or any(
            self.source_outcomes.get(s.source_id) != "archive_verified" for s in self.sources
        ):
            raise ValueError("filebot_source_outcome_mismatch")
        return self

    @property
    def digest(self):
        return fingerprint(self.model_dump(mode="json"))


class TriageItem(ExportContract):
    kind: Literal["decision", "discrepancy", "missing_detail", "deadline"]
    text: str = Field(min_length=1, max_length=2000)
    source_refs: tuple[Identifier, ...] = Field(min_length=1, max_length=20)
    source_date: datetime | None = None
    deadline: datetime | None = None

    @model_validator(mode="after")
    def aware_dates(self):
        if any(v is not None and v.utcoffset() is None for v in [self.source_date, self.deadline]):
            raise ValueError("summary_timezone_required")
        return self


class FilebotSummary(ExportContract):
    run_id: UUID
    handoff_sha256: Digest
    items: tuple[TriageItem, ...] = Field(default=(), max_length=50)
    duplicates_skipped: int = Field(ge=0, le=200000)
    ledger_reused: Literal[True]
    external_replies_sent: Literal[False]
    inventory_upload_recorded: Literal[False]
    owner_review_required: Literal[True]

    def verify_handoff(self, handoff):
        allowed = {s.reference_id for s in handoff.sources}
        if (
            self.run_id != handoff.run_id
            or self.handoff_sha256 != handoff.digest
            or any(not set(i.source_refs) <= allowed for i in self.items)
        ):
            raise WorkflowError("filebot_summary_reference_mismatch")
        dates = {s.reference_id: s.source_date for s in handoff.sources}
        if any(
            i.source_date is not None and i.source_date not in {dates[r] for r in i.source_refs}
            for i in self.items
        ):
            raise WorkflowError("filebot_summary_source_date_mismatch")
