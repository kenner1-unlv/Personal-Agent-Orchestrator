"""Synthetic private-filesystem selection; no real mail, model or outbound transport."""

import hashlib
import json
import os
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao import email_extract as ee
from pao.cleanup_snapshot import make_manifest
from pao.corpus import CorpusFile, CorpusInventory
from pao.evidence_cleanup import derive_email
from pao.intake_store import CHECKSUM as INTAKE_CHECKSUM
from pao.intake_store import SQL as INTAKE_SQL
from pao.knowledge import Source
from pao.passage_store import PassageStore
from pao.rag_process import process_latest
from pao.rag_views import ViewStore
from pao.schema import connect


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class Mail:
    def __init__(self, root):
        self.cache, self.archive = root / "cache", root / "archive"
        self.cache.mkdir(mode=0o700)
        self.archive.mkdir(mode=0o700)
        (self.cache / "records").mkdir(mode=0o700)
        self.scope = uuid4()
        self.groups, self.records, self.paths = {}, {}, {}
        self.checks = []

    def add(
        self,
        label,
        received,
        *,
        sender="Riley Example <riley@example.test>",
        body="Synthetic quoted text.",
        subject="Synthetic subject",
        metadata=None,
        attachments=None,
    ):
        mid = sha(label.encode())
        marker = {
            "schemaVersion": 1,
            "id": mid,
            "sender": sender,
            "receivedUtc": received,
            "subject": subject,
            "attachments": [],
        }
        marker.update(metadata or {})
        for filename, data in (attachments or {}).items():
            marker["attachments"].append(
                {"file": "attachment-" + filename, "originalName": filename, "sha256": sha(data)}
            )
        values = {
            **{"attachment-" + k: v for k, v in (attachments or {}).items()},
            "body.txt": body.encode(),
            "complete.json": json.dumps(marker).encode(),
            "message.msg": b"synthetic container " + label.encode(),
        }
        sources = []
        for name, raw in values.items():
            archive_id = uuid4()
            directory = self.archive / str(archive_id) / "files" / "objects"
            directory.mkdir(parents=True, mode=0o700)
            path = directory / "0000"
            path.write_bytes(raw)
            path.chmod(0o600)
            self.paths[(mid, name)] = path
            sources.append(
                Source(
                    filename=name,
                    sha256=sha(raw),
                    size=len(raw),
                    archive_id=archive_id,
                    object_path="objects/0000",
                )
            )
        self.groups[mid] = tuple(sources)
        canonical = derive_email(mid, body)
        record = {
            "message_id": mid,
            "canonical": canonical.model_dump(mode="json"),
            "sources": [s.model_dump(mode="json") for s in sources],
            "completion_metadata": marker,
        }
        raw = json.dumps(record).encode()
        digest = sha(raw)
        path = self.cache / "records" / (digest + ".json")
        path.write_bytes(raw)
        path.chmod(0o600)
        self.records[mid] = digest
        return mid

    def manifest(self):
        files, catalog = [], {}
        for mid, sources in self.groups.items():
            for source in sources:
                item = CorpusFile(
                    message_id=mid,
                    name=source.filename,
                    sha256=source.sha256,
                    size=source.size,
                    mtime_ns=1,
                )
                files.append(item)
                catalog[item.relative] = source.model_dump(mode="json")
        inventory = CorpusInventory(
            source_root="C:/synthetic/export",
            incomplete_messages=0,
            files=tuple(sorted(files, key=lambda f: f.relative)),
        )
        return make_manifest(
            sha(inventory.model_dump_json().encode()), inventory.model_dump(mode="json"), catalog
        )

    def select(self, **kwargs):
        return ee.select_latest_email(
            "unused-synthetic",
            self.scope,
            self.cache,
            self.archive,
            sender_query=kwargs.pop("sender_query", "Riley"),
            **kwargs,
        )


@pytest.fixture
def mail(tmp_path, monkeypatch):
    value = Mail(tmp_path)
    monkeypatch.setattr(ee, "_capture", lambda *_args, **_kw: (value.manifest(), value.records))
    monkeypatch.setattr(ee, "assert_current_snapshot", lambda *args: value.checks.append(args))
    return value


def test_received_chronology_not_iteration_order_and_exact_citation(mail):
    old = mail.add("old", "2027-01-01T20:00:00Z", body="Old message")
    newest = mail.add("new", "2027-01-02T12:00:00+03:00", body="Latest actual body")
    mail.add("middle", "2027-01-02T08:30:00Z", body="Middle message")
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in mail.paths.values()}
    result = mail.select()
    assert result.status == "selected" and result.citation_verified
    assert "Latest actual body" in result.message_text and newest in result.message_text
    assert old not in result.message_text
    container = next(s for s in mail.groups[newest] if s.filename == "message.msg")
    assert (
        container.sha256 in result.message_text
        and "2027-01-02T09:00:00+00:00" in result.message_text
    )
    assert len(mail.checks) == 2
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in mail.paths.values()}
    assert result.safe_summary() == {
        "status": "selected",
        "citation_verified": True,
        "truncated": False,
    }
    assert "Latest actual body" not in repr(result)


def test_sender_only_not_body_recipient_or_subject(mail):
    mail.add(
        "other",
        "2027-01-02T12:00:00Z",
        sender="Other <other@example.test>",
        body="Riley says hello",
        subject="Riley",
        metadata={"to": "Riley <riley@example.test>"},
    )
    assert mail.select().status == "missing"


def test_name_collision_is_ambiguous_but_exact_address_disambiguates(mail):
    mail.add("one", "2027-01-01T12:00:00Z")
    chosen = mail.add("two", "2027-01-02T12:00:00Z", sender="Riley Else <else@example.test>")
    assert mail.select().status == "ambiguous_sender"
    result = mail.select(sender_query="ELSE@example.test")
    assert result.status == "selected" and chosen in result.message_text


def test_latest_tie_is_not_guessed(mail):
    mail.add("one", "2027-01-01T12:00:00Z")
    mail.add("two", "2027-01-01T13:00:00+01:00")
    assert mail.select().status == "ambiguous_latest"
    mail.add("three", "2027-01-02T12:00:00Z")
    assert mail.select().status == "selected"


@pytest.mark.parametrize(
    "date", ["", "yesterday", "2027-01-01T12:00:00", "2027-13-01T12:00:00Z", None]
)
def test_any_matched_invalid_date_blocks_old_selection(mail, date):
    mail.add("valid", "2027-01-01T12:00:00Z")
    mail.add("invalid", date)
    with pytest.raises(ee.EmailExtractError, match="email_received_time_invalid"):
        mail.select()


def test_unresolvable_matching_sender_cannot_be_guessed(mail):
    mail.add("unresolved", "2027-01-01T12:00:00Z", sender="Riley Example")
    assert mail.select().status == "ambiguous_sender"


def test_selected_source_container_corruption_blocks_return(mail):
    mid = mail.add("one", "2027-01-01T12:00:00Z")
    mail.paths[(mid, "message.msg")].write_bytes(b"corruption")
    with pytest.raises(ValueError, match="cleanup_trial_archive_mismatch"):
        mail.select()


def test_nonselected_marker_corruption_blocks_silent_skip(mail):
    mail.add("one", "2027-01-01T12:00:00Z")
    mid = mail.add("other", "2027-01-02T12:00:00Z", sender="Other <other@example.test>")
    mail.paths[(mid, "complete.json")].write_bytes(b"corruption")
    with pytest.raises(ValueError, match="cleanup_trial_archive_mismatch"):
        mail.select()


def test_cached_record_hash_corruption_fails(mail):
    mid = mail.add("one", "2027-01-01T12:00:00Z")
    (mail.cache / "records" / (mail.records[mid] + ".json")).write_bytes(b"{}")
    with pytest.raises(ValueError, match="rag_record_missing"):
        mail.select()


def test_input_limit_fails_before_selecting_old_match(mail):
    mail.add("one", "2027-01-01T12:00:00Z")
    with pytest.raises(ee.EmailExtractError, match="email_input_limit"):
        mail.select(max_input_bytes=1)


def test_bounded_plain_text_utf16_transport_and_explicit_truncation(mail):
    mail.add("one", "2027-01-01T12:00:00Z", body="😀" * 3000, subject="😀" * 1000)
    result = mail.select()
    assert result.truncated and "Excerpt (truncated)" in result.message_text
    assert len(result.message_text.encode("utf-16-le")) // 2 <= 3500
    assert "[subject truncated]" in result.message_text


def test_stale_recheck_never_returns_selected(mail, monkeypatch):
    mail.add("one", "2027-01-01T12:00:00Z")

    def stale(*_args):
        raise ee.EmailExtractError("email_snapshot_stale")

    monkeypatch.setattr(ee, "assert_current_snapshot", stale)
    with pytest.raises(ee.EmailExtractError, match="email_snapshot_stale"):
        mail.select()


@pytest.mark.parametrize(
    "query",
    [
        "",
        ".*",
        "Riley|Other",
        "riley\n",
        "x" * 257,
        "not an @ address",
        "groß@example.test",
        "Kelvin@example.test",
    ],
)
def test_invalid_query_is_fixed_safe_error(mail, query):
    with pytest.raises(ee.EmailExtractError, match="^email_sender_query_invalid$"):
        mail.select(sender_query=query)


def test_current_snapshot_sql_is_read_only_without_locks(monkeypatch):
    scope, snapshot = uuid4(), "a" * 64
    statements = []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, statement, parameters=None):
            statements.append(statement)
            return SimpleNamespace(fetchone=lambda: (snapshot, snapshot, scope, "ready"))

    monkeypatch.setattr(ee, "connect", lambda _dsn: Connection())
    ee.assert_current_snapshot("unused", scope, snapshot)
    assert statements[0] == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
    assert not any("FOR SHARE" in s or "FOR UPDATE" in s for s in statements)


def test_exact_address_in_multi_sender_metadata_cannot_disappear(mail):
    mail.add("valid", "2027-01-01T12:00:00Z")
    mail.add(
        "ambiguous",
        "2027-01-02T12:00:00Z",
        sender="Riley <riley@example.test>, Other <other@example.test>",
    )
    assert mail.select(sender_query="riley@example.test").status == "ambiguous_sender"


def test_exact_address_ignores_other_senders_address_like_display_name(mail):
    correct = mail.add(
        "actual-target",
        "2027-01-01T12:00:00Z",
        sender="Target <target@example.test>",
        body="Actual target email",
    )
    decoy = mail.add(
        "display-decoy",
        "2027-01-02T12:00:00Z",
        sender='"target@example.test" <other@example.test>',
        body="Different sender email",
    )
    result = mail.select(sender_query="target@example.test")
    assert result.status == "selected"
    assert correct in result.message_text and decoy not in result.message_text
    assert "Actual target email" in result.message_text
    assert "Different sender email" not in result.message_text


@pytest.fixture
def database():
    admin = os.environ.get("PAO_TEST_DATABASE_URL")
    if not admin:
        pytest.skip("Explicit disposable PostgreSQL not configured")
    name, role = "pao_extract_" + uuid4().hex, "pao_reader_" + uuid4().hex
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        c.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD 'synthetic-reader-only'").format(
                sql.Identifier(role)
            )
        )
    dsn = make_conninfo(admin, dbname=name)
    try:
        yield dsn, make_conninfo(dsn, user=role, password="synthetic-reader-only"), role
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
            c.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


@pytest.mark.integration
def test_real_select_only_role_process_latest_current_exact_membership_and_stale(
    database, tmp_path
):
    dsn, reader, role = database
    value = Mail(tmp_path)
    value.add("old", "2027-01-01T12:00:00Z")
    newest = value.add("latest", "2027-01-02T12:00:00Z", body="Latest synthetic email")
    manifest = value.manifest()
    catalog = {
        m.message_id + "/" + s.filename: s.model_dump(mode="json")
        for m in manifest.messages
        for s in m.sources
    }
    scope_sha = "a" * 64
    with connect(dsn) as c:
        c.execute(INTAKE_SQL)
        c.execute("INSERT INTO pao_intake.migrations VALUES(1,%s)", (INTAKE_CHECKSUM,))
        c.execute(
            "INSERT INTO pao_intake.folders VALUES(%s,%s,%s)",
            (value.scope, scope_sha, manifest.inventory_sha256),
        )
        c.execute(
            "INSERT INTO pao_intake.snapshots VALUES(%s,%s,%s::jsonb,%s::jsonb)",
            (
                manifest.inventory_sha256,
                value.scope,
                manifest.inventory.model_dump_json(),
                json.dumps(catalog),
            ),
        )
    passages, views = PassageStore(dsn), ViewStore(dsn)
    passages.initialize()
    views.initialize()
    grant = SimpleNamespace(grant_id=value.scope, scope_sha256=lambda: scope_sha)
    store = SimpleNamespace(dsn=dsn, archive=value.archive, grant=lambda: grant)
    assert process_latest(store, views, passages, value.cache)["state"] == "current"
    with connect(dsn) as c:
        for namespace in ("pao_intake", "pao_rag", "pao_passages"):
            c.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                    sql.Identifier(namespace), sql.Identifier(role)
                )
            )
            c.execute(
                sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
                    sql.Identifier(namespace), sql.Identifier(role)
                )
            )
    result = ee.select_latest_email(
        reader, value.scope, value.cache, value.archive, sender_query="Riley"
    )
    assert result.status == "selected" and newest in result.message_text
    ee.assert_current_snapshot(reader, value.scope, manifest.inventory_sha256)
    with connect(dsn) as c:
        c.execute("DELETE FROM pao_rag.members WHERE message_id=%s", (newest,))
    with pytest.raises(ee.EmailExtractError, match="email_rag_incomplete"):
        ee.select_latest_email(
            reader, value.scope, value.cache, value.archive, sender_query="Riley"
        )
    with connect(dsn) as c:
        changed = manifest.inventory.model_copy(update={"incomplete_messages": 1})
        changed_sha = sha(changed.model_dump_json().encode())
        c.execute(
            "INSERT INTO pao_intake.snapshots VALUES(%s,%s,%s::jsonb,%s::jsonb)",
            (changed_sha, value.scope, changed.model_dump_json(), json.dumps(catalog)),
        )
        c.execute("UPDATE pao_intake.folders SET snapshot_sha256=%s", (changed_sha,))
    with pytest.raises(ee.EmailExtractError, match="email_snapshot_stale"):
        ee.assert_current_snapshot(reader, value.scope, manifest.inventory_sha256)
