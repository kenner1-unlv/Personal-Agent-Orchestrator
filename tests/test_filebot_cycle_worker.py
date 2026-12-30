"""Private synthetic fixtures; no live SSH, Codex, mail, token or outbox calls."""

import base64
import hashlib
import json
import sqlite3
import subprocess
from types import SimpleNamespace
from uuid import uuid4

import pytest

from pao import filebot_cycle_worker as worker
from pao.corpus import CorpusFile, CorpusInventory
from pao.filebot_candidates import CandidateQueue
from pao.filebot_planner import CodexPlannerSettings
from pao.intake_models import FolderSettings, notice_from_settings
from pao.intake_worker import _write_private
from pao.trello_client import TrelloItem, TrelloResult, TrelloState

DATA = b"Synthetic Example Company bottle drawing reference DRW-17."
SHA = hashlib.sha256(DATA).hexdigest()


def current_checkpoint(h):
    return {
        "grant_id": str(h.folder.grant_id),
        "configuration_sha256": h.folder.configuration_sha256(),
        "snapshot_sha256": h.notice.candidate_sha256,
    }


def ssh():
    return worker.TrelloSSHClient(
        worker.TrelloSSHSettings(
            ssh_alias="synthetic-orin",
            worker_binding="a" * 64,
        )
    )


@pytest.mark.parametrize("action", ["catalog", "verify", "upload"])
def test_ssh_adapter_fixed_command_and_bounded_hash_payload(monkeypatch, action):
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        result = {
            "state": "ready" if action == "catalog" else "verified",
            "reason": "synthetic",
            "posted": action == "upload",
            "attachment_id": "remote1",
            "sha256": SHA,
        }
        if action == "catalog":
            result.update(
                cards=[
                    {
                        "id": "card1",
                        "board_id": "board1",
                        "list_id": "list1",
                        "name": "Supplier",
                        "list_name": "Invoices",
                    }
                ],
                attachment_id=None,
                sha256=None,
            )
        return SimpleNamespace(returncode=0, stdout=json.dumps(result).encode())

    monkeypatch.setattr(worker.subprocess, "run", run)
    client = ssh()
    result = (
        client.catalog()
        if action == "catalog"
        else client.verify_upload("card1", DATA, SHA)
        if action == "verify"
        else client.upload("card1", "Synthetic invoice.txt", DATA, SHA)
    )
    assert result.state == (TrelloState.READY if action == "catalog" else TrelloState.VERIFIED)
    args, kwargs = calls[0]
    assert args[-2:] == ["synthetic-orin", "pao-trello-wire"]
    assert "-oStrictHostKeyChecking=yes" in args and "-oIdentitiesOnly=yes" in args
    payload = json.loads(kwargs["input"])
    assert payload["worker_binding"] == "a" * 64
    if action != "catalog":
        assert base64.b64decode(payload["data_base64"]) == DATA
        assert payload["source_sha256"] == SHA
    assert "filename" not in payload if action != "upload" else payload["filename"].endswith(".txt")
    assert not any(key in payload for key in ("url", "path", "token", "principal", "command"))


@pytest.mark.parametrize(
    "case", ["timeout", "returncode", "oversize", "invalid_json", "wrong_sha", "extra"]
)
def test_upload_transport_failure_stays_uncertain_without_retry(monkeypatch, case):
    calls = []

    def run(*args, **kwargs):
        calls.append(True)
        if case == "timeout":
            raise subprocess.TimeoutExpired("synthetic", 45)
        value = {
            "state": "verified",
            "reason": "synthetic",
            "posted": True,
            "attachment_id": "remote1",
            "sha256": SHA,
        }
        if case == "wrong_sha":
            value["sha256"] = "f" * 64
        if case == "extra":
            value["url"] = "https://example.invalid/private"
        raw = (
            b"x" * (worker.RESPONSE_LIMIT + 1)
            if case == "oversize"
            else b"not-json"
            if case == "invalid_json"
            else json.dumps(value).encode()
        )
        return SimpleNamespace(returncode=1 if case == "returncode" else 0, stdout=raw)

    monkeypatch.setattr(worker.subprocess, "run", run)
    result = ssh().upload("card1", "invoice.txt", DATA, SHA)
    assert result.state == TrelloState.UNCERTAIN and result.posted
    assert len(calls) == 1


def test_invalid_source_never_dispatches(monkeypatch):
    monkeypatch.setattr(worker.subprocess, "run", lambda *a, **k: pytest.fail("must not dispatch"))
    assert ssh().upload("card1", "invoice.txt", DATA, "f" * 64).state == TrelloState.DENIED
    assert ssh().upload("card1", "../escape", DATA, SHA).state == TrelloState.DENIED
    assert ssh().verify_upload("../../escape", DATA, SHA).state == TrelloState.DENIED


def private(path, value):
    path.write_text(json.dumps(value))
    path.chmod(0o600)
    return str(path)


@pytest.fixture
def runtime(tmp_path, request):
    return make_runtime(tmp_path, getattr(request, "param", DATA))


def make_runtime(tmp_path, attachment=DATA):
    source = tmp_path / "source"
    control = tmp_path / "control"
    source.mkdir(mode=0o700)
    control.mkdir(mode=0o700)
    message = source / ("a" * 64)
    message.mkdir(mode=0o700)
    files = []
    for name, data in [
        ("attachment-1.txt", attachment),
        ("body.txt", b"Synthetic body"),
        ("message.msg", b"Synthetic original"),
        (
            "complete.json",
            json.dumps(
                {
                    "schemaVersion": 1,
                    "id": message.name,
                    "attachments": [
                        {
                            "file": "attachment-1.txt",
                            "sha256": hashlib.sha256(attachment).hexdigest(),
                            "originalName": "Synthetic drawing DRW17.txt",
                        }
                    ],
                }
            ).encode(),
        ),
    ]:
        path = message / name
        path.write_bytes(data)
        files.append(
            CorpusFile(
                message_id=message.name,
                name=name,
                size=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                mtime_ns=path.stat().st_mtime_ns,
            )
        )
    inventory = CorpusInventory(source_root=str(source), files=tuple(files), incomplete_messages=0)
    folder = FolderSettings(
        grant_id=uuid4(),
        grant_version=1,
        worker_id="worker1",
        profile_id="profile1",
        export_source=str(source),
        control_root=str(control),
        ssh_alias="synthetic-intake",
    )
    notice = notice_from_settings(folder, "0" * 64, inventory)
    receipt = {
        "code": "intake_ready",
        "notice_id": notice.notice_id(),
        "snapshot_sha256": notice.candidate_sha256,
    }
    _write_private(
        control / ("accepted-notice-" + notice.notice_id() + ".json"),
        notice.model_dump(mode="json"),
    )
    ledger = tmp_path / "ledger.json"
    private(ledger, {"bySha256": {}, "observedRemoteAttachments": {}})
    index = tmp_path / "index.sqlite"
    with sqlite3.connect(index) as db:
        db.executescript(
            "CREATE TABLE messages(id TEXT);CREATE TABLE attachments(path TEXT);"
            "CREATE TABLE trello_files(sha256 TEXT PRIMARY KEY,supplier TEXT,reference TEXT,"
            "status TEXT,card_url TEXT,attachment_id TEXT,attachment_url TEXT,source_path TEXT,"
            "uploaded_sha256 TEXT,representation TEXT);"
        )
    index.chmod(0o600)
    queue = CandidateQueue(index, "synthetic")
    queue.install()
    rules = tmp_path / "rules.txt"
    rules.write_text("File routine Example Company invoices on the matching supplier card.")
    rules.chmod(0o600)
    config = worker.CycleWorkerSettings(
        enabled=True,
        upload_enabled=True,
        intake_settings_file=private(tmp_path / "intake.json", folder.model_dump(mode="json")),
        existing_index=str(index),
        ledger_file=str(ledger),
        cycle_root=str(control),
        scope="synthetic",
        allowed_board_ids=("board1",),
        trello=ssh().settings,
        planner=CodexPlannerSettings(
            codex_executable=str(tmp_path / "synthetic-codex"),
            executable_sha256="e" * 64,
            job_root=str(control),
            enabled=True,
        ),
        rules_file=str(rules),
        rules_sha256=hashlib.sha256(rules.read_bytes()).hexdigest(),
        company_scope="Example Company only",
    )
    return SimpleNamespace(
        config=config,
        folder=folder,
        notice=notice,
        receipt=receipt,
        queue=queue,
        ledger=ledger,
        inventory=inventory,
    )


def test_accepted_intake_requires_exact_journal_and_fresh_receipt(runtime, monkeypatch):
    h = runtime
    monkeypatch.setattr(worker, "intake_once", lambda settings, client: h.receipt)

    class Client:
        def call(self, value):
            if value == {"action": "checkpoint"}:
                return current_checkpoint(h)
            assert value == {"action": "status", "notice_id": h.notice.notice_id()}
            return {"notice_id": h.notice.notice_id(), "receipt": h.receipt}

    first = worker.accepted_intake(h.folder, Client())
    again = worker.accepted_intake(h.folder, Client())
    assert first.run_id == again.run_id
    assert first.inventory == h.inventory
    h.receipt["snapshot_sha256"] = "f" * 64
    with pytest.raises(ValueError, match="current_receipt"):
        worker.accepted_intake(h.folder, Client())


def test_missing_or_mismatched_fresh_status_blocks(runtime, monkeypatch):
    h = runtime
    monkeypatch.setattr(worker, "intake_once", lambda settings, client: h.receipt)
    client = SimpleNamespace(call=lambda data: {"notice_id": h.notice.notice_id(), "receipt": None})
    with pytest.raises(ValueError, match="current_receipt"):
        worker.accepted_intake(h.folder, client)


def test_revoked_or_changed_current_checkpoint_cannot_reuse_old_receipt(runtime, monkeypatch):
    h = runtime
    monkeypatch.setattr(worker, "intake_once", lambda settings, client: h.receipt)

    def call(data):
        if data["action"] == "status":
            return {"notice_id": h.notice.notice_id(), "receipt": h.receipt}
        return {**current_checkpoint(h), "snapshot_sha256": "f" * 64}

    with pytest.raises(ValueError, match="current_checkpoint"):
        worker.accepted_intake(h.folder, SimpleNamespace(call=call))


def test_disabled_and_notifier_gates_precede_any_private_runtime_reads(runtime, monkeypatch):
    monkeypatch.setattr(worker, "private_text", lambda path: pytest.fail("gate must precede read"))
    config = runtime.config
    assert (
        worker.run_worker(config.model_copy(update={"enabled": False}), notify=None)["code"]
        == "filebot_cycle_disabled"
    )
    assert worker.run_worker(config, notify=None)["code"] == "filebot_cycle_notifier_required"
    planner_disabled = config.model_copy(
        update={"planner": config.planner.model_copy(update={"enabled": False})}
    )
    assert (
        worker.run_worker(planner_disabled, notify=lambda *a: None)["code"]
        == "filebot_cycle_planner_disabled"
    )


@pytest.mark.parametrize(
    "runtime,financial",
    [(DATA, False), (b"Synthetic Supplier\r\nInvoice # INV-1701\r\nExample Company", True)],
    indirect=["runtime"],
)
def test_concrete_worker_upload_and_lost_response_recovery(runtime, monkeypatch, financial):
    h = runtime
    digest = next(item.sha256 for item in h.inventory.files if item.name.startswith("attachment-"))
    if financial:
        h.config = h.config.model_copy(
            update={
                "financial_routes": (
                    worker.SupplierRoute(card_id="card1", supplier="Synthetic Supplier"),
                )
            }
        )
    monkeypatch.setattr(worker, "intake_once", lambda settings, client: h.receipt)
    client = SimpleNamespace(
        call=lambda data: (
            current_checkpoint(h)
            if data["action"] == "checkpoint"
            else {"notice_id": h.notice.notice_id(), "receipt": h.receipt}
        )
    )
    attempts = []

    def runner_factory(settings, attempt):
        attempts.append(attempt)

        def run(prompt):
            assert "complete_text" in prompt and "trusted_rules" in prompt
            return json.dumps(
                {
                    "decision": "attach",
                    "source_sha256": digest,
                    "target_card_id": "card1",
                    "filename": "Example Company Invoice INV-17.txt",
                    "classification": "invoice" if financial else "business_document",
                    "reason": "Synthetic unambiguous match",
                    "financial_revision": False,
                    "approval_required": False,
                    "ambiguous": False,
                    "company_matches_scope": True,
                }
            )

        return run

    class Remote:
        exists = False
        crash = True
        posts = 0

        def catalog(self):
            return TrelloResult(
                TrelloState.READY,
                "synthetic",
                cards=(
                    TrelloItem(
                        "card1",
                        "Synthetic Supplier",
                        "board1",
                        list_id="list1",
                        list_name="Invoices",
                    ),
                ),
            )

        def verify_upload(self, card, data, sha):
            return TrelloResult(
                TrelloState.VERIFIED if self.exists else TrelloState.ABSENT,
                "synthetic",
                attachment_id="remote1" if self.exists else None,
                sha256=sha if self.exists else None,
                attachment_name="Remote confirmed drawing.txt" if self.exists else None,
                attachment_filename="stored drawing.txt" if self.exists else None,
                card_url="https://trello.com/c/AbCd1234" if self.exists else None,
                mime_type="text/plain" if self.exists else None,
            )

        def upload(self, card, filename, data, sha):
            self.posts += 1
            self.exists = True
            assert h.queue.counts() == {"upload_uncertain": 1}
            if self.crash:
                raise ConnectionError("synthetic lost response")
            return TrelloResult(
                TrelloState.VERIFIED,
                "synthetic",
                attachment_id="remote1",
                sha256=sha,
                posted=True,
                attachment_name="Remote confirmed drawing.txt",
                attachment_filename="stored drawing.txt",
                card_url="https://trello.com/c/AbCd1234",
                mime_type="text/plain",
            )

    remote = Remote()
    options = {
        "notify": lambda *a: None,
        "intake_client": client,
        "trello_client": remote,
        "runner_factory": runner_factory,
    }
    if financial:
        # A different copy of this invoice may already have posted from another scope.
        other = CandidateQueue(h.queue.path, "second-scope")
        other.discover(h.inventory)
        other.access(True)
        prior = other.pending()[0]
        other.classify(prior["id"], "invoice", "card1")
        with other.connect() as db:
            db.execute("UPDATE pao_candidates SET source_sha=? WHERE id=?", ("b" * 64, prior["id"]))
        attempt = other.begin_upload(prior["id"])
        blocked = worker.run_worker(h.config, **options)
        assert blocked["verified"] == remote.posts == 0
        assert other.counts() == {"upload_uncertain": 1}
        assert h.queue.pending()[0]["attempt_id"] is None
        other.verified(prior["id"], "confirmed", "b" * 64, "card1", attempt=attempt)
    with pytest.raises(ConnectionError):
        worker.run_worker(h.config, **options)
    assert remote.posts == 1 and len(attempts) == 1
    remote.crash = False
    result = worker.run_worker(h.config, **options)
    assert result["verified"] == 1 and result["all_caught_up"]
    assert remote.posts == 1 and len(attempts) == 1
    record = json.loads(h.ledger.read_text())["bySha256"][digest]
    if financial:
        assert (record["supplier"], record["reference"]) == ("Synthetic Supplier", "INV-1701")
    else:
        assert record["supplier"] == record["reference"] == "unknown"
    assert record["name"] == "Remote confirmed drawing.txt"
    assert record["cardUrl"] == "https://trello.com/c/AbCd1234"
    assert record["attachmentUrl"].endswith("/download/stored%20drawing.txt")
    assert (
        json.loads(h.ledger.read_text())["observedRemoteAttachments"]["remote1"]["fileName"]
        == "stored drawing.txt"
    )
    assert record["sourceMessageIds"] == ["a" * 64]
    again = worker.run_worker(h.config, **options)
    assert again["verified"] == 1 and again["verified_this_pass"] == 0
    assert remote.posts == 1


def test_rules_changed_stops_before_intake(runtime, monkeypatch):
    monkeypatch.setattr(
        worker, "accepted_intake", lambda *a: pytest.fail("rules gate before intake")
    )
    bad = runtime.config.model_copy(update={"rules_sha256": "f" * 64})
    with pytest.raises(ValueError, match="rules_changed"):
        worker.run_worker(bad, notify=lambda *a: None)
