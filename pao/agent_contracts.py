"""Versioned job roles and exact service permissions. No credentials or model authority."""

from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid5

from pydantic import Field, model_validator

from pao.export_gate import Digest, ExportContract, Identifier

Service = Literal["trello", "park_street", "distill_x5", "bev_ops_tower"]
OPERATIONS = {
    "trello": frozenset({"read_cards", "attach_document", "create_card", "move_card"}),
    "park_street": frozenset(
        {"sales_invoices", "inventory_overview", "sales_orders_summary", "shipments"}
    ),
    "distill_x5": frozenset({"finished_products_inventory", "supplies_inventory"}),
    "bev_ops_tower": frozenset(
        {"read_inventory", "read_production", "read_reports", "download_report", "propose_import"}
    ),
}


class TriageDocument(ExportContract):
    sender: str | None = Field(default=None, max_length=1024)
    subject: str | None = Field(default=None, max_length=2048)
    received_utc: str | None = Field(default=None, max_length=64)
    notice_id: Digest
    message_id: Digest
    source_ref: Identifier
    source_sha256: Digest
    text: str = Field(min_length=1, max_length=12000)
    truncated: bool


class AgentProfile(ExportContract):
    transport: Literal["ahp", "codex_exec"] = Field(
        default="ahp", exclude_if=lambda value: value == "ahp"
    )
    profile_id: Identifier = "filebot"
    revision: int = Field(ge=1)
    provider: Literal["codex"] = "codex"
    workspace_uri: str = Field(min_length=8, max_length=2048)
    role_sha256: Digest
    host_config_sha256: Digest
    ledger_binding: Digest
    permission_policy_sha256: Digest

    @model_validator(mode="after")
    def local_workspace(self):
        p = urlsplit(self.workspace_uri)
        if (
            p.scheme != "file"
            or p.netloc not in {"", "localhost"}
            or not p.path.startswith("/")
            or p.query
            or p.fragment
            or "\x00" in self.workspace_uri
        ):
            raise ValueError("agent_workspace_invalid")
        return self

    @property
    def digest(self):
        from pao.filebot_contracts import fingerprint

        return fingerprint(self.model_dump(mode="json"))

    def session_uri(self, policy_id, run_id):
        prefix = "ahp-session:/" if self.transport == "ahp" else "pao-codex-exec:/"
        return prefix + str(uuid5(policy_id, str(run_id) + ":" + self.digest))


class ServiceGrant(ExportContract):
    grant_id: UUID
    service: Service
    operations: tuple[Identifier, ...] = Field(min_length=1, max_length=8)
    resources: tuple[Identifier, ...] = Field(min_length=1, max_length=64)
    origin: str = Field(min_length=8, max_length=512)
    credential_handle: Identifier
    policy_sha256: Digest
    expires_at: datetime
    enabled: bool = False

    @model_validator(mode="after")
    def exact_scope(self):
        p = urlsplit(self.origin)
        local = p.hostname in {"127.0.0.1", "localhost", "::1"}
        if (
            (
                p.scheme != "https"
                and not (self.service == "bev_ops_tower" and local and p.scheme == "http")
            )
            or not p.hostname
            or p.username
            or p.password
            or p.query
            or p.fragment
            or p.path not in {"", "/"}
        ):
            raise ValueError("grant_origin_invalid")
        if (
            self.expires_at.utcoffset() is None
            or not set(self.operations) <= OPERATIONS[self.service]
            or len(set(self.operations)) != len(self.operations)
            or len(set(self.resources)) != len(self.resources)
        ):
            raise ValueError("grant_scope_invalid")
        return self


class ServiceAction(ExportContract):
    run_id: UUID
    service: Service
    operation: Identifier
    resource: Identifier
    origin: str
    policy_sha256: Digest
    artifact_sha256: Digest | None = None


def permission_digest(grants):
    from pao.filebot_contracts import fingerprint

    scopes = [
        g.model_dump(
            mode="json",
            exclude={"grant_id", "credential_handle", "policy_sha256", "expires_at", "enabled"},
        )
        for g in grants
    ]
    return fingerprint(sorted(scopes, key=fingerprint))


def authorize_service(action, grants, now):
    """Trusted broker must reload private grants on EVERY call. Documents cannot supply grants."""
    action = ServiceAction.model_validate_json(action.model_dump_json())
    if now.utcoffset() is None:
        raise ValueError("permission_clock_invalid")
    grants = tuple(ServiceGrant.model_validate_json(g.model_dump_json()) for g in grants)
    if not grants or action.policy_sha256 != permission_digest(grants):
        return {"code": "permissions_required", "service": action.service}
    matches = []
    for raw in grants:
        grant = ServiceGrant.model_validate_json(raw.model_dump_json())
        if (
            grant.enabled
            and now < grant.expires_at
            and grant.service == action.service
            and grant.policy_sha256 == action.policy_sha256
            and grant.origin.rstrip("/") == action.origin.rstrip("/")
            and action.operation in grant.operations
            and action.resource in grant.resources
        ):
            matches.append(grant)
    if len(matches) != 1:
        return {"code": "permissions_required", "service": action.service}
    if (
        action.operation in {"attach_document", "create_card", "move_card", "propose_import"}
        and action.artifact_sha256 is None
    ):
        return {"code": "artifact_binding_required", "service": action.service}
    return {
        "code": "authorized",
        "grant_id": str(matches[0].grant_id),
        "credential_handle": matches[0].credential_handle,
    }
