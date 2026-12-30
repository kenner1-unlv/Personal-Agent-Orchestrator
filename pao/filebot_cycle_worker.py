"""Concrete finite Windows filing adapters, disabled by default and not a scheduler.

run_worker requires an explicit trusted adapter for the EXISTING owner outbox. There
is deliberately no guessed notification RPC or local replacement outbox. The CLI
reports that missing integration and does not run intake, inference or filing.
"""

import argparse
import base64
import hashlib
import json
import re
import subprocess
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote
from uuid import UUID, uuid5

from pydantic import Field

from pao.chat_config import private_text
from pao.corpus import checked_file
from pao.export_gate import Digest, ExportContract, Identifier
from pao.export_store import private_root
from pao.filebot_candidates import CandidateQueue
from pao.filebot_contracts import WorkflowError, fingerprint
from pao.filebot_cycle import CycleIntake, run_cycle
from pao.filebot_financial import SupplierRoute, identify, new_reference
from pao.filebot_planner import CodexPlannerRunner, CodexPlannerSettings, plan_attachment
from pao.filebot_verified_commit import VerifiedCommit, VerifiedSuccess, _lock
from pao.intake_models import FolderNotice, FolderSettings
from pao.intake_worker import IntakeClient, _read_private, intake_once
from pao.processes import background_options
from pao.trello_client import MAX_CATALOG_CARDS, TrelloItem, TrelloResult, TrelloState
from pao.trello_wire import MAX_ATTACHMENT_BYTES, RESPONSE_LIMIT, WIRE_LIMIT, _unique_object


class TrelloSSHSettings(ExportContract):
    ssh_alias: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    worker_binding: Digest
    timeout_seconds: int = Field(default=45, ge=35, le=90)


def _unavailable(upload=False):
    return TrelloResult(
        TrelloState.UNCERTAIN if upload else TrelloState.INCOMPLETE,
        "trello_broker_unavailable",
        posted=upload,
    )


class TrelloSSHClient:
    """Fixed forced-command SSH; no credential, URL, path or shell input in requests.

    Once an upload request is dispatched, any transport/protocol failure is uncertain.
    This adapter never retries, and verify_upload is always strictly read-only.
    """

    def __init__(self, settings: TrelloSSHSettings):
        self.settings = settings

    def _call(
        self, action, *, card_id=None, data=None, digest=None, filename=None, attachment_id=None
    ):
        upload = action == "upload"
        request = {"action": action, "worker_binding": self.settings.worker_binding}
        if action != "catalog":
            if (
                not isinstance(card_id, str)
                or not re.fullmatch(r"[A-Za-z0-9]{1,64}", card_id)
                or type(data) is not bytes
                or not 1 <= len(data) <= MAX_ATTACHMENT_BYTES
                or not isinstance(digest, str)
                or not re.fullmatch(r"[a-f0-9]{64}", digest)
                or hashlib.sha256(data).hexdigest() != digest
            ):
                return TrelloResult(TrelloState.DENIED, "trello_request_invalid")
            request.update(
                card_id=card_id,
                source_sha256=digest,
                data_base64=base64.b64encode(data).decode("ascii"),
            )
        if action == "verify_exact":
            request["attachment_id"] = attachment_id
        if upload:
            if (
                not isinstance(filename, str)
                or not 1 <= len(filename) <= 180
                or filename in {".", ".."}
                or any(c in "/\\" or ord(c) < 32 for c in filename)
            ):
                return TrelloResult(TrelloState.DENIED, "trello_request_invalid")
            request["filename"] = filename
        raw = json.dumps(request, separators=(",", ":")).encode()
        if len(raw) > WIRE_LIMIT:
            return TrelloResult(TrelloState.DENIED, "trello_request_quota")
        try:
            response = subprocess.run(
                [
                    "ssh",
                    "-T",
                    "-oBatchMode=yes",
                    "-oStrictHostKeyChecking=yes",
                    "-oIdentitiesOnly=yes",
                    "-oConnectTimeout=10",
                    self.settings.ssh_alias,
                    "pao-trello-wire",
                ],
                input=raw,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=self.settings.timeout_seconds,
                check=False,
                **background_options(),
            )
            if response.returncode or len(response.stdout) > RESPONSE_LIMIT:
                return _unavailable(upload)
            value = json.loads(response.stdout, object_pairs_hook=_unique_object)
            if not isinstance(value, dict) or not {"state", "reason", "posted"} <= set(value):
                return _unavailable(upload)
            allowed = {
                "state",
                "reason",
                "posted",
                "attachment_id",
                "sha256",
                "attachment_name",
                "attachment_filename",
                "card_url",
                "mime_type",
            }
            if action == "catalog":
                allowed.add("cards")
            if (
                set(value) - allowed
                or type(value["posted"]) is not bool
                or not isinstance(value["reason"], str)
                or not re.fullmatch(r"[a-z_]{1,100}", value["reason"])
                or (not upload and value["posted"])
            ):
                return _unavailable(upload)
            state = TrelloState(value["state"])
            attachment = value.get("attachment_id")
            sha = value.get("sha256")
            if attachment is not None and (
                not isinstance(attachment, str)
                or not re.fullmatch(r"[A-Za-z0-9]{1,64}", attachment)
            ):
                return _unavailable(upload)
            if sha is not None and (
                not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha)
            ):
                return _unavailable(upload)
            if state == TrelloState.VERIFIED and (not attachment or sha != digest):
                return _unavailable(upload)
            if (
                action == "verify_exact"
                and state == TrelloState.VERIFIED
                and attachment != attachment_id
            ):
                return _unavailable()
            metadata = {}
            for field, maximum in (
                ("attachment_name", 1024),
                ("attachment_filename", 255),
                ("card_url", 128),
                ("mime_type", 128),
            ):
                val = value.get(field)
                if val is None:
                    continue
                if (
                    not isinstance(val, str)
                    or not 1 <= len(val) <= maximum
                    or any(ord(c) < 32 for c in val)
                ):
                    return _unavailable(upload)
                if field == "card_url" and not re.fullmatch(
                    r"https://trello\.com/c/[A-Za-z0-9]{8}", val
                ):
                    return _unavailable(upload)
                if field == "attachment_filename" and (
                    val in {".", ".."} or any(c in "/\\" for c in val)
                ):
                    return _unavailable(upload)
                if field == "mime_type" and not re.fullmatch(
                    r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+", val
                ):
                    return _unavailable(upload)
                metadata[field] = val
            cards = []
            if action == "catalog" and state == TrelloState.READY:
                rows = value.get("cards")
                if not isinstance(rows, list) or len(rows) > MAX_CATALOG_CARDS:
                    return _unavailable()
                seen = set()
                for row in rows:
                    required = {
                        "id",
                        "board_id",
                        "list_id",
                        "name",
                        "list_name",
                    }
                    if not isinstance(row, dict) or not required <= set(row) <= required | {
                        "card_url"
                    }:
                        return _unavailable()
                    url = row.get("card_url")
                    if url is not None and (
                        not isinstance(url, str)
                        or not re.fullmatch(r"https://trello\.com/c/[A-Za-z0-9]{8}", url)
                    ):
                        return _unavailable()
                    if (
                        any(
                            not isinstance(row[key], str)
                            or not re.fullmatch(r"[A-Za-z0-9]{1,64}", row[key])
                            for key in ("id", "board_id", "list_id")
                        )
                        or row["id"] in seen
                    ):
                        return _unavailable()
                    if any(
                        not isinstance(row[key], str) or not 1 <= len(row[key]) <= 200
                        for key in ("name", "list_name")
                    ):
                        return _unavailable()
                    seen.add(row["id"])
                    cards.append(
                        TrelloItem(
                            row["id"],
                            row["name"],
                            row["board_id"],
                            list_id=row["list_id"],
                            list_name=row["list_name"],
                            card_url=url,
                        )
                    )
            return TrelloResult(
                state,
                value["reason"],
                cards=tuple(cards),
                attachment_id=attachment,
                sha256=sha,
                posted=value["posted"],
                **metadata,
            )
        except Exception:  # noqa: BLE001 -- no credential/SSH/private source diagnostics
            return _unavailable(upload)

    def catalog(self):
        return self._call("catalog")

    def verify_attachment(self, card_id, attachment_id, source_bytes, source_sha256):
        if not isinstance(attachment_id, str) or not re.fullmatch(
            r"[A-Za-z0-9]{1,64}", attachment_id
        ):
            return TrelloResult(TrelloState.DENIED, "trello_request_invalid")
        return self._call(
            "verify_exact",
            card_id=card_id,
            data=source_bytes,
            digest=source_sha256,
            attachment_id=attachment_id,
        )

    def verify_upload(self, card_id, source_bytes, source_sha256):
        return self._call("verify", card_id=card_id, data=source_bytes, digest=source_sha256)

    def upload(self, card_id, filename, source_bytes, source_sha256):
        return self._call(
            "upload", card_id=card_id, filename=filename, data=source_bytes, digest=source_sha256
        )


class CycleWorkerSettings(ExportContract):
    financial_routes: tuple[SupplierRoute, ...] = Field(default=(), max_length=256)
    enabled: bool = False
    upload_enabled: bool = False
    intake_settings_file: str
    existing_index: str
    ledger_file: str
    cycle_root: str
    scope: Identifier
    allowed_board_ids: tuple[str, ...] = Field(min_length=1, max_length=16)
    trello: TrelloSSHSettings
    planner: CodexPlannerSettings
    rules_file: str
    rules_sha256: Digest
    company_scope: str = Field(min_length=1, max_length=1000)
    excluded_company_terms: tuple[str, ...] = Field(default=(), max_length=32)
    limit: int = Field(default=25, ge=1, le=25)
    seconds: int = Field(default=600, ge=30, le=1800)


def accepted_intake(settings: FolderSettings, client: IntakeClient) -> CycleIntake:
    """Only the exact accepted-notice journal plus fresh authenticated status is admitted."""
    receipt = intake_once(settings, client)
    identifier = receipt.get("notice_id")
    if (
        receipt.get("code") not in {"intake_ready", "no_observed_changes"}
        or not isinstance(identifier, str)
        or not re.fullmatch(r"[a-f0-9]{64}", identifier)
    ):
        raise WorkflowError("filebot_intake_not_ready")
    control = private_root(Path(settings.control_root))
    notice = FolderNotice.model_validate_json(
        json.dumps(_read_private(control / ("accepted-notice-" + identifier + ".json")))
    )
    if (
        notice.notice_id() != identifier
        or notice.configuration_sha256 != settings.configuration_sha256()
        or notice.grant_id != settings.grant_id
        or notice.grant_version != settings.grant_version
        or notice.worker_id != settings.worker_id
        or notice.profile_id != settings.profile_id
        or notice.inventory.source_root != settings.export_source
    ):
        raise WorkflowError("filebot_intake_journal_mismatch")
    fresh = client.call({"action": "status", "notice_id": identifier})
    actual = fresh.get("receipt")
    if (
        fresh.get("notice_id") != identifier
        or not isinstance(actual, dict)
        or actual.get("notice_id") != identifier
        or actual.get("code") != receipt.get("code")
        or actual.get("snapshot_sha256") != notice.candidate_sha256
        or actual.get("snapshot_sha256") != receipt.get("snapshot_sha256")
    ):
        raise WorkflowError("filebot_intake_current_receipt_required")
    checkpoint = client.call({"action": "checkpoint"})
    if (
        checkpoint.get("grant_id") != str(settings.grant_id)
        or checkpoint.get("configuration_sha256") != settings.configuration_sha256()
        or checkpoint.get("snapshot_sha256") != actual["snapshot_sha256"]
    ):
        raise WorkflowError("filebot_intake_current_checkpoint_required")
    result = CycleIntake(
        uuid5(UUID(identifier[:32]), "filebot-finite-cycle"), notice.inventory, actual
    )
    result.validate()
    return result


def run_worker(
    settings: CycleWorkerSettings,
    *,
    notify: Callable[[str, str], object] | None,
    intake_client=None,
    trello_client=None,
    runner_factory=CodexPlannerRunner,
    run_id=None,
    before_action=lambda: None,
    eligible_message_ids=None,
):
    """Concrete intake/model/SSH/legacy-store wiring; injected dependencies are test seams.

    notify is an owner-configured existing-outbox adapter. Its absence is a deployment
    gate, never silently replaced by printing, a new outbox or assumed RPC support.
    """
    if not settings.enabled:
        return {"code": "filebot_cycle_disabled", "filing_performed": False}
    if notify is None:
        return {"code": "filebot_cycle_notifier_required", "filing_performed": False}
    if not callable(notify):
        raise WorkflowError("filebot_cycle_notifier_invalid")
    if not settings.planner.enabled:
        return {"code": "filebot_cycle_planner_disabled", "filing_performed": False}
    if len(set(settings.allowed_board_ids)) != len(settings.allowed_board_ids) or any(
        not re.fullmatch(r"[A-Za-z0-9]{1,64}", board) for board in settings.allowed_board_ids
    ):
        raise WorkflowError("filebot_cycle_board_scope_invalid")
    private_root(Path(settings.cycle_root))
    folder = FolderSettings.model_validate_json(private_text(Path(settings.intake_settings_file)))
    rules = private_text(Path(settings.rules_file))
    if hashlib.sha256(rules.encode()).hexdigest() != settings.rules_sha256:
        raise WorkflowError("filebot_rules_changed")
    binding = fingerprint(
        {
            "filing_gate": "supplier-reference-v1",
            "scope": settings.scope,
            "company_scope": settings.company_scope,
            "excluded_company_terms": settings.excluded_company_terms,
            "rules_sha256": settings.rules_sha256,
            "planner": settings.planner.model_dump(mode="json"),
            "intake": folder.configuration_sha256(),
            "boards": sorted(settings.allowed_board_ids),
            **(
                {"financial_routes": [r.model_dump(mode="json") for r in settings.financial_routes]}
                if settings.financial_routes
                else {}
            ),
        }
    )
    queue = CandidateQueue(Path(settings.existing_index), settings.scope)
    # Installation is an explicit prior owner operation, never an implicit migration here.
    legacy = VerifiedCommit(Path(settings.ledger_file), Path(settings.existing_index))
    current = {}

    def intake():
        received = accepted_intake(folder, intake_client or IntakeClient(folder))
        if run_id is not None:
            if not isinstance(run_id, UUID):
                raise WorkflowError("filebot_run_identity_invalid")
            received = replace(received, run_id=run_id)
        current["received"] = received
        return received

    def planner(data, filename, sha, catalog):
        attempt = fingerprint(
            [
                settings.scope,
                binding,
                sha,
                [card.model_dump(mode="json") for card in sorted(catalog, key=lambda c: c.id)],
            ]
        )
        runner = runner_factory(settings.planner, attempt)
        return plan_attachment(
            data,
            filename,
            sha,
            catalog,
            rules,
            settings.company_scope,
            runner,
            excluded_company_terms=settings.excluded_company_terms,
        )

    identities = {}

    def compare(candidate, proposal, data, name):
        sha, card = candidate["source_sha"], proposal.target_card_id
        try:
            identity = identify(
                settings.financial_routes, card, proposal.classification, data, name, sha
            )
            if identity is None or not new_reference(legacy.ledger_path, identity, card, sha):
                return False
            identities[sha] = identity
            return True
        except Exception:  # noqa: BLE001 -- damaged input or missing history cannot grant filing.
            return False

    @contextmanager
    def upload_guard(candidate, proposal):
        # Serialize with the established ledger writer, not just this worker's run lock.
        sha, card = candidate["source_sha"], proposal.target_card_id
        path = legacy.ledger_path
        with _lock(path.with_name(path.name + ".pao-verified.lock")):
            if legacy.existing_identity(sha) is not None:
                yield False
                return
            # The ledger, index and remote cards are shared across worker scopes.
            # A lost response can leave no ledger entry; a revision can change the SHA.
            with queue.connect() as connection:
                unresolved = connection.execute(
                    "SELECT 1 FROM pao_candidates WHERE status='upload_uncertain' "
                    "AND (source_sha=? OR proposed_card=?) LIMIT 1",
                    (sha, card if sha in identities else None),
                ).fetchone()
            if unresolved or (
                sha in identities and not new_reference(path, identities[sha], card, sha)
            ):
                yield False
                return
            yield True

    def commit(candidate, proposal, proof, origins):
        sha, card = candidate["source_sha"], candidate["proposed_card"]
        if legacy.existing_card(sha) is not None:
            result = legacy.reconcile_existing(sha, card, proof)
            return result.ledger_durable and result.index_mirrored
        received = current["received"]
        root = private_root(Path(received.inventory.source_root))
        paths = {origin["source_path"] for origin in origins}
        material = next(
            (
                item
                for item in received.inventory.files
                if item.sha256 == sha
                and str(root / item.relative) in paths
                and (eligible_message_ids is None or item.message_id in eligible_message_ids)
            ),
            None,
        )
        if material is None:
            return False
        data = checked_file(root, material, materialize=True)
        if hashlib.sha256(data).hexdigest() != sha:
            return False
        # Observed labels come from actual remote metadata, never a model's proposal.
        # A missing label cannot be replaced by guessing what the server stored.
        if not all(
            (proof.attachment_name, proof.attachment_filename, proof.card_url, proof.mime_type)
        ):
            return False
        identity = identities.get(sha)
        if identity is None and candidate.get("attempt_id") and candidate.get("proposal_json"):
            # A restarted readback must not invent metadata from a model-generated filename.
            from pao.filebot_cycle import _material

            name, original = _material(queue, candidate, received.inventory, eligible_message_ids)
            if name:
                identity = identify(
                    settings.financial_routes,
                    card,
                    candidate["classification"],
                    original,
                    name,
                    sha,
                )
        evidence = VerifiedSuccess(
            sha256=sha,
            card_id=card,
            attachment_id=proof.attachment_id,
            name=proof.attachment_name,
            source_path=str(root / material.relative),
            source_message_ids=tuple(sorted({origin["message_id"] for origin in origins})),
            supplier=identity.supplier if identity else "unknown",
            reference=identity.reference if identity else "unknown",
            card_url=proof.card_url,
            attachment_url=f"https://api.trello.com/1/cards/{card}/attachments/{proof.attachment_id}/download/{quote(proof.attachment_filename, safe='')}",
            mime_type=proof.mime_type,
            size=len(data),
            verified_utc=datetime.now(UTC).isoformat(),
            file_name=proof.attachment_filename,
        )
        result = legacy.record(evidence, proof)
        return result.ledger_durable and result.index_mirrored

    result = run_cycle(
        queue=queue,
        control_root=settings.cycle_root,
        intake=intake,
        trello=trello_client or TrelloSSHClient(settings.trello),
        planner=planner,
        commit=commit,
        existing_identity=legacy.existing_identity,
        financial_comparison=compare,
        upload_guard=upload_guard,
        planning_binding=binding,
        notify=notify,
        allowed_board_ids=frozenset(settings.allowed_board_ids),
        upload_enabled=settings.upload_enabled,
        limit=settings.limit,
        seconds=settings.seconds,
        before_action=before_action,
        eligible_message_ids=eligible_message_ids,
    )
    received = current.get("received")
    return {
        **result,
        "notifications": "existing_outbox_adapter",
        "live_delivery_verified": False,
        "run_id": str(received.run_id) if received else None,
        "intake_notice_id": received.receipt["notice_id"] if received else None,
        "inventory_sha256": received.receipt["snapshot_sha256"] if received else None,
        "queue_snapshot_sha256": queue.snapshot_digest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    args = parser.parse_args()
    try:
        settings = CycleWorkerSettings.model_validate_json(private_text(args.settings))
        result = run_worker(settings, notify=None)
        print(json.dumps(result), flush=True)
        return 0 if result["code"] == "filebot_cycle_disabled" else 2
    except Exception:  # noqa: BLE001 -- no private configuration/source/SSH exception details
        print('{"code":"filebot_cycle_worker_stopped","filing_performed":false}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
