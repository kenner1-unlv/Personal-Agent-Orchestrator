"""Scheduled-equivalent finite pass with synthetic source and remote adapters only."""

import hashlib
import sqlite3
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from pao.corpus import CorpusFile, CorpusInventory
from pao.filebot_candidates import CandidateQueue
from pao.filebot_cycle import CycleIntake, run_cycle
from pao.filebot_planner import FilingProposal
from pao.intake_models import inventory_sha
from pao.trello_client import TrelloItem, TrelloResult, TrelloState


@pytest.fixture
def harness(tmp_path):
    source = tmp_path / "source"
    source.mkdir(mode=0o700)
    message = source / ("a" * 64)
    message.mkdir(mode=0o700)
    path = message / "attachment-1.txt"
    content = b"Synthetic Example invoice 17"
    path.write_bytes(content)
    sha = hashlib.sha256(content).hexdigest()
    item = CorpusFile(
        message_id=message.name,
        name=path.name,
        size=len(content),
        sha256=sha,
        mtime_ns=path.stat().st_mtime_ns,
    )
    inventory = CorpusInventory(source_root=str(source), files=(item,), incomplete_messages=0)
    index = tmp_path / "existing.sqlite"
    with sqlite3.connect(index) as c:
        c.executescript(
            "CREATE TABLE messages(id TEXT); CREATE TABLE attachments(path TEXT); "
            "CREATE TABLE trello_files(sha256 TEXT);"
        )
    index.chmod(0o600)
    q = CandidateQueue(index.resolve(), "synthetic-scope")
    q.install()
    control = tmp_path / "control"
    control.mkdir(mode=0o700)
    received = CycleIntake(
        uuid4(), inventory, {"code": "intake_ready", "snapshot_sha256": inventory_sha(inventory)}
    )
    proposal = FilingProposal(
        decision="attach",
        source_sha256=sha,
        target_card_id="card1",
        filename="Example invoice17.txt",
        classification="invoice",
        reason="Synthetic match",
        financial_revision=False,
        approval_required=False,
        ambiguous=False,
        company_matches_scope=True,
    )
    events, reports = [], {}

    class Remote:
        available = False
        exists = False
        crash = False
        posts = 0

        def catalog(self):
            events.append("catalog")
            return TrelloResult(
                TrelloState.READY if self.available else TrelloState.AUTH_REQUIRED,
                "synthetic",
                cards=(
                    TrelloItem(
                        "card1", "Supplier", "board1", list_id="list1", list_name="Invoices"
                    ),
                ),
            )

        def verify_upload(self, card, data, digest):
            events.append("readback")
            return TrelloResult(
                TrelloState.VERIFIED if self.exists else TrelloState.ABSENT,
                "synthetic",
                attachment_id="remote1" if self.exists else None,
                sha256=digest if self.exists else None,
            )

        def upload(self, card, name, data, digest):
            self.posts += 1
            # Assert on-disk intent precedes the external side effect.
            assert q.counts() == {"upload_uncertain": 1}
            self.exists = True
            if self.crash:
                raise ConnectionError("synthetic dropped response")
            return TrelloResult(
                TrelloState.VERIFIED,
                "synthetic",
                attachment_id="remote1",
                sha256=digest,
                posted=True,
            )

    remote = Remote()

    def intake():
        events.append("intake")
        return received

    def notify(key, text):
        reports.setdefault(key, text)

    kwargs = {
        "queue": q,
        "control_root": control,
        "intake": intake,
        "trello": remote,
        "planner": lambda *args: proposal,
        "commit": lambda *args: True,
        "existing_card": lambda sha: None,
        "planning_binding": "c" * 64,
        "notify": notify,
        "allowed_board_ids": frozenset({"board1"}),
        "upload_enabled": True,
    }
    return SimpleNamespace(
        q=q,
        remote=remote,
        kwargs=kwargs,
        events=events,
        reports=reports,
        received=received,
        proposal=proposal,
        path=path,
    )


def test_mail_continues_during_auth_outage_restart_and_same_morning_recovery(harness):
    h = harness
    assert run_cycle(**h.kwargs)["code"] == "filebot_waiting_trello"
    assert h.events == ["intake", "catalog"]
    assert h.q.counts() == {"waiting_trello": 1}
    run_cycle(**{**h.kwargs, "queue": CandidateQueue(h.q.path, h.q.scope)})
    assert len(h.reports) == 1 and h.remote.posts == 0
    h.remote.available = True
    result = run_cycle(**h.kwargs)
    assert result["verified"] == 1 and h.remote.posts == 1
    assert h.events[-1] == "readback"  # preflight remote dedup before POST
    assert run_cycle(**h.kwargs)["verified"] == 0
    assert h.remote.posts == 1


def test_crash_after_post_recovers_by_remote_sha_without_second_upload(harness):
    h = harness
    h.remote.available = h.remote.crash = True
    with pytest.raises(ConnectionError):
        run_cycle(**h.kwargs)
    assert h.q.counts() == {"upload_uncertain": 1}
    h.remote.crash = False
    h.kwargs["planner"] = lambda *a: pytest.fail("uncertain upload must not be replanned")
    assert run_cycle(**h.kwargs)["verified"] == 1
    assert h.q.counts() == {"duplicate_verified": 1}
    assert h.remote.posts == 1


def test_uncertain_absent_is_not_permission_to_retry(harness):
    h = harness
    h.remote.available = h.remote.crash = True
    with pytest.raises(ConnectionError):
        run_cycle(**h.kwargs)
    h.remote.exists = False
    run_cycle(**h.kwargs)
    assert h.remote.posts == 1
    assert h.q.counts() == {"upload_uncertain": 1}


@pytest.mark.parametrize("field", ["ambiguous", "financial_revision", "approval_required"])
def test_untrusted_proposal_cannot_override_holds(harness, field):
    h = harness
    h.remote.available = True
    h.kwargs["planner"] = lambda *a: h.proposal.model_copy(update={field: True})
    assert not run_cycle(**h.kwargs)["all_caught_up"]
    assert h.q.counts() == {"held_review": 1} and h.remote.posts == 0


def test_no_upload_without_explicit_enabled_policy(harness):
    h = harness
    h.remote.available = True
    result = run_cycle(**{**h.kwargs, "upload_enabled": False})
    assert not result["all_caught_up"] and h.remote.posts == 0


def test_classified_safe_proposal_is_reused_not_replanned(harness):
    h = harness
    h.remote.available = True
    run_cycle(**{**h.kwargs, "upload_enabled": False})
    h.kwargs["planner"] = lambda *a: pytest.fail("durable proposal must be reused")
    assert run_cycle(**h.kwargs)["verified"] == 1


@pytest.mark.parametrize("classification", ["unknown", "unrelated"])
def test_model_unknown_cannot_authorize_attachment(harness, classification):
    h = harness
    h.remote.available = True
    h.kwargs["planner"] = lambda *a: h.proposal.model_copy(
        update={"classification": classification}
    )
    assert not run_cycle(**h.kwargs)["all_caught_up"]
    assert h.remote.posts == 0


def test_model_work_using_whole_deadline_cannot_start_upload(harness, monkeypatch):
    h = harness
    h.remote.available = True
    tick = [1]
    monkeypatch.setattr("pao.filebot_cycle.time.monotonic", lambda: tick[0])

    def slow_planner(*args):
        tick[0] = 1000
        return h.proposal

    h.kwargs["planner"] = slow_planner
    assert not run_cycle(**h.kwargs)["all_caught_up"]
    assert h.remote.posts == 0 and "readback" not in h.events


def test_incomplete_intake_never_contacts_trello_or_discovers(harness):
    h = harness
    h.kwargs["intake"] = lambda: replace(h.received, receipt={"code": "incomplete_exports"})
    with pytest.raises(ValueError, match="canonical_intake"):
        run_cycle(**h.kwargs)
    assert not h.events and not h.q.counts()


def test_failed_ledger_commit_does_not_mark_filed_and_does_not_repost(harness):
    h = harness
    h.remote.available = True
    h.kwargs["commit"] = lambda *a: False
    assert not run_cycle(**h.kwargs)["all_caught_up"]
    assert h.q.counts() == {"upload_uncertain": 1}
    h.kwargs["commit"] = lambda *a: True
    assert run_cycle(**h.kwargs)["verified"] == 1 and h.remote.posts == 1


def test_prior_ledger_match_uses_original_destination_and_current_remote_sha(harness):
    h = harness
    h.remote.available = h.remote.exists = True
    h.kwargs["existing_card"] = lambda sha: "card1"
    h.kwargs["planner"] = lambda *args: pytest.fail("legacy match needs no new model decision")
    assert run_cycle(**h.kwargs)["verified"] == 1
    assert h.q.counts() == {"duplicate_verified": 1} and h.remote.posts == 0


def test_missing_historical_upload_is_held_not_reposted(harness):
    h = harness
    h.remote.available = True
    h.kwargs["existing_card"] = lambda sha: "card1"
    result = run_cycle(**h.kwargs)
    assert not result["all_caught_up"]
    assert h.q.counts() == {"held_review": 1} and h.remote.posts == 0


def test_report_enqueue_crash_retries_same_transition_key(harness):
    h = harness
    keys = []

    def uncertain_enqueue(key, text):
        keys.append(key)
        raise ConnectionError("synthetic enqueue response lost")

    with pytest.raises(ConnectionError):
        run_cycle(**{**h.kwargs, "notify": uncertain_enqueue})
    run_cycle(**h.kwargs)
    assert list(h.reports) == keys


def test_overlapping_cycle_cannot_even_start_intake(harness):
    from pao.intake_worker import worker_lock

    h = harness
    with (
        worker_lock(h.kwargs["control_root"], filename=".filebot-cycle.lock"),
        pytest.raises(OSError),
    ):
        run_cycle(**h.kwargs)
    assert not h.events
