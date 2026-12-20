"""Immutable scoped metadata derivations; source originals remain authoritative."""

import re
import time
from contextlib import contextmanager
from uuid import UUID

from pao.email_extract import _capture, _CaptureBudget, assert_current_snapshot
from pao.email_metadata import VERSION, EmailMetadata, EmailMetadataError, digest, encoded
from pao.schema import SCHEMA_LOCK, connect

SQL = """
CREATE SCHEMA pao_email_metadata;
REVOKE ALL ON SCHEMA pao_email_metadata FROM PUBLIC;
CREATE TABLE pao_email_metadata.migrations(version integer PRIMARY KEY,checksum text NOT NULL);
CREATE TABLE pao_email_metadata.generations(
 generation_id text PRIMARY KEY,scope_id uuid NOT NULL,snapshot_sha256 text NOT NULL,
 expected_count integer NOT NULL CHECK(expected_count BETWEEN 0 AND 50000),
 expected_sha256 text NOT NULL,state text NOT NULL CHECK(state IN ('building','ready'))
);
CREATE TABLE pao_email_metadata.records(
 generation_id text NOT NULL REFERENCES pao_email_metadata.generations(generation_id),
 message_id text NOT NULL,payload jsonb NOT NULL,payload_sha256 text NOT NULL,
 PRIMARY KEY(generation_id,message_id)
);
"""
CHECKSUM = digest(SQL)
TABLES = {"migrations", "generations", "records"}


def identity(scope, snapshot):
    if (
        not isinstance(scope, UUID)
        or not isinstance(snapshot, str)
        or not re.fullmatch(r"[a-f0-9]{64}", snapshot)
    ):
        raise EmailMetadataError("email_metadata_identity_invalid")
    return digest([VERSION, str(scope), snapshot])


def expected_markers(manifest):
    result = {}
    for message in manifest.messages:
        sources = [s for s in message.sources if s.filename == "complete.json"]
        if len(sources) != 1 or sources[0].size > 65536:
            raise EmailMetadataError("email_metadata_source_invalid")
        result[message.message_id] = sources[0].model_dump(mode="json")
    return result


def verify_schema(c):
    if {
        r[0]
        for r in c.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='pao_email_metadata'"
        ).fetchall()
    } != TABLES:
        raise EmailMetadataError("email_metadata_schema_invalid")
    if c.execute(
        "SELECT version,checksum FROM pao_email_metadata.migrations ORDER BY version"
    ).fetchall() != [(1, CHECKSUM)]:
        raise EmailMetadataError("email_metadata_schema_invalid")
    expected = {
        "migrations": "version:integer:NO checksum:text:NO",
        "generations": "generation_id:text:NO scope_id:uuid:NO snapshot_sha256:text:NO expected_count:integer:NO expected_sha256:text:NO state:text:NO",
        "records": "generation_id:text:NO message_id:text:NO payload:jsonb:NO payload_sha256:text:NO",
    }
    for table, shape in expected.items():
        rows = c.execute(
            "SELECT column_name,data_type,is_nullable FROM information_schema.columns WHERE table_schema='pao_email_metadata' AND table_name=%s ORDER BY ordinal_position",
            (table,),
        ).fetchall()
        if " ".join(":".join(row) for row in rows) != shape:
            raise EmailMetadataError("email_metadata_schema_invalid")
    expected_constraints = {
        "migrations": {"PRIMARY KEY (version)"},
        "generations": {
            "PRIMARY KEY (generation_id)",
            "CHECK (((expected_count >= 0) AND (expected_count <= 50000)))",
            "CHECK ((state = ANY (ARRAY['building'::text, 'ready'::text])))",
        },
        "records": {
            "PRIMARY KEY (generation_id, message_id)",
            "FOREIGN KEY (generation_id) REFERENCES pao_email_metadata.generations(generation_id)",
        },
    }
    for table, definitions in expected_constraints.items():
        checks = c.execute(
            "SELECT pg_get_constraintdef(oid),convalidated FROM pg_constraint WHERE conrelid=to_regclass(%s)",
            ("pao_email_metadata." + table,),
        ).fetchall()
        if {r[0] for r in checks} != definitions or not all(r[1] for r in checks):
            raise EmailMetadataError("email_metadata_schema_invalid")


class MetadataStore:
    def __init__(self, dsn):
        self.dsn = dsn

    @contextmanager
    def connection(self, deadline, *, readonly=True):
        with connect(self.dsn) as connection:
            if readonly:
                connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            connection.execute("SET LOCAL lock_timeout='3s'")
            c = _CaptureBudget(connection, deadline, max_seconds=30)
            verify_schema(c)
            yield c
            c.check()

    def initialize(self):
        with connect(self.dsn) as c:
            c.execute("SET LOCAL statement_timeout='30s'")
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            if c.execute("SELECT to_regnamespace('pao_email_metadata')").fetchone()[0] is None:
                c.execute(SQL)
                c.execute("INSERT INTO pao_email_metadata.migrations VALUES(1,%s)", (CHECKSUM,))
            verify_schema(c)

    def assert_current(self, scope, snapshot, *, deadline=None):
        deadline = deadline if deadline is not None else time.monotonic() + 15
        assert_current_snapshot(self.dsn, scope, snapshot, deadline=deadline)
        with self.connection(deadline) as c:
            row = c.execute(
                "SELECT state,expected_count,(SELECT count(*) FROM pao_email_metadata.records r WHERE r.generation_id=g.generation_id) FROM pao_email_metadata.generations g WHERE generation_id=%s AND scope_id=%s AND snapshot_sha256=%s",
                (identity(scope, snapshot), scope, snapshot),
            ).fetchone()
            if not row or row[0] != "ready" or row[1] != row[2]:
                raise EmailMetadataError("email_metadata_not_ready")

    def _generation(self, c, scope, manifest, *, lock=False):
        snapshot = manifest.inventory_sha256
        key = identity(scope, snapshot)
        markers = expected_markers(manifest)
        row = c.execute(
            "SELECT scope_id,snapshot_sha256,expected_count,expected_sha256,state FROM pao_email_metadata.generations WHERE generation_id=%s"
            + (" FOR UPDATE" if lock else ""),
            (key,),
        ).fetchone()
        if not row or row[:4] != (scope, snapshot, len(markers), digest(sorted(markers.items()))):
            raise EmailMetadataError("email_metadata_generation_invalid")
        return key, markers, row[4]

    def start(self, scope, manifest, *, deadline):
        key, markers = identity(scope, manifest.inventory_sha256), expected_markers(manifest)
        with self.connection(deadline, readonly=False) as c:
            c.execute(
                "INSERT INTO pao_email_metadata.generations VALUES(%s,%s,%s,%s,%s,'building') ON CONFLICT DO NOTHING",
                (
                    key,
                    scope,
                    manifest.inventory_sha256,
                    len(markers),
                    digest(sorted(markers.items())),
                ),
            )
            self._generation(c, scope, manifest, lock=True)
            self._fresh(c, scope, manifest.inventory_sha256)
        return key

    def _fresh(self, c, scope, snapshot):
        row = c.execute(
            "SELECT f.snapshot_sha256,s.ready_view_id,v.state FROM pao_intake.folders f JOIN pao_rag.scopes s ON s.scope_id=f.grant_id JOIN pao_rag.views v ON v.view_id=s.ready_view_id WHERE f.grant_id=%s FOR SHARE OF f,s,v",
            (scope,),
        ).fetchone()
        from pao.rag_views import view_identity

        if row != (snapshot, view_identity(scope, snapshot), "ready"):
            raise EmailMetadataError("email_metadata_snapshot_stale")

    def _records(self, c, key, markers):
        records = {}
        for mid, raw, sha in c.execute(
            "SELECT message_id,payload,payload_sha256 FROM pao_email_metadata.records WHERE generation_id=%s ORDER BY message_id",
            (key,),
        ).fetchall():
            value = EmailMetadata.model_validate_json(encoded(raw))
            if (
                value.message_id != mid
                or value.source.model_dump(mode="json") != markers.get(mid)
                or digest(raw) != sha
            ):
                raise EmailMetadataError("email_metadata_record_invalid")
            records[mid] = value
            c.check()
        return records

    def pending(self, scope, manifest, *, deadline, limit=32):
        if type(limit) is not int or not 1 <= limit <= 32:
            raise EmailMetadataError("email_metadata_limit_invalid")
        with self.connection(deadline) as c:
            key, markers, state = self._generation(c, scope, manifest)
            records = self._records(c, key, markers)
            if state == "ready" and set(records) != set(markers):
                raise EmailMetadataError("email_metadata_coverage_invalid")
            return [m for m in manifest.messages if m.message_id not in records][:limit]

    def put(self, scope, manifest, values, *, deadline):
        if not isinstance(values, (tuple, list)) or len(values) > 32:
            raise EmailMetadataError("email_metadata_batch_invalid")
        with self.connection(deadline, readonly=False) as c:
            key, markers, state = self._generation(c, scope, manifest, lock=True)
            for raw in values:
                value = EmailMetadata.model_validate_json(raw.model_dump_json())
                if value.source.model_dump(mode="json") != markers.get(value.message_id):
                    raise EmailMetadataError("email_metadata_record_invalid")
                payload = value.model_dump(mode="json")
                previous = c.execute(
                    "SELECT payload,payload_sha256 FROM pao_email_metadata.records WHERE generation_id=%s AND message_id=%s",
                    (key, value.message_id),
                ).fetchone()
                if previous:
                    if previous != (payload, digest(payload)):
                        raise EmailMetadataError("email_metadata_immutable_conflict")
                    continue
                if state != "building":
                    raise EmailMetadataError("email_metadata_ready_immutable")
                c.execute(
                    "INSERT INTO pao_email_metadata.records VALUES(%s,%s,%s::jsonb,%s)",
                    (key, value.message_id, encoded(payload), digest(payload)),
                )
            self._fresh(c, scope, manifest.inventory_sha256)

    def finalize(self, scope, manifest, *, deadline):
        with self.connection(deadline, readonly=False) as c:
            key, markers, _ = self._generation(c, scope, manifest, lock=True)
            if set(self._records(c, key, markers)) != set(markers):
                raise EmailMetadataError("email_metadata_coverage_invalid")
            self._fresh(c, scope, manifest.inventory_sha256)
            c.execute(
                "UPDATE pao_email_metadata.generations SET state='ready' WHERE generation_id=%s",
                (key,),
            )

    def ready(self, scope, snapshot, *, deadline=None):
        deadline = deadline if deadline is not None else time.monotonic() + 30
        manifest, _ = _capture(self.dsn, scope, max_records=50000, deadline=deadline)
        if manifest.inventory_sha256 != snapshot:
            raise EmailMetadataError("email_metadata_snapshot_stale")
        with self.connection(deadline) as c:
            key, markers, state = self._generation(c, scope, manifest)
            records = self._records(c, key, markers)
            if state != "ready" or set(records) != set(markers):
                raise EmailMetadataError("email_metadata_not_ready")
        assert_current_snapshot(self.dsn, scope, snapshot, deadline=deadline)
        return manifest, records

    def search(self, scope, snapshot, expression, *, deadline, limit=20):
        if type(limit) is not int or not 1 <= limit <= 20:
            raise EmailMetadataError("email_metadata_limit_invalid")
        self.ready(scope, snapshot, deadline=deadline)
        with self.connection(deadline) as c:
            rows = (
                c.execute(
                    "WITH q AS (SELECT websearch_to_tsquery('simple'::regconfig,%s) query), m AS (SELECT message_id,to_tsvector('simple'::regconfig,coalesce(payload->>'sender_text','')||' '||coalesce(payload->>'sender_address','')||' '||coalesce(payload->>'subject','')) search FROM pao_email_metadata.records WHERE generation_id=%s) SELECT message_id FROM m,q WHERE m.search @@ q.query ORDER BY ts_rank_cd(m.search,q.query) DESC,message_id LIMIT %s",
                    (expression, identity(scope, snapshot), limit),
                ).fetchall()
                if expression
                else []
            )
        assert_current_snapshot(self.dsn, scope, snapshot, deadline=deadline)
        return [mid for (mid,) in rows]
