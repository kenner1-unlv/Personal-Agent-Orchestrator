"""Metadata-only, freshness-gated RAG views over immutable v1 passage components.

No passage body/vector copying, files, models, permissions or old-index writes. Canonical
record files stay private outside PostgreSQL; the caller verifies their admitted SHA first.
"""

import hashlib
import json
import math
import re
import time
from contextlib import contextmanager
from uuid import UUID

from pao.attachment_evidence import SourceLink
from pao.corpus import CorpusInventory
from pao.intake_store import verify_intake_schema
from pao.knowledge import Source
from pao.passage_store import (
    MAX_BODY_BYTES,
    MAX_MESSAGE_PASSAGES,
    STOPWORDS,
    passage_id,
    verify_passage_schema,
)
from pao.schema import SCHEMA_LOCK, connect

VERSION = "rag-view-v1"
MAX_MESSAGES = 50000
MAX_COMPONENTS = 64
MAX_VIEW_PASSAGES = 200000
SQL = """
CREATE SCHEMA pao_rag;
REVOKE ALL ON SCHEMA pao_rag FROM PUBLIC;
CREATE TABLE pao_rag.migrations(version integer PRIMARY KEY,checksum text NOT NULL);
CREATE TABLE pao_rag.scopes(scope_id uuid PRIMARY KEY,ready_view_id text);
CREATE TABLE pao_rag.views(
 view_id text PRIMARY KEY,scope_id uuid NOT NULL REFERENCES pao_rag.scopes(scope_id),
 snapshot_sha256 text NOT NULL,expected_count integer NOT NULL,expected_sha256 text NOT NULL,
 state text NOT NULL CHECK(state IN ('building','ready'))
);
ALTER TABLE pao_rag.scopes ADD FOREIGN KEY(ready_view_id) REFERENCES pao_rag.views(view_id);
CREATE TABLE pao_rag.records(
 record_sha text PRIMARY KEY,message_id text NOT NULL,source_fp text NOT NULL,
 body_source jsonb NOT NULL,fingerprint text NOT NULL
);
CREATE TABLE pao_rag.members(
 view_id text NOT NULL REFERENCES pao_rag.views(view_id),message_id text NOT NULL,source_fp text NOT NULL,
 record_sha text REFERENCES pao_rag.records(record_sha),component_candidate_id text,
 PRIMARY KEY(view_id,message_id),
 FOREIGN KEY(component_candidate_id,message_id) REFERENCES pao_passages.messages(candidate_id,message_id)
);
CREATE TABLE pao_rag.documents(document_id text PRIMARY KEY,size bigint NOT NULL);
CREATE TABLE pao_rag.record_attachments(
 record_sha text NOT NULL REFERENCES pao_rag.records(record_sha),ordinal integer NOT NULL,
 document_id text NOT NULL REFERENCES pao_rag.documents(document_id),link jsonb NOT NULL,
 PRIMARY KEY(record_sha,ordinal)
);
"""
CHECKSUM = hashlib.sha256(SQL.encode()).hexdigest()
TABLES = frozenset(
    "pao_rag." + name
    for name in (
        "migrations",
        "scopes",
        "views",
        "records",
        "members",
        "documents",
        "record_attachments",
    )
)


class RagError(ValueError):
    """Fixed safe diagnostic, never document text, paths, credentials or raw row values."""


class RagConflict(RagError):
    """Immutable record/view/member already binds different evidence."""


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise RagError("rag_digest_invalid")
    return value


def _scope(value):
    try:
        return value if isinstance(value, UUID) else UUID(value)
    except (ValueError, TypeError, AttributeError):
        raise RagError("rag_scope_invalid") from None


def _json(value):
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def view_identity(scope_id, snapshot_sha):
    return hashlib.sha256(
        _json([VERSION, str(_scope(scope_id)), _sha(snapshot_sha)]).encode()
    ).hexdigest()


def _body(value):
    try:
        raw = value.model_dump_json(warnings="error") if isinstance(value, Source) else _json(value)
        result = Source.model_validate_json(raw)
    except (ValueError, TypeError):
        raise RagError("rag_source_invalid") from None
    if result.filename != "body.txt" or result.size > MAX_BODY_BYTES:
        raise RagError("rag_source_invalid")
    return result.model_dump(mode="json")


def _links(message_id, attachments):
    if not isinstance(attachments, (list, tuple)) or len(attachments) > 1024:
        raise RagError("rag_attachments_invalid")
    result = []
    try:
        for item in attachments:
            raw = (
                item.model_dump_json(warnings="error")
                if isinstance(item, SourceLink)
                else _json(item)
            )
            link = SourceLink.model_validate_json(raw)
            if link.message_id != message_id:
                raise RagError("rag_attachment_parent_mismatch")
            result.append(link.model_dump(mode="json"))
    except (TypeError, ValueError):
        raise RagError("rag_attachments_invalid") from None
    if len({value["ordinal"] for value in result}) != len(result):
        raise RagError("rag_attachment_duplicate")
    return sorted(result, key=lambda value: value["ordinal"])


def _record_fp(message_id, source_fp, body_source, attachments):
    return hashlib.sha256(
        _json([message_id, source_fp, body_source, attachments]).encode()
    ).hexdigest()


def source_fingerprint(sources):
    """Exact FULL-Source metadata hash shared with the accepted-snapshot processor."""
    if not isinstance(sources, (list, tuple)) or not 3 <= len(sources) <= 1024:
        raise RagError("rag_sources_invalid")
    normalized = []
    try:
        for value in sources:
            raw = (
                value.model_dump_json(warnings="error")
                if isinstance(value, Source)
                else _json(value)
            )
            normalized.append(Source.model_validate_json(raw).model_dump(mode="json"))
    except (ValueError, TypeError):
        raise RagError("rag_sources_invalid") from None
    names = [value["filename"].casefold() for value in normalized]
    if len(set(names)) != len(names) or not {"message.msg", "body.txt", "complete.json"} <= set(
        names
    ):
        raise RagError("rag_sources_invalid")
    normalized.sort(key=lambda value: value["filename"])
    return hashlib.sha256(_json(normalized).encode()).hexdigest()


def verify_rag_schema(c):
    if c.execute("SELECT to_regclass('pao_rag.migrations')").fetchone()[0] is None:
        raise RagError("rag_schema_uninitialized")
    if c.execute("SELECT version,checksum FROM pao_rag.migrations ORDER BY version").fetchall() != [
        (1, CHECKSUM)
    ]:
        raise RagError("rag_schema_incompatible")
    columns = {
        "migrations": [("version", "integer", "NO"), ("checksum", "text", "NO")],
        "scopes": [("scope_id", "uuid", "NO"), ("ready_view_id", "text", "YES")],
        "views": [
            ("view_id", "text", "NO"),
            ("scope_id", "uuid", "NO"),
            ("snapshot_sha256", "text", "NO"),
            ("expected_count", "integer", "NO"),
            ("expected_sha256", "text", "NO"),
            ("state", "text", "NO"),
        ],
        "records": [
            ("record_sha", "text", "NO"),
            ("message_id", "text", "NO"),
            ("source_fp", "text", "NO"),
            ("body_source", "jsonb", "NO"),
            ("fingerprint", "text", "NO"),
        ],
        "members": [
            ("view_id", "text", "NO"),
            ("message_id", "text", "NO"),
            ("source_fp", "text", "NO"),
            ("record_sha", "text", "YES"),
            ("component_candidate_id", "text", "YES"),
        ],
        "documents": [("document_id", "text", "NO"), ("size", "bigint", "NO")],
        "record_attachments": [
            ("record_sha", "text", "NO"),
            ("ordinal", "integer", "NO"),
            ("document_id", "text", "NO"),
            ("link", "jsonb", "NO"),
        ],
    }
    primary = {
        "migrations": "version",
        "scopes": "scope_id",
        "views": "view_id",
        "records": "record_sha",
        "members": "view_id, message_id",
        "documents": "document_id",
        "record_attachments": "record_sha, ordinal",
    }
    foreign = {
        "scopes": {"FOREIGN KEY (ready_view_id) REFERENCES pao_rag.views(view_id)"},
        "views": {"FOREIGN KEY (scope_id) REFERENCES pao_rag.scopes(scope_id)"},
        "members": {
            "FOREIGN KEY (view_id) REFERENCES pao_rag.views(view_id)",
            "FOREIGN KEY (record_sha) REFERENCES pao_rag.records(record_sha)",
            "FOREIGN KEY (component_candidate_id, message_id) REFERENCES pao_passages.messages(candidate_id, message_id)",
        },
        "record_attachments": {
            "FOREIGN KEY (record_sha) REFERENCES pao_rag.records(record_sha)",
            "FOREIGN KEY (document_id) REFERENCES pao_rag.documents(document_id)",
        },
    }
    for table, expected in columns.items():
        actual = c.execute(
            "SELECT column_name,data_type,is_nullable FROM information_schema.columns WHERE table_schema='pao_rag' AND table_name=%s ORDER BY ordinal_position",
            (table,),
        ).fetchall()
        wanted = {("p", "PRIMARY KEY (" + primary[table] + ")", True)} | {
            ("f", value, True) for value in foreign.get(table, set())
        }
        if table == "views":
            wanted.add(
                ("c", "CHECK ((state = ANY (ARRAY['building'::text, 'ready'::text])))", True)
            )
        actual_constraints = set(
            c.execute(
                "SELECT contype,pg_get_constraintdef(oid),convalidated FROM pg_constraint WHERE conrelid=to_regclass(%s)",
                ("pao_rag." + table,),
            ).fetchall()
        )
        if actual != expected or actual_constraints != wanted:
            raise RagError("rag_schema_incompatible")


class ViewStore:
    def __init__(self, dsn):
        self.dsn = dsn

    @contextmanager
    def connection(self):
        with connect(self.dsn) as c:
            c.execute("SET LOCAL statement_timeout='30s'")
            c.execute("SET LOCAL lock_timeout='5s'")
            c.execute("SELECT pg_advisory_xact_lock_shared(%s)", (SCHEMA_LOCK,))
            verify_rag_schema(c)
            verify_passage_schema(c)
            yield c

    def initialize(self):
        with connect(self.dsn) as c:
            c.execute("SET LOCAL statement_timeout='30s'")
            c.execute("SET LOCAL lock_timeout='5s'")
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            verify_passage_schema(c)
            if not c.execute(
                "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='pao_rag')"
            ).fetchone()[0]:
                c.execute(SQL)
                c.execute("INSERT INTO pao_rag.migrations VALUES(1,%s)", (CHECKSUM,))
            verify_rag_schema(c)

    def _fresh(self, c, scope_id, expected, *, with_sources=False):
        verify_intake_schema(c)
        row = c.execute(
            "SELECT f.snapshot_sha256,s.inventory,s.sources FROM pao_intake.folders f JOIN pao_intake.snapshots s "
            "ON s.grant_id=f.grant_id AND s.sha256=f.snapshot_sha256 WHERE f.grant_id=%s FOR SHARE OF f,s",
            (scope_id,),
        ).fetchone()
        if row is None:
            raise RagError("rag_scope_unavailable")
        if row[0] != expected:
            raise RagError("rag_snapshot_stale")
        try:
            inventory = CorpusInventory.model_validate_json(_json(row[1]))
        except (ValueError, TypeError):
            raise RagError("rag_snapshot_corrupt") from None
        if hashlib.sha256(
            inventory.model_dump_json().encode()
        ).hexdigest() != expected or not isinstance(row[2], dict):
            raise RagError("rag_snapshot_corrupt")
        catalog = row[2]
        files = {item.relative: item for item in inventory.files}
        if set(catalog) != set(files):
            raise RagError("rag_snapshot_corrupt")
        messages = {}
        for relative, item in files.items():
            try:
                pointer = Source.model_validate_json(_json(catalog[relative]))
            except (ValueError, TypeError):
                raise RagError("rag_snapshot_corrupt") from None
            if (pointer.filename, pointer.sha256, pointer.size) != (
                item.name,
                item.sha256,
                item.size,
            ):
                raise RagError("rag_snapshot_corrupt")
            messages.setdefault(item.message_id, []).append(pointer)
        if len(messages) > MAX_MESSAGES:
            raise RagError("rag_expected_invalid")
        fingerprints = {
            message: source_fingerprint(sources) for message, sources in messages.items()
        }
        if with_sources:
            return fingerprints, {
                message: {s.filename: s.model_dump(mode="json") for s in sources}
                for message, sources in messages.items()
            }
        return fingerprints

    def _view(self, c, view_id, *, shared=False):
        row = c.execute(
            "SELECT scope_id,snapshot_sha256,expected_count,expected_sha256,state FROM pao_rag.views WHERE view_id=%s"
            + (" FOR SHARE" if shared else " FOR UPDATE"),
            (view_id,),
        ).fetchone()
        if row is None:
            raise RagError("rag_view_unknown")
        return row

    def start_view(self, scope_id, snapshot_sha, expected):
        scope_id = _scope(scope_id)
        snapshot_sha = _sha(snapshot_sha)
        if not isinstance(expected, dict) or len(expected) > MAX_MESSAGES:
            raise RagError("rag_expected_invalid")
        expected = {_sha(key): _sha(value) for key, value in expected.items()}
        fingerprint = hashlib.sha256(_json(sorted(expected.items())).encode()).hexdigest()
        identity = view_identity(scope_id, snapshot_sha)
        with self.connection() as c:
            admitted = self._fresh(c, scope_id, snapshot_sha)
            if admitted != expected:
                raise RagError("rag_expected_mismatch")
            c.execute(
                "INSERT INTO pao_rag.scopes(scope_id) VALUES(%s) ON CONFLICT DO NOTHING",
                (scope_id,),
            )
            prior = c.execute(
                "SELECT ready_view_id FROM pao_rag.scopes WHERE scope_id=%s FOR UPDATE", (scope_id,)
            ).fetchone()[0]
            inserted = c.execute(
                "INSERT INTO pao_rag.views VALUES(%s,%s,%s,%s,%s,'building') ON CONFLICT DO NOTHING RETURNING view_id",
                (identity, scope_id, snapshot_sha, len(expected), fingerprint),
            ).fetchone()
            row = self._view(c, identity)
            if row[:4] != (scope_id, snapshot_sha, len(expected), fingerprint):
                raise RagConflict("rag_view_conflict")
            if inserted:
                with c.cursor() as cursor:
                    cursor.executemany(
                        "INSERT INTO pao_rag.members(view_id,message_id,source_fp) VALUES(%s,%s,%s)",
                        [(identity, key, value) for key, value in sorted(expected.items())],
                    )
                if prior:
                    c.execute(
                        "UPDATE pao_rag.members target SET record_sha=old.record_sha,component_candidate_id=old.component_candidate_id "
                        "FROM pao_rag.members old JOIN pao_rag.views v ON v.view_id=old.view_id "
                        "WHERE target.view_id=%s AND old.view_id=%s AND v.scope_id=%s AND v.state='ready' "
                        "AND target.message_id=old.message_id AND target.source_fp=old.source_fp",
                        (identity, prior, scope_id),
                    )
            pending = [
                value[0]
                for value in c.execute(
                    "SELECT message_id FROM pao_rag.members WHERE view_id=%s AND (record_sha IS NULL OR component_candidate_id IS NULL) ORDER BY message_id",
                    (identity,),
                ).fetchall()
            ]
        return {
            "view_id": identity,
            "state": row[4],
            "expected_messages": len(expected),
            "reused_members": len(expected) - len(pending),
            "pending_message_ids": pending,
        }

    def pending_members(self, view_id):
        view_id = _sha(view_id)
        with self.connection() as c:
            self._view(c, view_id, shared=True)
            return tuple(
                row[0]
                for row in c.execute(
                    "SELECT message_id FROM pao_rag.members WHERE view_id=%s AND (record_sha IS NULL OR component_candidate_id IS NULL) ORDER BY message_id",
                    (view_id,),
                ).fetchall()
            )

    def component_candidates(self, view_id):
        view_id = _sha(view_id)
        with self.connection() as c:
            self._view(c, view_id, shared=True)
            values = tuple(
                row[0]
                for row in c.execute(
                    "SELECT DISTINCT component_candidate_id FROM pao_rag.members WHERE view_id=%s AND component_candidate_id IS NOT NULL ORDER BY component_candidate_id LIMIT 65",
                    (view_id,),
                ).fetchall()
            )
            if len(values) > MAX_COMPONENTS:
                raise RagError("rag_component_limit")
            return values

    def register_record(self, record_sha, msgid, source_fp, body_source, attachments):
        record_sha, msgid, source_fp = map(_sha, (record_sha, msgid, source_fp))
        body = _body(body_source)
        links = _links(msgid, attachments)
        fingerprint = _record_fp(msgid, source_fp, body, links)
        with self.connection() as c:
            row = c.execute(
                "INSERT INTO pao_rag.records VALUES(%s,%s,%s,%s::jsonb,%s) ON CONFLICT DO NOTHING RETURNING fingerprint",
                (record_sha, msgid, source_fp, _json(body), fingerprint),
            ).fetchone()
            if row is None:
                row = c.execute(
                    "SELECT fingerprint FROM pao_rag.records WHERE record_sha=%s", (record_sha,)
                ).fetchone()
                if row[0] != fingerprint:
                    raise RagConflict("rag_record_conflict")
            else:
                for link in links:
                    doc = link["source"]
                    c.execute(
                        "INSERT INTO pao_rag.documents VALUES(%s,%s) ON CONFLICT DO NOTHING",
                        (doc["sha256"], doc["size"]),
                    )
                    if (
                        c.execute(
                            "SELECT size FROM pao_rag.documents WHERE document_id=%s",
                            (doc["sha256"],),
                        ).fetchone()[0]
                        != doc["size"]
                    ):
                        raise RagConflict("rag_document_conflict")
                    c.execute(
                        "INSERT INTO pao_rag.record_attachments VALUES(%s,%s,%s,%s::jsonb)",
                        (record_sha, link["ordinal"], doc["sha256"], _json(link)),
                    )
        return {
            "record_sha": record_sha,
            "message_id": msgid,
            "source_fp": source_fp,
            "attachment_links": len(links),
        }

    def _record(self, c, record_sha):
        row = c.execute(
            "SELECT message_id,source_fp,body_source,fingerprint FROM pao_rag.records WHERE record_sha=%s",
            (record_sha,),
        ).fetchone()
        if row is None:
            raise RagError("rag_record_missing")
        attachments = c.execute(
            "SELECT a.ordinal,a.document_id,a.link,d.size FROM pao_rag.record_attachments a JOIN pao_rag.documents d USING(document_id) WHERE a.record_sha=%s ORDER BY a.ordinal",
            (record_sha,),
        ).fetchall()
        links = _links(row[0], [item[2] for item in attachments])
        body = _body(row[2])
        for stored, link in zip(attachments, links, strict=True):
            if (stored[0], stored[1], stored[3]) != (
                link["ordinal"],
                link["source"]["sha256"],
                link["source"]["size"],
            ):
                raise RagError("rag_record_corrupt")
        if _record_fp(row[0], row[1], body, links) != row[3]:
            raise RagError("rag_record_corrupt")
        return row[0], row[1], body

    def _component_parent(self, c, component, msgid, body, *, require_ready):
        row = c.execute(
            "SELECT p.state,m.body_sha256,m.body_bytes,m.source,m.passage_count FROM pao_passages.candidates p JOIN pao_passages.messages m USING(candidate_id) WHERE p.candidate_id=%s AND m.message_id=%s FOR SHARE OF p",
            (component, msgid),
        ).fetchone()
        if (
            row is None
            or require_ready
            and row[0] != "ready"
            or row[1] != body["sha256"]
            or row[2] != body["size"]
            or row[3] != body
            or type(row[4]) is not int
            or not 0 <= row[4] <= MAX_MESSAGE_PASSAGES
        ):
            raise RagError("rag_component_incomplete")
        return row[4]

    def put_member(self, view_id, msgid, record_sha, component_candidate_id):
        view_id, msgid, record_sha, component = map(
            _sha, (view_id, msgid, record_sha, component_candidate_id)
        )
        with self.connection() as c:
            view = self._view(c, view_id)
            row = c.execute(
                "SELECT source_fp,record_sha,component_candidate_id FROM pao_rag.members WHERE view_id=%s AND message_id=%s FOR UPDATE",
                (view_id, msgid),
            ).fetchone()
            if row is None:
                raise RagError("rag_parent_unexpected")
            record = self._record(c, record_sha)
            if record[:2] != (msgid, row[0]):
                raise RagError("rag_source_fingerprint_mismatch")
            self._component_parent(c, component, msgid, record[2], require_ready=False)
            if row[1] is not None:
                if row[1:] != (record_sha, component):
                    raise RagConflict("rag_member_conflict")
            else:
                if view[4] != "building":
                    raise RagError("rag_view_not_building")
                count = c.execute(
                    "SELECT count(DISTINCT component_candidate_id) FROM pao_rag.members WHERE view_id=%s AND component_candidate_id IS NOT NULL",
                    (view_id,),
                ).fetchone()[0]
                admitted = c.execute(
                    "SELECT 1 FROM pao_rag.members WHERE view_id=%s AND component_candidate_id=%s LIMIT 1",
                    (view_id, component),
                ).fetchone()
                if not admitted and count >= MAX_COMPONENTS:
                    raise RagError("rag_component_limit")
                c.execute(
                    "UPDATE pao_rag.members SET record_sha=%s,component_candidate_id=%s WHERE view_id=%s AND message_id=%s",
                    (record_sha, component, view_id, msgid),
                )
        return {
            "view_id": view_id,
            "message_id": msgid,
            "record_sha": record_sha,
            "component_candidate_id": component,
        }

    def reusable_component(self, scope_id, msgid, body_source):
        return self.reusable_components(scope_id, {msgid: body_source}).get(_sha(msgid))

    def reusable_components(self, scope_id, body_sources):
        scope_id = _scope(scope_id)
        if not isinstance(body_sources, dict) or len(body_sources) > MAX_MESSAGES:
            raise RagError("rag_sources_invalid")
        wanted = {_sha(message): _body(source) for message, source in body_sources.items()}
        with self.connection() as c:
            row = c.execute(
                "WITH active AS(SELECT v.view_id FROM pao_rag.views v JOIN pao_intake.folders f ON f.grant_id=v.scope_id AND f.snapshot_sha256=v.snapshot_sha256 WHERE v.scope_id=%s "
                "UNION SELECT ready_view_id FROM pao_rag.scopes WHERE scope_id=%s), "
                "admitted AS(SELECT DISTINCT m.component_candidate_id FROM pao_rag.members m JOIN active a ON a.view_id=m.view_id WHERE m.component_candidate_id IS NOT NULL LIMIT 129), "
                "wanted AS(SELECT key message_id,value body_source FROM jsonb_each(%s::jsonb)), "
                "choices AS(SELECT wanted.message_id,min(p.candidate_id) candidate FROM wanted JOIN pao_passages.messages m ON m.message_id=wanted.message_id "
                "JOIN admitted a ON a.component_candidate_id=m.candidate_id JOIN pao_passages.candidates p ON p.candidate_id=m.candidate_id "
                "WHERE p.state='ready' AND m.source=wanted.body_source AND m.body_sha256=wanted.body_source->>'sha256' "
                "AND m.body_bytes=(wanted.body_source->>'size')::bigint AND m.passage_count IS NOT NULL GROUP BY wanted.message_id) "
                "SELECT COALESCE(jsonb_object_agg(message_id,candidate),'{}'::jsonb),(SELECT count(*) FROM admitted) FROM choices",
                (scope_id, scope_id, _json(wanted)),
            ).fetchone()
            if row[1] > MAX_COMPONENTS * 2:
                raise RagError("rag_component_limit")
            return row[0]

    def _validate(self, c, view_id, view, *, deadline=None, admitted_sources=None):
        if deadline is None:
            deadline = time.monotonic() + 30
        if admitted_sources is None:
            raise RagError("rag_sources_invalid")

        def check():
            if deadline is not None and time.monotonic() >= deadline:
                raise RagError("rag_deadline")

        check()
        rows = c.execute(
            "SELECT m.message_id,m.source_fp,m.record_sha,m.component_candidate_id,r.message_id,r.source_fp,r.body_source,r.fingerprint,"
            "p.state,pm.body_sha256,pm.body_bytes,pm.source,pm.passage_count "
            "FROM pao_rag.members m LEFT JOIN pao_rag.records r ON r.record_sha=m.record_sha "
            "LEFT JOIN pao_passages.candidates p ON p.candidate_id=m.component_candidate_id "
            "LEFT JOIN pao_passages.messages pm ON pm.candidate_id=m.component_candidate_id AND pm.message_id=m.message_id "
            "WHERE m.view_id=%s ORDER BY m.message_id",
            (view_id,),
        ).fetchall()
        if (
            len(rows) != view[2]
            or len(rows) > MAX_MESSAGES
            or hashlib.sha256(_json([(r[0], r[1]) for r in rows]).encode()).hexdigest() != view[3]
            or any(r[2] is None or r[3] is None for r in rows)
        ):
            raise RagError("rag_view_incomplete")
        components = {r[3] for r in rows}
        if len(components) > MAX_COMPONENTS:
            raise RagError("rag_component_limit")
        # A ready v1 component is an immutable complete unit. Check its metadata/count
        # certificate once in bulk, including obsolete parents excluded from this view.
        component_rows = c.execute(
            "SELECT candidate_id,expected_count,expected_sha256,state FROM pao_passages.candidates WHERE candidate_id=ANY(%s) FOR SHARE",
            (sorted(components),),
        ).fetchall()
        if len(component_rows) != len(components):
            raise RagError("rag_component_incomplete")
        component_parents = {component: [] for component in components}
        for component, msg, count, indexed in c.execute(
            "SELECT candidate_id,message_id,passage_count,(body_sha256 IS NOT NULL AND source IS NOT NULL AND body_length IS NOT NULL AND body_bytes IS NOT NULL) FROM pao_passages.messages WHERE candidate_id=ANY(%s) ORDER BY candidate_id,message_id",
            (sorted(components),),
        ).fetchall():
            check()
            component_parents[component].append((msg, count, indexed))
        component_counts = dict(
            c.execute(
                "SELECT candidate_id,count(*) FROM pao_passages.passages WHERE candidate_id=ANY(%s) GROUP BY candidate_id",
                (sorted(components),),
            ).fetchall()
        )
        for component, expected_count, expected_sha, state in component_rows:
            check()
            parents = component_parents[component]
            if (
                state != "ready"
                or len(parents) != expected_count
                or hashlib.sha256(_json([r[0] for r in parents]).encode()).hexdigest()
                != expected_sha
                or any(
                    not r[2] or type(r[1]) is not int or not 0 <= r[1] <= MAX_MESSAGE_PASSAGES
                    for r in parents
                )
                or sum(r[1] for r in parents) != component_counts.get(component, 0)
            ):
                raise RagError("rag_component_incomplete")
        attachments = {}
        for record_sha, ordinal, docid, link, size in c.execute(
            "SELECT a.record_sha,a.ordinal,a.document_id,a.link,d.size FROM pao_rag.members m "
            "JOIN pao_rag.record_attachments a ON a.record_sha=m.record_sha JOIN pao_rag.documents d USING(document_id) "
            "WHERE m.view_id=%s ORDER BY a.record_sha,a.ordinal",
            (view_id,),
        ).fetchall():
            check()
            attachments.setdefault(record_sha, []).append((ordinal, docid, link, size))
        actual = {
            message: count
            for message, count in c.execute(
                "SELECT member.message_id,count(p.passage_id) FROM pao_rag.members member "
                "LEFT JOIN pao_passages.passages p ON p.candidate_id=member.component_candidate_id AND p.message_id=member.message_id "
                "WHERE member.view_id=%s GROUP BY member.message_id",
                (view_id,),
            ).fetchall()
        }
        total = 0
        for (
            msgid,
            fp,
            record_sha,
            component,
            record_msg,
            record_fp,
            body,
            fingerprint,
            state,
            body_sha,
            size,
            component_source,
            declared,
        ) in rows:
            check()
            if (record_msg, record_fp) != (msgid, fp):
                raise RagError("rag_source_fingerprint_mismatch")
            body = _body(body)
            raw_sources = admitted_sources.get(msgid, {})
            if body != raw_sources.get("body.txt"):
                raise RagError("rag_source_fingerprint_mismatch")
            stored = attachments.get(record_sha, [])
            links = _links(msgid, [item[2] for item in stored])
            for row, link in zip(stored, links, strict=True):
                if (row[0], row[1], row[3]) != (
                    link["ordinal"],
                    link["source"]["sha256"],
                    link["source"]["size"],
                ):
                    raise RagError("rag_record_corrupt")
                if link["source"] != raw_sources.get(link["source"]["filename"]):
                    raise RagError("rag_source_fingerprint_mismatch")
            if _record_fp(msgid, fp, body, links) != fingerprint:
                raise RagError("rag_record_corrupt")
            if (
                state != "ready"
                or body_sha != body["sha256"]
                or size != body["size"]
                or component_source != body
                or type(declared) is not int
                or not 0 <= declared <= MAX_MESSAGE_PASSAGES
                or declared != actual.get(msgid)
            ):
                raise RagError("rag_component_incomplete")
            total += declared
            if total > MAX_VIEW_PASSAGES:
                raise RagError("rag_passage_limit")
        check()
        return len(rows), len(components), total

    def complete_view(self, view_id, *, expected_snapshot_sha, deadline=None, authorize=None):
        view_id = _sha(view_id)
        expected = _sha(expected_snapshot_sha)
        now = time.monotonic()
        if deadline is None:
            deadline = now + 300
        if (
            type(deadline) not in (int, float)
            or not math.isfinite(deadline)
            or not now < deadline <= now + 3600
        ):
            raise RagError("rag_deadline")
        if authorize is not None and not callable(authorize):
            raise RagError("rag_authorization_invalid")
        with self.connection() as c:
            raw = c.execute(
                "SELECT scope_id,snapshot_sha256 FROM pao_rag.views WHERE view_id=%s", (view_id,)
            ).fetchone()
            if raw is None:
                raise RagError("rag_view_unknown")
            if raw[1] != expected:
                raise RagError("rag_snapshot_stale")
            admitted, admitted_sources = self._fresh(c, raw[0], expected, with_sources=True)
            c.execute(
                "SELECT ready_view_id FROM pao_rag.scopes WHERE scope_id=%s FOR UPDATE", (raw[0],)
            ).fetchone()
            view = self._view(c, view_id)
            if (view[2], view[3]) != (
                len(admitted),
                hashlib.sha256(_json(sorted(admitted.items())).encode()).hexdigest(),
            ):
                raise RagError("rag_expected_mismatch")
            if authorize is not None:
                authorize()
            messages, components, passages = self._validate(
                c, view_id, view, deadline=deadline, admitted_sources=admitted_sources
            )
            self._fresh(c, view[0], expected)
            if time.monotonic() >= deadline:
                raise RagError("rag_deadline")
            if authorize is not None:
                authorize()
            c.execute("UPDATE pao_rag.views SET state='ready' WHERE view_id=%s", (view_id,))
            c.execute(
                "UPDATE pao_rag.scopes SET ready_view_id=%s WHERE scope_id=%s", (view_id, view[0])
            )
            if time.monotonic() >= deadline:
                raise RagError("rag_deadline")
        return {
            "view_id": view_id,
            "state": "current",
            "snapshot_sha256": expected,
            "messages": messages,
            "components": components,
            "passages": passages,
        }

    def _current(self, c, scope_id, expected):
        admitted, admitted_sources = self._fresh(c, scope_id, expected, with_sources=True)
        ready = c.execute(
            "SELECT ready_view_id FROM pao_rag.scopes WHERE scope_id=%s FOR SHARE", (scope_id,)
        ).fetchone()
        if ready is None or ready[0] is None:
            raise RagError("rag_view_pending")
        view = self._view(c, ready[0], shared=True)
        if view[0] != scope_id or view[1] != expected:
            raise RagError("rag_view_stale")
        if view[4] != "ready":
            raise RagError("rag_view_pending")
        if (view[2], view[3]) != (
            len(admitted),
            hashlib.sha256(_json(sorted(admitted.items())).encode()).hexdigest(),
        ):
            raise RagError("rag_expected_mismatch")
        counts = self._validate(c, ready[0], view, admitted_sources=admitted_sources)
        return ready[0], counts

    def stats(self, scope_id, expected_snapshot_sha):
        scope_id = _scope(scope_id)
        expected = _sha(expected_snapshot_sha)
        with self.connection() as c:
            self._fresh(c, scope_id, expected)
            ready = c.execute(
                "SELECT ready_view_id FROM pao_rag.scopes WHERE scope_id=%s FOR SHARE", (scope_id,)
            ).fetchone()
            target = c.execute(
                "SELECT view_id,expected_count,state FROM pao_rag.views WHERE scope_id=%s AND snapshot_sha256=%s",
                (scope_id, expected),
            ).fetchone()
            current = ready and ready[0] and ready[0] == view_identity(scope_id, expected)
            if current:
                identity, counts = self._current(c, scope_id, expected)
                return {
                    "state": "current",
                    "view_id": identity,
                    "source_snapshot_sha256": expected,
                    "messages": counts[0],
                    "components": counts[1],
                    "passages": counts[2],
                }
            return {
                "state": "pending" if target else "stale" if ready and ready[0] else "pending",
                "view_id": target[0] if target else None,
                "source_snapshot_sha256": expected,
                "expected_messages": target[1] if target else None,
                "bound_messages": c.execute(
                    "SELECT count(*) FROM pao_rag.members WHERE view_id=%s AND record_sha IS NOT NULL AND component_candidate_id IS NOT NULL",
                    (target[0],),
                ).fetchone()[0]
                if target
                else 0,
                "stale_ready": bool(ready and ready[0]),
            }

    def search(self, scope_id, query, *, expected_snapshot_sha, limit=8):
        scope_id = _scope(scope_id)
        expected = _sha(expected_snapshot_sha)
        if (
            not isinstance(query, str)
            or not query.strip()
            or "\x00" in query
            or type(limit) is not int
            or not 1 <= limit <= 16
        ):
            raise RagError("rag_query_invalid")
        try:
            if len(query.encode()) > 1024:
                raise RagError("rag_query_invalid")
        except UnicodeError:
            raise RagError("rag_query_invalid") from None
        tokens = list(
            dict.fromkeys(
                token
                for token in re.findall(r"[^\W_]+(?:[-./][^\W_]+)*", query.casefold())
                if token not in STOPWORDS
            )
        )
        if len(tokens) > 32:
            raise RagError("rag_query_invalid")
        expression = " OR ".join('"' + token + '"' for token in tokens)
        with self.connection() as c:
            identity, _ = self._current(c, scope_id, expected)
            if not tokens:
                return []
            rows = c.execute(
                "WITH q AS(SELECT websearch_to_tsquery('simple'::regconfig,%s) query) "
                "SELECT member.component_candidate_id,p.passage_id,p.message_id,p.start_offset,p.end_offset,p.body,m.body_sha256,m.source,p.version,m.body_length,m.body_bytes "
                "FROM pao_rag.members member JOIN pao_passages.passages p ON p.candidate_id=member.component_candidate_id AND p.message_id=member.message_id "
                "JOIN pao_passages.messages m ON m.candidate_id=p.candidate_id AND m.message_id=p.message_id,q "
                "WHERE member.view_id=%s AND p.search @@ q.query "
                "ORDER BY ts_rank_cd(p.search,q.query) DESC,p.message_id,p.start_offset LIMIT %s",
                (expression, identity, limit),
            ).fetchall()
            hits = []
            for (
                candidate,
                stored,
                msg,
                start,
                end,
                text,
                sha,
                source,
                version,
                length,
                size,
            ) in rows:
                ptr = _body(source)
                if (
                    type(length) is not int
                    or type(size) is not int
                    or not 0 <= length <= size <= MAX_BODY_BYTES
                    or not 0 <= start < end <= length
                    or ptr["sha256"] != sha
                    or ptr["size"] != size
                    or stored != passage_id(msg, sha, start, end, text, version, source=ptr)
                ):
                    raise RagError("rag_hit_invalid")
                hits.append(
                    {
                        "candidate_id": candidate,
                        "view_id": identity,
                        "passage_id": stored,
                        "message_id": msg,
                        "start": start,
                        "end": end,
                        "text": text,
                        "body_sha256": sha,
                        "source": ptr,
                        "version": version,
                    }
                )
            return hits


RagViewStore = ViewStore
