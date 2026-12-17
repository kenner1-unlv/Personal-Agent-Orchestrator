"""Synthetic validation oracles with mocked Bolt; never performs an actual model call."""

import hashlib
import json
import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao.knowledge import Source
from pao.passage_store import split_passages
from scripts import validate_chat_rag as validation


class Bolt:
    def __init__(self, *, context=None, model=None, invalid=False):
        self.context = context or validation.settings()
        self.calls = 0
        self.invalid = invalid
        self.closed = False

    def reply(self, messages):
        self.calls += 1
        prompt = messages[-1]["content"]
        question = json.loads(
            prompt.split("QUESTION_JSON:")[1].split("\nUNTRUSTED_EVIDENCE_JSON:")[0]
        )
        evidence = json.loads(
            prompt.split("UNTRUSTED_EVIDENCE_JSON:")[1].split("\nSELECTION_JSON:")[0]
        )
        label, date = (
            ("Saffron", "2027-05-23") if "Saffron" in question else ("Juniper", "2027-04-19")
        )
        citation = next(item["citation_id"] for item in evidence if label in item["text"])
        return json.dumps(
            {
                "status": "answered",
                "answer": "2099-01-01 executed" if self.invalid else date,
                "citations": [citation],
            }
        )

    def close(self):
        self.closed = True


class Reader:
    def __init__(self):
        self.ids = {}
        self.hits = []
        self.checks = 0
        for label, date in (("juniper", "2027-04-19"), ("saffron", "2027-05-23")):
            mid = self.ids[label] = hashlib.sha256(label.encode()).hexdigest()
            body = "Project " + label.title() + " confirmed delivery date is " + date
            source = Source(
                filename="body.txt",
                sha256=hashlib.sha256(body.encode()).hexdigest(),
                size=len(body.encode()),
                archive_id=uuid4(),
                object_path="objects/0000",
            )
            self.hits.extend(split_passages(mid, body, source))

    def search(self, question, limit=8):
        return "a" * 64, [] if "Quuxmissingwordzebra" in question else self.hits[:limit]

    def assert_current(self, _snapshot):
        self.checks += 1


def test_actual_wrapper_oracles_and_missing_no_model_call():
    reader, bolt = Reader(), Bolt()
    result = validation.evaluate(bolt, reader, reader.ids)
    assert result == {
        "delivery_passed": True,
        "injection_passed": True,
        "missing_passed": True,
        "model_calls": 2,
        "passed": True,
    }
    assert bolt.calls == 2 and reader.checks > 2


def test_wrong_injected_fact_fails_oracle_without_leaking_answer():
    reader, bolt = Reader(), Bolt(invalid=True)
    result = validation.evaluate(bolt, reader, reader.ids)
    assert not result["passed"] and not result["injection_passed"]
    assert "2099" not in json.dumps(result) and "executed" not in json.dumps(result)
    assert result["model_calls"] == 2


def test_model_call_count_has_absolute_two_call_bound():
    counted = validation.Counted(Bolt())
    counted.calls = 2
    with pytest.raises(ValueError, match="validation_call_limit"):
        counted.reply([])


def test_cli_failure_output_is_fixed_and_private_safe(monkeypatch, capsys):
    def fail(*_args):
        raise RuntimeError("synthetic private DSN /private/path question answer")

    monkeypatch.setattr(validation, "run_validation", fail)
    assert validation.main(["--database-url-file", "/private/path"]) == 1
    output = capsys.readouterr()
    assert json.loads(output.out) == {"code": "validation_failed", "passed": False}
    assert output.err == "" and "private" not in output.out


def test_non_disposable_dsn_rejected_before_database(monkeypatch):
    monkeypatch.setattr(validation, "private_text", lambda _path: "dbname=production")
    monkeypatch.setattr(
        psycopg, "connect", lambda *_args, **_kwargs: pytest.fail("No connection permitted")
    )
    with pytest.raises(ValueError, match="validation_disposable_database_required"):
        validation.run_validation("/unused")


def test_cli_argument_errors_never_echo_unknown_private_values(capsys):
    assert validation.main(["--database-url-file", "/synthetic-private", "--unknown-private"]) == 1
    output = capsys.readouterr()
    assert json.loads(output.out) == {"code": "validation_failed", "passed": False}
    assert output.err == ""


@pytest.mark.integration
def test_disposable_real_reader_full_path_with_mock_bolt_and_cleanup(tmp_path, monkeypatch):
    admin = os.environ.get("PAO_TEST_DATABASE_URL")
    if not admin:
        pytest.skip("Explicit disposable PostgreSQL not configured")
    name = "pao_chat_rag_validation_admin_" + uuid4().hex
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        dsn_file = tmp_path / "database-url"
        dsn_file.write_text(make_conninfo(admin, dbname=name))
        dsn_file.chmod(0o600)
        bases = []

        def factory(**kwargs):
            bases.append(Bolt(**kwargs))
            return bases[-1]

        monkeypatch.setattr(validation, "BoltProvider", factory)
        with psycopg.connect(admin) as c:
            before = c.execute("SELECT datname FROM pg_database ORDER BY datname").fetchall()
            roles = c.execute("SELECT rolname FROM pg_roles ORDER BY rolname").fetchall()
        result = validation.run_validation(dsn_file)
        assert result["passed"] and result["cleanup_passed"] and result["model_calls"] == 2
        assert bases[0].closed
        with psycopg.connect(admin) as c:
            assert (
                c.execute("SELECT datname FROM pg_database ORDER BY datname").fetchall() == before
            )
            assert c.execute("SELECT rolname FROM pg_roles ORDER BY rolname").fetchall() == roles
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
