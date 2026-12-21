"""Synthetic existing legacy JSON/SQLite stores, no private business sources."""

import json
import os
import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from pao.filebot_verified_commit import VerifiedCommit, VerifiedSuccess
from pao.trello_client import TrelloResult, TrelloState

SHA = "a" * 64
EVIDENCE = VerifiedSuccess(
    sha256=SHA,
    card_id="cardA",
    attachment_id="attachmentA",
    name="synthetic.pdf",
    source_path="synthetic/original.pdf",
    source_message_ids=("syntheticMessageA",),
    supplier="Synthetic supplier",
    reference="Synthetic reference",
    card_url="https://trello.com/c/syntheticCard",
    attachment_url="https://api.trello.com/1/cards/cardA/attachments/attachmentA/download/synthetic.pdf",
    mime_type="application/pdf",
    size=42,
    verified_utc="2026-12-20T14:00:00Z",
)
PROOF = TrelloResult(
    TrelloState.VERIFIED, "remote_content_verified", attachment_id="attachmentA", sha256=SHA
)


@pytest.fixture
def stores(tmp_path):
    ledger = tmp_path / "existing-ledger.json"
    ledger.write_text(
        json.dumps(
            {
                "updatedUtc": "2026-12-19T00:00:00Z",
                "trackedUploadedFiles": 7,
                "heldFiles": [{"opaque": "preserve"}],
                "renderEquivalentDuplicates": [],
                "cards": {"other": {"opaque": 42}},
                "bySha256": {"b" * 64: {"opaque": "legacy original", "sha256": "b" * 64}},
                "observedRemoteAttachments": {"otherAttachment": {"opaque": "legacy remote"}},
                "notes": ["synthetic notes"],
                "unknownRoot": {"exact": [1, 2, 3]},
            }
        ),
        encoding="utf-8",
    )
    ledger.chmod(0o600)
    index = tmp_path / "existing-index.sqlite"
    with closing(sqlite3.connect(index)) as connection, connection:
        connection.execute("""CREATE TABLE trello_files(
            sha256 TEXT PRIMARY KEY,supplier TEXT,reference TEXT,status TEXT,card_url TEXT,
            attachment_id TEXT,attachment_url TEXT,source_path TEXT,uploaded_sha256 TEXT,
            representation TEXT,unknown_column TEXT DEFAULT 'preserve default')""")
        connection.execute("CREATE TABLE unrelated(secret TEXT)")
        connection.execute("INSERT INTO unrelated VALUES('synthetic existing row')")
    index.chmod(0o600)
    return ledger, index


def test_verified_success_preserves_unknown_history_and_mirrors_existing_schema(stores):
    ledger, index = stores
    before = json.loads(ledger.read_text())
    result = VerifiedCommit(ledger, index).record(EVIDENCE, PROOF)
    assert result.state == "recorded" and result.ledger_durable and result.index_mirrored
    after = json.loads(ledger.read_text())
    for key in ("heldFiles", "renderEquivalentDuplicates", "cards", "notes", "unknownRoot"):
        assert after[key] == before[key]
    assert after["bySha256"]["b" * 64] == before["bySha256"]["b" * 64]
    assert (
        after["observedRemoteAttachments"]["otherAttachment"]
        == before["observedRemoteAttachments"]["otherAttachment"]
    )
    assert after["bySha256"][SHA]["sourceMessageIds"] == ["syntheticMessageA"]
    assert "isMalicious" not in after["observedRemoteAttachments"]["attachmentA"]
    with closing(sqlite3.connect(index)) as connection, connection:
        row = connection.execute(
            "SELECT sha256,uploaded_sha256,representation,unknown_column FROM trello_files"
        ).fetchone()
        assert row == (SHA, SHA, "original", "preserve default")
        assert connection.execute("SELECT secret FROM unrelated").fetchone()[0] == (
            "synthetic existing row"
        )


def test_replay_idempotent_no_rewrite_and_preserves_new_unknown_fields(stores):
    ledger, index = stores
    commit = VerifiedCommit(ledger, index)
    assert commit.record(EVIDENCE, PROOF).state == "recorded"
    data = json.loads(ledger.read_text())
    data["bySha256"][SHA]["unknownRecord"] = ["keep"]
    ledger.write_text(json.dumps(data), encoding="utf-8")
    original = ledger.read_bytes()
    result = commit.record(EVIDENCE, PROOF)
    assert result.state == "replayed" and result.index_mirrored
    assert ledger.read_bytes() == original
    with closing(sqlite3.connect(index)) as connection, connection:
        assert connection.execute("SELECT count(*) FROM trello_files").fetchone()[0] == 1


def test_failure_between_ledger_and_index_is_repaired_without_remote_operation(stores):
    ledger, index = stores
    with closing(sqlite3.connect(index)) as connection, connection:
        connection.execute(
            "CREATE TRIGGER fail_insert BEFORE INSERT ON trello_files "
            "BEGIN SELECT RAISE(ABORT,'synthetic failure'); END"
        )
    commit = VerifiedCommit(ledger, index)
    first = commit.record(EVIDENCE, PROOF)
    assert first.state == "index_pending" and first.ledger_durable and not first.index_mirrored
    original = ledger.read_bytes()
    with closing(sqlite3.connect(index)) as connection, connection:
        assert connection.execute("SELECT count(*) FROM trello_files").fetchone()[0] == 0
        connection.execute("DROP TRIGGER fail_insert")
    repaired = commit.record(EVIDENCE, PROOF)
    assert repaired.state == "replayed" and repaired.index_mirrored
    assert ledger.read_bytes() == original


@pytest.mark.parametrize("kind", ["ledger", "index", "remote"])
def test_existing_conflicts_are_held_not_overwritten(stores, kind):
    ledger, index = stores
    if kind == "ledger":
        data = json.loads(ledger.read_text())
        data["bySha256"][SHA] = {"sha256": SHA, "attachmentId": "conflicting"}
        ledger.write_text(json.dumps(data), encoding="utf-8")
    elif kind == "remote":
        data = json.loads(ledger.read_text())
        data["observedRemoteAttachments"]["attachmentA"] = {"id": "attachmentA", "bytes": 999}
        ledger.write_text(json.dumps(data), encoding="utf-8")
    else:
        with closing(sqlite3.connect(index)) as connection, connection:
            connection.execute(
                "INSERT INTO trello_files(sha256,attachment_id) VALUES(?,?)", (SHA, "conflicting")
            )
    original = ledger.read_bytes()
    result = VerifiedCommit(ledger, index).record(EVIDENCE, PROOF)
    assert result.state == "held"
    assert ledger.read_bytes() == original


@pytest.mark.parametrize("which", ["ledger", "index"])
def test_missing_existing_store_not_recreated(stores, which):
    ledger, index = stores
    missing = ledger if which == "ledger" else index
    missing.unlink()
    result = VerifiedCommit(ledger, index).record(EVIDENCE, PROOF)
    assert result.state == "held" and not missing.exists()


def test_pao_source_refused_operational_git_allowed(stores):
    ledger, index = stores
    (ledger.parent / ".git").mkdir()
    assert VerifiedCommit(ledger, index).record(EVIDENCE, PROOF).state == "recorded"
    (ledger.parent / "PROJECT_SCOPE.md").write_text("synthetic PAO root")
    (ledger.parent / "pao").mkdir()
    assert VerifiedCommit(ledger, index).record(EVIDENCE, PROOF).reason == "store_in_pao_source"


@pytest.mark.parametrize(
    "proof",
    [
        TrelloResult(TrelloState.UNCERTAIN, "unknown"),
        TrelloResult(TrelloState.VERIFIED, "wrong", attachment_id="other", sha256=SHA),
        TrelloResult(TrelloState.VERIFIED, "wrong", attachment_id="attachmentA", sha256="b" * 64),
    ],
)
def test_unverified_or_mismatched_proof_cannot_write(stores, proof):
    ledger, index = stores
    original = ledger.read_bytes()
    result = VerifiedCommit(ledger, index).record(EVIDENCE, proof)
    assert result.state == "held" and ledger.read_bytes() == original


def test_atomic_replace_failure_does_not_mutate_ledger_or_sqlite(stores, monkeypatch):
    ledger, index = stores
    original = ledger.read_bytes()

    def fail(*args):
        raise OSError("synthetic private path and data must not escape")

    monkeypatch.setattr(os, "replace", fail)
    result = VerifiedCommit(ledger, index).record(EVIDENCE, PROOF)
    assert result.state == "held" and "private" not in repr(result)
    assert ledger.read_bytes() == original
    with closing(sqlite3.connect(index)) as connection, connection:
        assert connection.execute("SELECT count(*) FROM trello_files").fetchone()[0] == 0
    assert not list(ledger.parent.glob(".pao-verified-*.tmp"))


def test_overlap_refused_with_release_after_writer_exit(stores):
    from pao.filebot_verified_commit import _lock

    ledger, index = stores
    lock = ledger.with_name(ledger.name + ".pao-verified.lock")
    with _lock(lock):
        result = VerifiedCommit(ledger, index).record(EVIDENCE, PROOF)
        assert result.state == "held" and result.reason == "store_writer_busy"
    assert VerifiedCommit(ledger, index).record(EVIDENCE, PROOF).state == "recorded"


def test_no_original_references_cannot_commit(stores):
    ledger, index = stores
    result = VerifiedCommit(ledger, index).record(replace(EVIDENCE, source_message_ids=()), PROOF)
    assert result.state == "held"


def test_unsupported_index_schema_no_new_table_or_ledger_mutation(stores):
    ledger, index = stores
    original = ledger.read_bytes()
    with closing(sqlite3.connect(index)) as connection, connection:
        connection.execute("DROP TABLE trello_files")
    result = VerifiedCommit(ledger, index).record(EVIDENCE, PROOF)
    assert result.state == "held" and ledger.read_bytes() == original
    with closing(sqlite3.connect(index)) as connection, connection:
        assert not connection.execute(
            "SELECT name FROM sqlite_master WHERE name='trello_files'"
        ).fetchall()


def test_duplicate_json_keys_are_not_silently_dropped(stores):
    ledger, index = stores
    ledger.write_text('{"bySha256": {}, "bySha256": {}, "observedRemoteAttachments": {}}')
    original = ledger.read_bytes()
    result = VerifiedCommit(ledger, index).record(EVIDENCE, PROOF)
    assert result.state == "held" and result.reason == "duplicate_ledger_key"
    assert ledger.read_bytes() == original


def test_reconcile_legacy_metadata_repairs_missing_index_without_ledger_rewrite(stores):
    ledger, index = stores
    commit = VerifiedCommit(ledger, index)
    assert commit.record(EVIDENCE, PROOF).state == "recorded"
    data = json.loads(ledger.read_text())
    old = data["bySha256"][SHA]
    old.update(
        supplier="Historical supplier",
        reference="Historical reference",
        status="uploaded",
        name="historical-original.pdf",
        unknownOriginal=["preserve"],
    )
    ledger.write_text(json.dumps(data), encoding="utf-8")
    original = ledger.read_bytes()
    with closing(sqlite3.connect(index)) as connection, connection:
        connection.execute("DELETE FROM trello_files WHERE sha256=?", (SHA,))
    assert commit.existing_card(SHA) == "cardA"
    result = commit.reconcile_existing(SHA, "cardA", PROOF)
    assert result.state == "replayed" and result.ledger_durable and result.index_mirrored
    assert ledger.read_bytes() == original
    with closing(sqlite3.connect(index)) as connection, connection:
        row = connection.execute(
            "SELECT supplier,reference,status,uploaded_sha256,representation "
            "FROM trello_files WHERE sha256=?",
            (SHA,),
        ).fetchone()
        assert row == ("Historical supplier", "Historical reference", "uploaded", SHA, None)
    assert commit.reconcile_existing(SHA, "cardA", PROOF).state == "replayed"
    assert ledger.read_bytes() == original


@pytest.mark.parametrize("kind", ["card", "attachment", "sha", "unverified"])
def test_reconcile_wrong_remote_or_identity_is_held(stores, kind):
    ledger, index = stores
    commit = VerifiedCommit(ledger, index)
    assert commit.record(EVIDENCE, PROOF).state == "recorded"
    original = ledger.read_bytes()
    proof, card = PROOF, "cardA"
    if kind == "card":
        card = "otherCard"
    elif kind == "attachment":
        proof = replace(PROOF, attachment_id="otherAttachment")
    elif kind == "sha":
        proof = replace(PROOF, sha256="b" * 64)
    else:
        proof = replace(PROOF, state=TrelloState.UNCERTAIN)
    assert commit.reconcile_existing(SHA, card, proof).state == "held"
    assert ledger.read_bytes() == original


def test_reconcile_conflicting_index_identity_held_but_old_metadata_preserved(stores):
    ledger, index = stores
    commit = VerifiedCommit(ledger, index)
    assert commit.record(EVIDENCE, PROOF).state == "recorded"
    original = ledger.read_bytes()
    with closing(sqlite3.connect(index)) as connection, connection:
        connection.execute("UPDATE trello_files SET supplier='Preserve historical supplier'")
    assert commit.reconcile_existing(SHA, "cardA", PROOF).state == "replayed"
    with closing(sqlite3.connect(index)) as connection, connection:
        assert connection.execute("SELECT supplier FROM trello_files").fetchone()[0] == (
            "Preserve historical supplier"
        )
        connection.execute("UPDATE trello_files SET attachment_id='conflictingAttachment'")
    assert commit.reconcile_existing(SHA, "cardA", PROOF).state == "held"
    assert ledger.read_bytes() == original


def test_existing_card_is_validated_hint_not_authority_or_metadata_guess(stores):
    ledger, index = stores
    commit = VerifiedCommit(ledger, index)
    assert commit.existing_card(SHA) is None
    assert commit.record(EVIDENCE, PROOF).state == "recorded"
    assert commit.existing_card(SHA) == "cardA"
    data = json.loads(ledger.read_text())
    del data["bySha256"][SHA]["supplier"]
    ledger.write_text(json.dumps(data), encoding="utf-8")
    assert (
        commit.reconcile_existing(SHA, "cardA", PROOF).reason
        == "legacy_metadata_missing_or_invalid"
    )
    data["bySha256"][SHA]["attachmentId"] = "../invalid"
    ledger.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="^legacy_lookup_unavailable$"):
        commit.existing_card(SHA)


@pytest.mark.parametrize("failure", ["missing", "malformed", "invalid_entry", "null_entry"])
def test_existing_card_lookup_failures_never_masquerade_as_new_source(stores, failure):
    ledger, index = stores
    commit = VerifiedCommit(ledger, index)
    assert commit.existing_card(SHA) is None
    if failure == "missing":
        ledger.unlink()
    elif failure == "malformed":
        ledger.write_text("synthetic invalid private ledger bytes")
    else:
        data = json.loads(ledger.read_text())
        data["bySha256"][SHA] = None if failure == "null_entry" else {"sha256": SHA}
        ledger.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="^legacy_lookup_unavailable$"):
        commit.existing_card(SHA)


def test_exact_legacy_identity_lookup_preserves_recorded_attachment(stores):
    ledger, index = stores
    commit = VerifiedCommit(ledger, index)
    assert commit.existing_identity(SHA) is None
    assert commit.record(EVIDENCE, PROOF).state == "recorded"
    data = json.loads(ledger.read_text())
    data["bySha256"][SHA]["attachmentId"] = "historicalSecondAttachment"
    ledger.write_text(json.dumps(data), encoding="utf-8")
    assert commit.existing_identity(SHA) == ("cardA", "historicalSecondAttachment")
    assert commit.existing_card(SHA) == "cardA"
    data["bySha256"][SHA]["attachmentId"] = "../invalid"
    ledger.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="^legacy_lookup_unavailable$"):
        commit.existing_identity(SHA)
    ledger.unlink()
    with pytest.raises(ValueError, match="^legacy_lookup_unavailable$"):
        commit.existing_identity(SHA)


# Deliberately synthetic Mongo-style IDs; never copy operational identities into tests.
WORKSPACE_ID = "1" * 24
CARD_ID = "2" * 24
ATTACHMENT_ID = "3" * 24
CARD_ARI = f"ari:cloud:trello::card/workspace/{WORKSPACE_ID}/{CARD_ID}"
ATTACHMENT_ARI = (
    f"ari:cloud:trello::attachment/card/workspace/{WORKSPACE_ID}/{CARD_ID}/{ATTACHMENT_ID}"
)


def legacy_identity_fixture(stores, card=CARD_ARI, attachment=ATTACHMENT_ARI):
    ledger, index = stores
    commit = VerifiedCommit(ledger, index)
    proof = replace(PROOF, attachment_id=ATTACHMENT_ID)
    evidence = replace(EVIDENCE, card_id=CARD_ID, attachment_id=ATTACHMENT_ID)
    assert commit.record(evidence, proof).state == "recorded"
    data = json.loads(ledger.read_text())
    data["bySha256"][SHA].update(
        cardId=card,
        attachmentId=attachment,
        status="uploaded",
        historicalUnknown={"preserve": [1, 2]},
    )
    ledger.write_text(json.dumps(data), encoding="utf-8")
    return commit, proof


@pytest.mark.parametrize(
    "card,attachment",
    [
        (CARD_ID, ATTACHMENT_ID),
        (CARD_ARI, ATTACHMENT_ID),
        (CARD_ID, ATTACHMENT_ARI),
        (CARD_ARI, ATTACHMENT_ARI),
    ],
)
def test_raw_and_exact_ari_pairs_return_api_ids_without_rewriting_history(stores, card, attachment):
    commit, _ = legacy_identity_fixture(stores, card, attachment)
    original = stores[0].read_bytes()
    assert commit.existing_identity(SHA) == (CARD_ID, ATTACHMENT_ID)
    assert commit.existing_card(SHA) == CARD_ID
    assert stores[0].read_bytes() == original


@pytest.mark.parametrize(
    "card,attachment",
    [
        (CARD_ARI.replace("::card/", "::attachment/"), ATTACHMENT_ARI),
        (CARD_ARI.replace("ari:cloud:", "ari:other:"), ATTACHMENT_ARI),
        (CARD_ARI + "/extra", ATTACHMENT_ARI),
        (CARD_ARI[:-1], ATTACHMENT_ARI),
        (CARD_ARI.replace(WORKSPACE_ID, "g" * 24), ATTACHMENT_ARI),
        (CARD_ARI, ATTACHMENT_ARI.replace("::attachment/", "::card/")),
        (CARD_ARI, ATTACHMENT_ARI.replace("ari:cloud:", "ari:other:")),
        (CARD_ARI, ATTACHMENT_ARI + "/extra"),
        (CARD_ARI, ATTACHMENT_ARI[:-1]),
        (CARD_ARI, ATTACHMENT_ARI.replace(WORKSPACE_ID, "4" * 24)),
        (CARD_ARI, ATTACHMENT_ARI.replace(CARD_ID, "5" * 24)),
        (CARD_ID, ATTACHMENT_ARI.replace(CARD_ID, "5" * 24)),
        (CARD_ARI, "ari:cloud:trello::attachment/card/workspace/"),
    ],
)
def test_malformed_or_parent_conflicting_ari_is_unavailable_not_absent(stores, card, attachment):
    commit, proof = legacy_identity_fixture(stores, card, attachment)
    original = stores[0].read_bytes()
    with pytest.raises(ValueError, match="^legacy_lookup_unavailable$"):
        commit.existing_identity(SHA)
    assert commit.reconcile_existing(SHA, CARD_ID, proof).state == "held"
    assert stores[0].read_bytes() == original


def test_ari_existing_record_repairs_missing_index_preserving_original_ids_and_metadata(stores):
    ledger, index = stores
    commit, proof = legacy_identity_fixture(stores)
    original = ledger.read_bytes()
    with closing(sqlite3.connect(index)) as connection, connection:
        connection.execute("DELETE FROM trello_files WHERE sha256=?", (SHA,))
    result = commit.reconcile_existing(SHA, CARD_ID, proof)
    assert result.state == "replayed" and result.ledger_durable and result.index_mirrored
    assert ledger.read_bytes() == original
    with closing(sqlite3.connect(index)) as connection, connection:
        row = connection.execute(
            "SELECT attachment_id,status,uploaded_sha256 FROM trello_files WHERE sha256=?", (SHA,)
        ).fetchone()
        assert row == (ATTACHMENT_ARI, "uploaded", SHA)
    assert commit.reconcile_existing(SHA, CARD_ID, proof).state == "replayed"
    assert ledger.read_bytes() == original


@pytest.mark.parametrize(
    "card,attachment,index_attachment",
    [
        (CARD_ARI, ATTACHMENT_ARI, ATTACHMENT_ID),
        (CARD_ARI, ATTACHMENT_ARI, ATTACHMENT_ARI),
        (CARD_ID, ATTACHMENT_ARI, ATTACHMENT_ID),
        (CARD_ID, ATTACHMENT_ARI, ATTACHMENT_ARI),
        (CARD_ID, ATTACHMENT_ID, ATTACHMENT_ARI),
    ],
)
def test_raw_or_equivalent_ari_index_identity_is_accepted_without_rewrite(
    stores,
    card,
    attachment,
    index_attachment,
):
    ledger, index = stores
    commit, proof = legacy_identity_fixture(stores, card, attachment)
    original = ledger.read_bytes()
    with closing(sqlite3.connect(index)) as connection, connection:
        connection.execute(
            "UPDATE trello_files SET attachment_id=?,supplier='Keep original index metadata'",
            (index_attachment,),
        )
        before = connection.execute("SELECT * FROM trello_files").fetchall()
    assert commit.reconcile_existing(SHA, CARD_ID, proof).state == "replayed"
    assert ledger.read_bytes() == original
    with closing(sqlite3.connect(index)) as connection, connection:
        assert connection.execute("SELECT * FROM trello_files").fetchall() == before


@pytest.mark.parametrize(
    "index_attachment",
    [
        ATTACHMENT_ARI.replace(WORKSPACE_ID, "4" * 24),
        ATTACHMENT_ARI.replace(CARD_ID, "5" * 24),
        ATTACHMENT_ARI.replace(ATTACHMENT_ID, "6" * 24),
        ATTACHMENT_ARI.replace("::attachment/", "::card/"),
    ],
)
def test_conflicting_index_ari_parent_or_workspace_is_held(stores, index_attachment):
    ledger, index = stores
    # Workspace is established by the legacy attachment even when its cardId is raw.
    commit, proof = legacy_identity_fixture(stores, CARD_ID, ATTACHMENT_ARI)
    original = ledger.read_bytes()
    with closing(sqlite3.connect(index)) as connection, connection:
        connection.execute("UPDATE trello_files SET attachment_id=?", (index_attachment,))
    assert commit.reconcile_existing(SHA, CARD_ID, proof).state == "held"
    assert ledger.read_bytes() == original


def test_reconciliation_requires_raw_current_remote_proof_even_with_ari_history(stores):
    commit, proof = legacy_identity_fixture(stores)
    assert commit.reconcile_existing(SHA, CARD_ARI, proof).state == "held"
    assert (
        commit.reconcile_existing(SHA, CARD_ID, replace(proof, attachment_id=ATTACHMENT_ARI)).state
        == "held"
    )
