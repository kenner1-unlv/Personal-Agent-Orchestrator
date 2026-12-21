"""Crash/report reconstruction in the EXISTING synthetic SQLite index; no live adapters."""

import hashlib
import json
import sqlite3
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from pao.corpus import CorpusFile, CorpusInventory
from pao.filebot_candidates import CandidateQueue
from pao.filebot_contracts import WorkflowError
from pao.filebot_cycle import CycleIntake, run_cycle
from pao.filebot_notify_wire import render_summary
from pao.filebot_planner import FilingProposal
from pao.intake_models import inventory_sha
from pao.trello_client import TrelloItem, TrelloResult, TrelloState


class SyntheticCrash(RuntimeError):
    pass


def make_cycle(tmp_path, *, documents, distinct_cards=False):
    source, control = tmp_path / "source", tmp_path / "control"
    source.mkdir(mode=0o700)
    control.mkdir(mode=0o700)
    message = source / ("a" * 64)
    message.mkdir(mode=0o700)
    items, metadata, destinations = [], [], {}
    for number in range(documents):
        name = f"attachment-{number:03d}.txt"
        data = f"Synthetic ordinary document {number}".encode()
        path = message / name
        path.write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        items.append(
            CorpusFile(
                message_id=message.name,
                name=name,
                size=len(data),
                sha256=sha,
                mtime_ns=path.stat().st_mtime_ns,
            )
        )
        metadata.append(
            {"file": name, "originalName": f"Synthetic document {number}.txt", "sha256": sha}
        )
        destinations[sha] = f"card{number + 1}" if distinct_cards else "card1"
    marker = message / "complete.json"
    marker.write_text(json.dumps({"schemaVersion": 1, "id": message.name, "attachments": metadata}))
    items.append(
        CorpusFile(
            message_id=message.name,
            name=marker.name,
            size=marker.stat().st_size,
            sha256=hashlib.sha256(marker.read_bytes()).hexdigest(),
            mtime_ns=marker.stat().st_mtime_ns,
        )
    )
    inventory = CorpusInventory(source_root=str(source), files=tuple(items), incomplete_messages=0)
    received = CycleIntake(
        uuid4(), inventory, {"code": "intake_ready", "snapshot_sha256": inventory_sha(inventory)}
    )
    index = tmp_path / "existing.sqlite"
    with sqlite3.connect(index) as connection:
        connection.executescript(
            "CREATE TABLE messages(id TEXT); CREATE TABLE attachments(path TEXT); "
            "CREATE TABLE trello_files(sha256 TEXT);"
        )
    index.chmod(0o600)
    queue = CandidateQueue(index, "synthetic-scope")
    queue.install()
    models, uploads, verified = [], [], set()
    cards = tuple(
        TrelloItem(card, f"Synthetic {card}", "board1", list_id="list1", list_name="Documents")
        for card in sorted(set(destinations.values()))
    )

    class Remote:
        def catalog(self):
            return TrelloResult(TrelloState.READY, "synthetic", cards=cards)

        def verify_upload(self, card, data, sha):
            return TrelloResult(
                TrelloState.VERIFIED if sha in verified else TrelloState.ABSENT,
                "synthetic",
                attachment_id="remote" + sha[:12] if sha in verified else None,
                sha256=sha if sha in verified else None,
            )

        def upload(self, card, filename, data, sha):
            assert sha not in verified, "a terminal source must never be uploaded twice"
            verified.add(sha)
            uploads.append((sha, card))
            return TrelloResult(
                TrelloState.VERIFIED,
                "synthetic",
                attachment_id="remote" + sha[:12],
                sha256=sha,
                posted=True,
            )

    def planner(data, filename, sha, catalog):
        assert sha not in models, "a durable terminal proposal must not be planned twice"
        models.append(sha)
        return FilingProposal(
            decision="attach",
            source_sha256=sha,
            target_card_id=destinations[sha],
            filename=filename,
            classification="business_document",
            reason="Synthetic match",
            financial_revision=False,
            approval_required=False,
            ambiguous=False,
            company_matches_scope=True,
        )

    options = {
        "queue": queue,
        "control_root": control,
        "intake": lambda: received,
        "trello": Remote(),
        "planner": planner,
        "commit": lambda *a: True,
        "existing_identity": lambda sha: None,
        "planning_binding": "b" * 64,
        "notify": lambda *a: None,
        "allowed_board_ids": frozenset({"board1"}),
        "upload_enabled": True,
    }
    return SimpleNamespace(
        queue=queue,
        received=received,
        options=options,
        models=models,
        uploads=uploads,
        destinations=destinations,
    )


def interrupt_after(harness, completed):
    def admission():
        if len(harness.queue.run_results(harness.received.run_id)) >= completed:
            raise SyntheticCrash("synthetic interruption after durable candidate success")

    return admission


def test_crash_after_terminal_verification_reconstructs_same_run_report(tmp_path):
    h = make_cycle(tmp_path, documents=2)
    with pytest.raises(SyntheticCrash):
        run_cycle(**h.options, before_action=interrupt_after(h, 1))
    first = h.queue.run_results(h.received.run_id)
    assert len(first) == 1
    source = h.uploads[0][0]
    assert h.queue.counts().get("uploaded_verified") == 1
    restarted = CandidateQueue(h.queue.path, h.queue.scope)
    result = run_cycle(**{**h.options, "queue": restarted})
    assert result["verified"] == 2
    assert result["verified_this_pass"] == 1
    assert source in result["source_refs"] and len(result["source_refs"]) == 2
    assert result["report_cards"] == ({"card_id": "card1", "name": "Synthetic card1", "count": 2},)
    rendered = render_summary(result["report_cards"], 0, 0, 0, allowed_card_ids={"card1"})
    assert "2 verified" in rendered and "https://trello.com/c/card1" in rendered
    assert len(h.models) == len(h.uploads) == 2
    replay = run_cycle(**{**h.options, "queue": restarted})
    assert replay["verified"] == 2 and replay["report_cards"] == result["report_cards"]
    assert replay["verified_this_pass"] == 0
    assert len(h.models) == len(h.uploads) == 2
    assert restarted.run_results(uuid4()) == []


def test_total_25_file_budget_survives_multiple_invocations(tmp_path):
    h = make_cycle(tmp_path, documents=30)
    with pytest.raises(SyntheticCrash):
        run_cycle(**h.options, before_action=interrupt_after(h, 10))
    result = run_cycle(**h.options)
    assert result["verified"] == 25
    assert result["verified_this_pass"] == 15
    assert len(h.queue.run_results(h.received.run_id)) == 25
    assert len(h.uploads) == 25 and len(result["source_refs"]) == 25
    assert result["report_cards"][0]["count"] == 25
    assert not result["all_caught_up"]
    again = run_cycle(**h.options)
    assert again["verified"] == 25 and len(h.uploads) == 25
    assert again["verified_this_pass"] == 0
    # A separately admitted run can own the remaining work; an old run cannot exceed25.
    new_run = replace(h.received, run_id=uuid4())
    following = run_cycle(**{**h.options, "intake": lambda: new_run})
    assert following["verified"] == 5 and len(h.uploads) == 30


def test_eight_distinct_card_budget_survives_crash_and_restart(tmp_path):
    h = make_cycle(tmp_path, documents=10, distinct_cards=True)
    with pytest.raises(SyntheticCrash):
        run_cycle(**h.options, before_action=interrupt_after(h, 4))
    result = run_cycle(**h.options)
    assert result["verified"] == 8 and len(result["report_cards"]) == 8
    assert result["verified_this_pass"] == 4
    assert sum(card["count"] for card in result["report_cards"]) == 8
    assert len(h.uploads) == 8
    replay = run_cycle(**h.options)
    assert replay["verified"] == 8 and len(replay["report_cards"]) == 8
    assert replay["verified_this_pass"] == 0
    assert len(h.uploads) == 8


def test_auth_outage_after_crash_preserves_previously_completed_report(tmp_path):
    h = make_cycle(tmp_path, documents=2)
    with pytest.raises(SyntheticCrash):
        run_cycle(**h.options, before_action=interrupt_after(h, 1))
    unavailable = SimpleNamespace(
        catalog=lambda: TrelloResult(
            TrelloState.AUTH_REQUIRED,
            "synthetic_auth_unavailable",
        )
    )
    result = run_cycle(**{**h.options, "trello": unavailable})
    assert result["code"] == "filebot_waiting_trello"
    assert result["verified"] == 1 and result["verified_this_pass"] == 0
    assert result["source_refs"] == (h.uploads[0][0],)
    assert result["report_cards"] == ({"card_id": "card1", "name": "Synthetic card1", "count": 1},)
    assert len(h.models) == len(h.uploads) == 1


def test_verified_status_and_run_result_insert_are_atomic(tmp_path):
    h = make_cycle(tmp_path, documents=1)
    h.queue.discover(h.received.inventory)
    h.queue.access(True)
    candidate = h.queue.pending()[0]
    h.queue.classify(
        candidate["id"], "business_document", "card1", filename="Synthetic document.txt"
    )
    attempt = h.queue.begin_upload(candidate["id"])
    with sqlite3.connect(h.queue.path) as connection:
        connection.executescript(
            "CREATE TRIGGER reject_result BEFORE INSERT ON pao_candidate_run_results "
            "BEGIN SELECT RAISE(ABORT,'synthetic atomicity failure'); END;"
        )
    args = (candidate["id"], "remote1", candidate["source_sha"], "card1")
    kwargs = {"attempt": attempt, "run_id": h.received.run_id, "card_name": "Synthetic card1"}
    with pytest.raises(sqlite3.IntegrityError, match="atomicity"):
        h.queue.verified(*args, **kwargs)
    assert h.queue.counts() == {"upload_uncertain": 1}
    assert h.queue.run_results(h.received.run_id) == []
    with sqlite3.connect(h.queue.path) as connection:
        connection.execute("DROP TRIGGER reject_result")
    h.queue.verified(*args, **kwargs)
    assert h.queue.counts() == {"uploaded_verified": 1}
    recorded = h.queue.run_results(h.received.run_id)
    assert len(recorded) == 1
    assert recorded[0]["candidate_id"] == candidate["id"]
    assert recorded[0]["outcome"] == "uploaded_verified"
    assert recorded[0]["card_name"] == "Synthetic card1"
    # Exact proof replay cannot rewrite the original operation's human report name/outcome.
    h.queue.verified(*args, **{**kwargs, "duplicate": True, "card_name": "Later renamed card"})
    assert h.queue.run_results(h.received.run_id) == recorded
    with pytest.raises(WorkflowError):
        h.queue.verified(
            candidate["id"],
            "conflictingremote",
            candidate["source_sha"],
            "card1",
            run_id=h.received.run_id,
            card_name="Synthetic card1",
            duplicate=True,
        )
    assert h.queue.run_results(h.received.run_id) == recorded
    assert (
        CandidateQueue(h.queue.path, "other-synthetic-scope").run_results(h.received.run_id) == []
    )
