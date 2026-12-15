"""Synthetic one-shot observations; no mail, networking, model calls or authority changes."""

import hashlib
import json

import pytest

from pao.corpus import build_inventory
from pao.export_gate import ExportGateError
from pao.folder_check import check_once, observe
from tests.test_export_worker import config, legacy_fixture


def fixture(tmp_path):
    source, control = tmp_path / "source", tmp_path / "control"
    source.mkdir(mode=0o700)
    control.mkdir(mode=0o700)
    message = legacy_fixture(source)
    baseline = build_inventory(source)
    path = control / "acknowledged.json"
    raw = baseline.model_dump_json().encode()
    path.write_bytes(raw)
    cfg = config(control).model_copy(
        update={
            "export_source": str(source),
            "inventory_file": str(path),
            "inventory_sha256": hashlib.sha256(raw).hexdigest(),
        }
    )
    return cfg, source, control, message, raw


def test_unchanged_check_is_quiet_and_does_not_advance_acknowledgement(tmp_path):
    cfg, source, control, _, raw = fixture(tmp_path)
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    result = check_once(cfg)
    assert result["code"] == "no_observed_changes"
    assert (
        result["changed_files"] == 0 and not result["accepted"] and not result["notification_sent"]
    )
    assert not list(control.glob("observation-*.json"))
    assert (control / "acknowledged.json").read_bytes() == raw
    assert {
        p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()
    } == before


def test_new_completed_message_and_changed_body_are_exact_candidates(tmp_path):
    cfg, source, control, old, raw = fixture(tmp_path)
    legacy_fixture(source, "b" * 64)
    (old / "body.txt").write_bytes(b"new synthetic source revision")
    observation, result = observe(cfg)
    assert result["code"] == "changes_detected"
    assert result["changed_files"] == 5 and result["changed_messages"] == 2
    assert check_once(cfg)["observation_saved"]
    saved = json.loads(next(control.glob("observation-*.json")).read_text())
    assert not saved["accepted"]
    assert saved["changed"] == observation["changed"]
    assert (control / "acknowledged.json").read_bytes() == raw


def test_incomplete_or_removed_exports_are_not_no_new_mail_or_delete_permission(tmp_path):
    cfg, source, _, message, _ = fixture(tmp_path)
    (source / ("b" * 64)).mkdir()
    _, result = observe(cfg)
    assert result["code"] == "incomplete_exports"
    assert result["incomplete_exports"] == 1 and result["changed_files"] == 0
    (message / "complete.json").unlink()
    _, result = observe(cfg)
    assert result["observed_missing_files"] == 4 and not result["accepted"]


def test_wrong_source_and_control_overlap_fail_closed(tmp_path):
    cfg, source, control, _, _ = fixture(tmp_path)
    with pytest.raises(ExportGateError, match="folder_check_source_mismatch"):
        observe(cfg.model_copy(update={"export_source": str(control)}))
    with pytest.raises(ExportGateError, match="folder_check_control_source_overlap"):
        check_once(cfg.model_copy(update={"spool_root": str(source)}))
