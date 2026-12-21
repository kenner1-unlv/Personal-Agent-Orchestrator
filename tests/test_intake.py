"""Synthetic finite intake/grant/transport boundaries; never personal folders or live SSH."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from pao.corpus import build_inventory
from pao.intake_models import (
    FolderGrant,
    FolderIdentity,
    FolderSettings,
    IntakeError,
    authorize,
    inventory_sha,
    notice_from_settings,
)
from pao.intake_wire import dispatch
from tests.test_export_worker import legacy_fixture


@pytest.mark.parametrize("crash", [False, True])
def test_receipt_retirement_preserves_exact_notice_or_keeps_pending(tmp_path, monkeypatch, crash):
    from pao import intake_worker as w

    source, control = tmp_path / "source", tmp_path / "control"
    source.mkdir(mode=0o700)
    control.mkdir(mode=0o700)
    legacy_fixture(source, "a" * 64)
    cfg = settings(source, control)
    inventory = build_inventory(source)
    notice = notice_from_settings(cfg, "b" * 64, inventory)
    pending = control / "intake-pending.json"
    w._write_private(pending, notice.model_dump(mode="json"))
    receipt = {
        "notice_id": notice.notice_id(),
        "code": "intake_ready",
        "snapshot_sha256": notice.candidate_sha256,
    }
    original = w._write_private

    def write(path, value):
        if crash and path.name.startswith("accepted-notice-"):
            raise OSError("synthetic journal failure")
        original(path, value)

    monkeypatch.setattr(w, "_write_private", write)
    if crash:
        with pytest.raises(OSError):
            w._acknowledge(control, pending, notice, receipt)
        assert pending.exists()
    else:
        w._acknowledge(control, pending, notice, receipt)
        assert not pending.exists()
        assert json.loads(
            (control / ("accepted-notice-" + notice.notice_id() + ".json")).read_text()
        ) == notice.model_dump(mode="json")


def settings(source, control, **changes):
    return FolderSettings(
        grant_id=uuid4(),
        grant_version=1,
        worker_id="synthetic-worker",
        profile_id="synthetic-profile",
        export_source=str(source),
        control_root=str(control),
        ssh_alias="synthetic-intake",
        **changes,
    )


def grant(cfg, **changes):
    return FolderGrant(
        grant_id=cfg.grant_id,
        version=cfg.grant_version,
        worker_id=cfg.worker_id,
        profile_id=cfg.profile_id,
        source_root=cfg.export_source,
        configuration_sha256=cfg.configuration_sha256(),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        **changes,
    )


def fixture(tmp_path):
    source, control = tmp_path / "source", tmp_path / "control"
    source.mkdir(mode=0o700)
    control.mkdir(mode=0o700)
    legacy_fixture(source)
    cfg = settings(source, control)
    inventory = build_inventory(source)
    notice = notice_from_settings(cfg, "a" * 64, inventory)
    return cfg, inventory, notice


def test_notice_is_deterministically_pinned_and_not_permission(tmp_path):
    cfg, inventory, notice = fixture(tmp_path)
    assert notice.notice_id() == notice_from_settings(cfg, "a" * 64, inventory).notice_id()
    with pytest.raises(IntakeError, match="intake_not_authorized"):
        authorize(grant(cfg), notice, datetime.now(UTC))
    authorize(grant(cfg, enabled=True), notice, datetime.now(UTC))
    changed = inventory.model_copy(update={"incomplete_messages": 1})
    assert inventory_sha(changed) != notice.candidate_sha256
    with pytest.raises(ValidationError, match="intake_inventory_mismatch"):
        type(notice)(**{**notice.model_dump(), "inventory": changed})


@pytest.mark.parametrize(
    "field,value",
    [
        ("worker_id", "other"),
        ("profile_id", "other"),
        ("configuration_sha256", "b" * 64),
        ("grant_version", 2),
        ("grant_id", uuid4()),
    ],
)
def test_wrong_enrollment_cannot_authorize(tmp_path, field, value):
    cfg, _, notice = fixture(tmp_path)
    with pytest.raises(IntakeError, match="intake_not_authorized"):
        authorize(
            grant(cfg, enabled=True), notice.model_copy(update={field: value}), datetime.now(UTC)
        )


def test_expiry_and_scope_changes_are_not_notice_authority(tmp_path):
    cfg, _, notice = fixture(tmp_path)
    enabled = grant(cfg, enabled=True)
    changed = enabled.model_copy(update={"max_changed_bytes": 2})
    assert enabled.scope_sha256() != changed.scope_sha256()
    assert enabled.scope_sha256() == enabled.model_copy(update={"enabled": False}).scope_sha256()
    with pytest.raises(IntakeError):
        authorize(
            enabled.model_copy(update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)}),
            notice,
            datetime.now(UTC),
        )


@pytest.mark.parametrize(
    "data",
    [
        {"action": "init"},
        {"action": "seed"},
        {"action": "cancel"},
        {"action": "shell", "command": "anything"},
        {"action": "checkpoint", "source_root": "/other"},
    ],
)
def test_wire_cannot_administer_or_expand_scope(tmp_path, data):
    cfg, _, _ = fixture(tmp_path)

    class Store:
        def grant(self):
            return grant(cfg, enabled=True)

    with pytest.raises(IntakeError, match="intake_protocol_invalid"):
        dispatch(Store(), {**data, "identity": cfg.identity()})


def test_identity_rejects_boolean_epoch_and_unknown_fields(tmp_path):
    cfg, _, _ = fixture(tmp_path)
    for update in ({"version": True}, {"source_root": "/other"}):
        with pytest.raises(ValidationError):
            FolderIdentity.model_validate_json(json.dumps({**cfg.identity(), **update}))


def test_incomplete_message_notice_rejected(tmp_path):
    _, inventory, notice = fixture(tmp_path)
    incomplete = inventory.model_copy(
        update={"files": tuple(f for f in inventory.files if f.name != "body.txt")}
    )
    with pytest.raises(ValidationError, match="intake_incomplete_message"):
        type(notice)(
            **{
                **notice.model_dump(),
                "inventory": incomplete,
                "candidate_sha256": inventory_sha(incomplete),
            }
        )


def test_scan_deadline_is_bounded_without_source_writes(tmp_path, monkeypatch):
    from pao import corpus

    cfg, _, _ = fixture(tmp_path)
    before = {str(p): p.read_bytes() for p in Path(cfg.export_source).rglob("*") if p.is_file()}
    timer = iter((0.0, 2.0))
    monkeypatch.setattr(corpus.time, "monotonic", lambda: next(timer))
    with pytest.raises(ValueError, match="corpus_scan_timeout"):
        build_inventory(Path(cfg.export_source), deadline_seconds=1)
    assert before == {
        str(p): p.read_bytes() for p in Path(cfg.export_source).rglob("*") if p.is_file()
    }


def test_delayed_wire_input_loads_current_grant_after_read(tmp_path, monkeypatch, capsys):
    import sys
    from types import SimpleNamespace

    from pao import intake_wire

    cfg, _, _ = fixture(tmp_path)
    events = []
    state = {"enabled": True}

    class Input:
        def read(self, size):
            events.append("input")
            state["enabled"] = False
            return json.dumps({"action": "checkpoint", "identity": cfg.identity()}).encode()

    class Store:
        def grant(self):
            return grant(cfg, enabled=state["enabled"])

        def checkpoint(self):
            assert not state["enabled"]
            raise IntakeError("intake_not_authorized")

    def load(path):
        events.append("settings")
        return Store()

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=Input()))
    monkeypatch.setattr(sys, "argv", ["intake", "--settings", str(tmp_path / "unused"), "wire"])
    monkeypatch.setattr(intake_wire, "load_intake", load)
    assert intake_wire.main() == 1
    assert events == ["input", "settings"]
    assert json.loads(capsys.readouterr().out)["code"] == "intake_operation_failed"


@pytest.mark.parametrize("bad_plan", ["duplicate", "oversized"])
def test_malformed_authenticated_plan_rejected_before_materializing_any_bytes(
    tmp_path, monkeypatch, bad_plan
):
    from pao import intake_worker
    from pao.export_gate import MAX_BATCH_BYTES
    from pao.intake_store import batch_request

    cfg, inventory, _ = fixture(tmp_path)
    if bad_plan == "oversized":
        files = tuple(
            f.model_copy(update={"size": MAX_BATCH_BYTES - 65536})
            if f.name in {"message.msg", "body.txt"}
            else f
            for f in inventory.files
        )
        inventory = inventory.model_copy(update={"files": files})
    notice = notice_from_settings(cfg, "a" * 64, inventory)
    chosen = list(inventory.files)
    if bad_plan == "duplicate":
        chosen.append(chosen[0])
    request = batch_request(
        grant(cfg, enabled=True), notice, 0, datetime.now(UTC) + timedelta(minutes=1)
    )

    class Client:
        def call(self, data):
            if data["action"] == "status":
                return {"notice_id": notice.notice_id(), "state": "receiving", "receipt": None}
            if data["action"] == "plan":
                return {
                    "notice_id": notice.notice_id(),
                    "receipt": None,
                    "requests": [
                        {
                            "index": 0,
                            "request": request.model_dump(mode="json"),
                            "files": [f.model_dump() for f in chosen],
                        }
                    ],
                }
            raise AssertionError("malformed plan must not upload")

    def forbidden(*args, **kwargs):
        raise AssertionError("byte materialization must not begin")

    monkeypatch.setattr(intake_worker, "checked_file", forbidden)
    with pytest.raises(IntakeError, match="intake_plan_invalid"):
        intake_worker._drive(
            cfg, Client(), Path(cfg.control_root), Path(cfg.control_root) / "unused", notice
        )
