"""Versioned, exact-cosine candidate index. Originals/v1 passage rows are never copied.

Operator-only DDL; searches use SELECT-only transactions and latest accepted metadata.
Embedding inputs are exact passage windows, never instructions or additional authority.
"""

import hashlib
import json
import math
import re
import struct
import time
from contextlib import contextmanager

from pao.email_extract import _capture, _scope
from pao.rag_views import view_identity
from pao.retrieval import _hit
from pao.schema import SCHEMA_LOCK, connect

VERSION = "hybrid-vector-v1"
MAX_PASSAGES = 100000
MAX_UNITS = 300000
MAX_WINDOWS = 32
SQL = """
CREATE SCHEMA pao_hybrid;
REVOKE ALL ON SCHEMA pao_hybrid FROM PUBLIC;
CREATE TABLE pao_hybrid.migrations(version integer PRIMARY KEY,checksum text NOT NULL);
CREATE TABLE pao_hybrid.candidates(
 candidate_id text PRIMARY KEY,scope_id uuid NOT NULL,snapshot_sha256 text NOT NULL,
 spec_fingerprint text NOT NULL,dimensions integer NOT NULL CHECK(dimensions BETWEEN 1 AND 2048),
 expected_count integer NOT NULL CHECK(expected_count BETWEEN 0 AND 100000),
 expected_sha256 text NOT NULL,state text NOT NULL CHECK(state IN ('building','ready'))
);
CREATE TABLE pao_hybrid.passages(
 candidate_id text NOT NULL REFERENCES pao_hybrid.candidates(candidate_id),
 passage_id text NOT NULL,component_id text NOT NULL,message_id text NOT NULL,
 start_offset integer NOT NULL,end_offset integer NOT NULL,text_sha256 text NOT NULL,
 source jsonb NOT NULL,linked boolean NOT NULL DEFAULT false,unit_count integer NOT NULL DEFAULT 0,
 mapping_sha256 text NOT NULL DEFAULT '',
 PRIMARY KEY(candidate_id,passage_id),
 FOREIGN KEY(component_id,passage_id) REFERENCES pao_passages.passages(candidate_id,passage_id)
);
CREATE TABLE pao_hybrid.content(
 content_key text PRIMARY KEY,spec_fingerprint text NOT NULL,
 dimensions integer NOT NULL CHECK(dimensions BETWEEN 1 AND 2048),
 embedding public.vector NOT NULL,vector_sha256 text NOT NULL,
 CHECK(public.vector_dims(embedding)=dimensions)
);
CREATE TABLE pao_hybrid.windows(
 candidate_id text NOT NULL,passage_id text NOT NULL,ordinal integer NOT NULL,
 start_offset integer NOT NULL,end_offset integer NOT NULL,
 content_key text NOT NULL REFERENCES pao_hybrid.content(content_key),eligible boolean NOT NULL,
 PRIMARY KEY(candidate_id,passage_id,ordinal),
 FOREIGN KEY(candidate_id,passage_id) REFERENCES pao_hybrid.passages(candidate_id,passage_id)
);
"""
CHECKSUM = hashlib.sha256(SQL.encode()).hexdigest()
TABLES = frozenset(
    "pao_hybrid." + name for name in ("migrations", "candidates", "passages", "content", "windows")
)


class HybridError(ValueError):
    """Fixed public-safe code only, never content/vectors/credentials or source paths."""


class HybridConflict(HybridError):
    """Immutable candidate/cache/mapping conflicts with its prior admitted identity."""


def _json(value):
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise HybridError("hybrid_digest_invalid")
    return value


def _hash(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def embedding_key(text, spec_fingerprint):
    if not isinstance(text, str) or not text or "\x00" in text:
        raise HybridError("hybrid_input_invalid")
    try:
        if len(text.encode()) > 8192:
            raise HybridError("hybrid_input_invalid")
    except UnicodeError:
        raise HybridError("hybrid_input_invalid") from None
    return _hash([VERSION, _sha(spec_fingerprint), text])


def candidate_identity(scope_id, snapshot_sha, fingerprint):
    return _hash([VERSION, str(_scope(scope_id)), _sha(snapshot_sha), _sha(fingerprint)])


def _vector(value, dimensions):
    if (
        type(dimensions) is not int
        or not 1 <= dimensions <= 2048
        or not isinstance(value, (tuple, list))
        or len(value) != dimensions
    ):
        raise HybridError("hybrid_vector_invalid")
    try:
        if any(type(v) not in (float, int) or not math.isfinite(v) for v in value):
            raise ValueError("finite")
        result = tuple(struct.unpack("!f", struct.pack("!f", v))[0] for v in value)
        if not all(math.isfinite(v) for v in result) or sum(v * v for v in result) == 0:
            raise ValueError("nonzero")
        return tuple(0.0 if v == 0 else v for v in result)
    except (ValueError, OverflowError, struct.error):
        raise HybridError("hybrid_vector_invalid") from None


def _vector_sql(value):
    return "[" + ",".join(repr(v) for v in value) + "]"


def _vector_hash(value):
    # pgvector's binary send format: network-order int16 dimension/reserved,
    # followed by network-order float32 values. This permits a server-side
    # integrity guard BEFORE ranking, without serializing private vectors to logs.
    return hashlib.sha256(
        struct.pack("!hh", len(value), 0) + struct.pack("!" + "f" * len(value), *value)
    ).hexdigest()


def _mapping_hash(units):
    # Integer fields and a validated SHA key cannot contain the delimiters. Match
    # the server-side ordered aggregation exactly, without JSON float/space rules.
    return hashlib.sha256(
        ",".join(
            f"{ordinal}:{start}:{end}:{key}:{int(eligible)}"
            for ordinal, start, end, key, eligible in units
        ).encode()
    ).hexdigest()


def _deadline(value=None, *, default=120):
    now = time.monotonic()
    if value is None:
        return now + default
    if type(value) not in (float, int) or not math.isfinite(value) or not now < value <= now + 3600:
        raise HybridError("hybrid_deadline")
    return value


def _check(deadline):
    if time.monotonic() >= deadline:
        raise HybridError("hybrid_deadline")


class _BudgetConnection:
    """One absolute operation budget, including schema and per-window SQL work."""

    def __init__(self, connection, deadline):
        self.connection, self.deadline = connection, deadline

    def execute(self, statement, parameters=None):
        _check(self.deadline)
        remaining = max(1, min(30000, int((self.deadline - time.monotonic()) * 1000)))
        self.connection.execute(
            "SELECT pg_catalog.set_config('statement_timeout',%s,true)", (str(remaining) + "ms",)
        )
        _check(self.deadline)
        result = self.connection.execute(statement, parameters)
        _check(self.deadline)
        return result


def verify_hybrid_schema(c):
    if c.execute(
        "SELECT extversion,extnamespace::regnamespace::text FROM pg_extension WHERE extname='vector'"
    ).fetchone() != ("1.0.0", "public"):
        raise HybridError("hybrid_extension_missing")
    if {
        row[0]
        for row in c.execute(
            "SELECT 'pao_hybrid.'||tablename FROM pg_tables WHERE schemaname='pao_hybrid'"
        ).fetchall()
    } != TABLES:
        raise HybridError("hybrid_schema_incompatible")
    if c.execute("SELECT version,checksum FROM pao_hybrid.migrations").fetchall() != [
        (1, CHECKSUM)
    ]:
        raise HybridError("hybrid_schema_incompatible")
    columns = {
        "migrations": "version:integer:NO checksum:text:NO",
        "candidates": "candidate_id:text:NO scope_id:uuid:NO snapshot_sha256:text:NO spec_fingerprint:text:NO dimensions:integer:NO expected_count:integer:NO expected_sha256:text:NO state:text:NO",
        "passages": "candidate_id:text:NO passage_id:text:NO component_id:text:NO message_id:text:NO start_offset:integer:NO end_offset:integer:NO text_sha256:text:NO source:jsonb:NO linked:boolean:NO unit_count:integer:NO mapping_sha256:text:NO",
        "content": "content_key:text:NO spec_fingerprint:text:NO dimensions:integer:NO embedding:USER-DEFINED:NO vector_sha256:text:NO",
        "windows": "candidate_id:text:NO passage_id:text:NO ordinal:integer:NO start_offset:integer:NO end_offset:integer:NO content_key:text:NO eligible:boolean:NO",
    }
    constraints = {
        "migrations": {"PRIMARY KEY (version)"},
        "candidates": {
            "PRIMARY KEY (candidate_id)",
            "CHECK (((dimensions >= 1) AND (dimensions <= 2048)))",
            "CHECK (((expected_count >= 0) AND (expected_count <= 100000)))",
            "CHECK ((state = ANY (ARRAY['building'::text, 'ready'::text])))",
        },
        "passages": {
            "PRIMARY KEY (candidate_id, passage_id)",
            "FOREIGN KEY (candidate_id) REFERENCES pao_hybrid.candidates(candidate_id)",
            "FOREIGN KEY (component_id, passage_id) REFERENCES pao_passages.passages(candidate_id, passage_id)",
        },
        "content": {
            "PRIMARY KEY (content_key)",
            "CHECK (((dimensions >= 1) AND (dimensions <= 2048)))",
            "CHECK ((vector_dims(embedding) = dimensions))",
        },
        "windows": {
            "PRIMARY KEY (candidate_id, passage_id, ordinal)",
            "FOREIGN KEY (content_key) REFERENCES pao_hybrid.content(content_key)",
            "FOREIGN KEY (candidate_id, passage_id) REFERENCES pao_hybrid.passages(candidate_id, passage_id)",
        },
    }
    for table, expected in columns.items():
        rows = c.execute(
            "SELECT column_name,data_type,is_nullable FROM information_schema.columns WHERE table_schema='pao_hybrid' AND table_name=%s ORDER BY ordinal_position",
            (table,),
        ).fetchall()
        actual = " ".join(":".join(row) for row in rows)
        checks = c.execute(
            "SELECT pg_get_constraintdef(oid),convalidated FROM pg_constraint WHERE conrelid=to_regclass(%s)",
            ("pao_hybrid." + table,),
        ).fetchall()
        if (
            actual != expected
            or {row[0] for row in checks} != constraints[table]
            or not all(row[1] for row in checks)
        ):
            raise HybridError("hybrid_schema_incompatible")
    if c.execute(
        "SELECT udt_schema,udt_name FROM information_schema.columns WHERE table_schema='pao_hybrid' AND table_name='content' AND column_name='embedding'"
    ).fetchone() != ("public", "vector"):
        raise HybridError("hybrid_schema_incompatible")


class HybridStore:
    def __init__(self, dsn):
        self.dsn = dsn

    @contextmanager
    def connection(self, *, readonly=False, deadline=None):
        if deadline is not None:
            _check(deadline)
        with connect(self.dsn) as c:
            if readonly:
                c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            c.execute("SET LOCAL statement_timeout='30s'")
            c.execute("SET LOCAL lock_timeout='5s'")
            bounded = c if deadline is None else _BudgetConnection(c, deadline)
            verify_hybrid_schema(bounded)
            yield bounded
            if deadline is not None:
                _check(deadline)

    def initialize(self):
        with connect(self.dsn) as c:
            c.execute("SET LOCAL statement_timeout='30s'")
            c.execute("SET LOCAL lock_timeout='5s'")
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            if not c.execute("SELECT to_regnamespace('pao_hybrid')").fetchone()[0]:
                c.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
                c.execute(SQL)
                c.execute("INSERT INTO pao_hybrid.migrations VALUES(1,%s)", (CHECKSUM,))
            verify_hybrid_schema(c)

    def _fresh(self, c, scope, snapshot, *, lock=False):
        row = c.execute(
            "SELECT f.snapshot_sha256,s.ready_view_id,v.state FROM pao_intake.folders f JOIN pao_rag.scopes s ON s.scope_id=f.grant_id JOIN pao_rag.views v ON v.view_id=s.ready_view_id WHERE f.grant_id=%s"
            + (" FOR SHARE OF f,s,v" if lock else ""),
            (scope,),
        ).fetchone()
        if row != (snapshot, view_identity(scope, snapshot), "ready"):
            raise HybridError("hybrid_snapshot_stale")

    def _candidate(self, c, identity, *, lock=False, lock_source=None):
        row = c.execute(
            "SELECT scope_id,snapshot_sha256,spec_fingerprint,dimensions,expected_count,expected_sha256,state FROM pao_hybrid.candidates WHERE candidate_id=%s"
            + (" FOR UPDATE" if lock else ""),
            (_sha(identity),),
        ).fetchone()
        if not row:
            raise HybridError("hybrid_candidate_unknown")
        self._fresh(c, row[0], row[1], lock=lock if lock_source is None else lock_source)
        return row

    def _actual_hits(self, c, scope, snapshot, *, deadline=None):
        identity = view_identity(scope, snapshot)
        count, total = c.execute(
            "SELECT count(*),coalesce(sum(octet_length(p.body)),0) FROM pao_rag.members a JOIN pao_passages.passages p ON p.candidate_id=a.component_candidate_id AND p.message_id=a.message_id WHERE a.view_id=%s",
            (identity,),
        ).fetchone()
        if count > MAX_PASSAGES or total > 512 * 1024 * 1024:
            raise HybridError("hybrid_passage_limit")
        rows = c.execute(
            "SELECT p.candidate_id,p.passage_id,p.message_id,p.start_offset,p.end_offset,p.body,m.body_sha256,m.source FROM pao_rag.members a JOIN pao_passages.passages p ON p.candidate_id=a.component_candidate_id AND p.message_id=a.message_id JOIN pao_passages.messages m ON m.candidate_id=p.candidate_id AND m.message_id=p.message_id WHERE a.view_id=%s ORDER BY p.passage_id",
            (identity,),
        ).fetchall()
        result = {}
        for r in rows:
            if deadline is not None:
                _check(deadline)
            result[r[1]] = (
                _hit(
                    {
                        "passage_id": r[1],
                        "message_id": r[2],
                        "start": r[3],
                        "end": r[4],
                        "text": r[5],
                        "body_sha256": r[6],
                        "source": r[7],
                    }
                ),
                r[0],
            )
        return result

    def all_passages(self, scope_id, snapshot_sha, *, deadline=None):
        deadline = _deadline(deadline)
        scope, snapshot = _scope(scope_id), _sha(snapshot_sha)
        manifest, _records = _capture(self.dsn, scope, max_records=50000, deadline=deadline)
        _check(deadline)
        if manifest.inventory_sha256 != snapshot:
            raise HybridError("hybrid_snapshot_stale")
        with self.connection(readonly=True, deadline=deadline) as c:
            self._fresh(c, scope, snapshot)
            return tuple(
                hit | {"candidate_id": component}
                for hit, component in self._actual_hits(
                    c, scope, snapshot, deadline=deadline
                ).values()
            )

    def start_candidate(
        self,
        scope_id,
        snapshot_sha,
        spec_fingerprint,
        expected_passage_sources,
        *,
        dimensions=768,
        deadline=None,
    ):
        deadline = _deadline(deadline, default=300)
        scope, snapshot, spec = _scope(scope_id), _sha(snapshot_sha), _sha(spec_fingerprint)
        if (
            type(dimensions) is not int
            or not 1 <= dimensions <= 2048
            or not isinstance(expected_passage_sources, (list, tuple))
            or len(expected_passage_sources) > MAX_PASSAGES
        ):
            raise HybridError("hybrid_expected_invalid")
        expected = {}
        for value in expected_passage_sources:
            _check(deadline)
            hit = _hit(value)
            if hit["passage_id"] in expected:
                raise HybridError("hybrid_expected_invalid")
            expected[hit["passage_id"]] = hit
        manifest, _records = _capture(self.dsn, scope, max_records=50000, deadline=deadline)
        _check(deadline)
        if manifest.inventory_sha256 != snapshot:
            raise HybridError("hybrid_snapshot_stale")
        identity = candidate_identity(scope, snapshot, spec)
        with self.connection(deadline=deadline) as c:
            self._fresh(c, scope, snapshot)
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK + 711,))
            registered = c.execute(
                "SELECT DISTINCT dimensions FROM pao_hybrid.candidates WHERE spec_fingerprint=%s",
                (spec,),
            ).fetchall()
            if registered and registered != [(dimensions,)]:
                raise HybridConflict("hybrid_spec_dimensions_conflict")
            actual = self._actual_hits(c, scope, snapshot, deadline=deadline)
            if {key: value[0] for key, value in actual.items()} != expected:
                raise HybridError("hybrid_expected_mismatch")
            checksum = _hash(sorted((key, _hash(hit)) for key, hit in expected.items()))
            c.execute(
                "INSERT INTO pao_hybrid.candidates VALUES(%s,%s,%s,%s,%s,%s,%s,'building') ON CONFLICT DO NOTHING",
                (identity, scope, snapshot, spec, dimensions, len(expected), checksum),
            )
            if self._candidate(c, identity, lock=True, lock_source=False)[:6] != (
                scope,
                snapshot,
                spec,
                dimensions,
                len(expected),
                checksum,
            ):
                raise HybridConflict("hybrid_candidate_conflict")
            for key, (hit, component) in actual.items():
                _check(deadline)
                c.execute(
                    "INSERT INTO pao_hybrid.passages VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb,false,0,'') ON CONFLICT DO NOTHING",
                    (
                        identity,
                        key,
                        component,
                        hit["message_id"],
                        hit["start"],
                        hit["end"],
                        hashlib.sha256(hit["text"].encode()).hexdigest(),
                        _json(hit["source"]),
                    ),
                )
            # Heavy expected-set admission must not hold the raw-intake checkpoint
            # lock. Pin it only for this final atomic candidate commit.
            self._fresh(c, scope, snapshot, lock=True)
        return identity

    def put_embedding(self, content_key, vector, spec_fingerprint, *, deadline=None):
        if deadline is not None:
            deadline = _deadline(deadline)
        key, spec = _sha(content_key), _sha(spec_fingerprint)
        value = _vector(vector, len(vector) if isinstance(vector, (tuple, list)) else 0)
        fingerprint = _vector_hash(value)
        with self.connection(deadline=deadline) as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK + 711,))
            registered = c.execute(
                "SELECT DISTINCT dimensions FROM pao_hybrid.candidates WHERE spec_fingerprint=%s",
                (spec,),
            ).fetchall()
            if registered != [(len(value),)]:
                raise HybridError("hybrid_spec_dimensions_invalid")
            old = c.execute(
                "SELECT spec_fingerprint,dimensions,vector_sha256,embedding::text FROM pao_hybrid.content WHERE content_key=%s",
                (key,),
            ).fetchone()
            if old:
                if (
                    old[:3] != (spec, len(value), fingerprint)
                    or _vector(json.loads(old[3]), len(value)) != value
                ):
                    raise HybridConflict("hybrid_embedding_conflict")
                return False
            if c.execute("SELECT count(*) FROM pao_hybrid.content").fetchone()[0] >= MAX_UNITS:
                raise HybridError("hybrid_content_limit")
            c.execute(
                "INSERT INTO pao_hybrid.content VALUES(%s,%s,%s,%s::public.vector,%s)",
                (key, spec, len(value), _vector_sql(value), fingerprint),
            )
        return True

    def get_embedding(self, content_key, spec_fingerprint, *, deadline=None):
        if deadline is not None:
            deadline = _deadline(deadline)
        with self.connection(readonly=True, deadline=deadline) as c:
            row = c.execute(
                "SELECT dimensions,embedding::text,vector_sha256,spec_fingerprint FROM pao_hybrid.content WHERE content_key=%s",
                (_sha(content_key),),
            ).fetchone()
            if not row:
                return None
            value = _vector(json.loads(row[1]), row[0])
            if row[3] != _sha(spec_fingerprint) or row[2] != _vector_hash(value):
                raise HybridError("hybrid_embedding_invalid")
            return value

    def _get_embeddings(self, c, keys, spec, *, deadline=None):
        registered = c.execute(
            "SELECT DISTINCT dimensions FROM pao_hybrid.candidates WHERE spec_fingerprint=%s",
            (spec,),
        ).fetchall()
        if len(registered) != 1:
            raise HybridError("hybrid_spec_dimensions_invalid")
        dimensions = registered[0][0]
        rows = c.execute(
            "SELECT content_key,dimensions,embedding::text,vector_sha256,spec_fingerprint FROM pao_hybrid.content WHERE content_key=ANY(%s)",
            (list(keys),),
        ).fetchall()
        result = {}
        for key, size, raw, checksum, actual_spec in rows:
            if deadline is not None:
                _check(deadline)
            value = _vector(json.loads(raw), size)
            if actual_spec != spec or size != dimensions or checksum != _vector_hash(value):
                raise HybridError("hybrid_embedding_invalid")
            result[key] = value
        return result

    def get_embeddings(self, keys, spec_fingerprint, *, deadline=None):
        if deadline is not None:
            deadline = _deadline(deadline)
        spec = _sha(spec_fingerprint)
        if not isinstance(keys, (list, tuple)) or len(keys) > 512:
            raise HybridError("hybrid_batch_invalid")
        keys = tuple(dict.fromkeys(_sha(key) for key in keys))
        if not keys:
            return {}
        with self.connection(readonly=True, deadline=deadline) as c:
            return self._get_embeddings(c, keys, spec, deadline=deadline)

    def put_embeddings(self, items, spec_fingerprint, *, deadline=None):
        if deadline is not None:
            deadline = _deadline(deadline)
        spec = _sha(spec_fingerprint)
        if not isinstance(items, (tuple, list)) or len(items) > 128:
            raise HybridError("hybrid_batch_invalid")
        admitted = {}
        for item in items:
            if deadline is not None:
                _check(deadline)
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                raise HybridError("hybrid_batch_invalid")
            key, raw = item
            key = _sha(key)
            value = _vector(raw, len(raw) if isinstance(raw, (tuple, list)) else 0)
            if key in admitted and admitted[key] != value:
                raise HybridConflict("hybrid_embedding_conflict")
            admitted[key] = value
        if not admitted:
            return 0
        dimensions = len(next(iter(admitted.values())))
        if any(len(v) != dimensions for v in admitted.values()):
            raise HybridError("hybrid_spec_dimensions_invalid")
        with self.connection(deadline=deadline) as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK + 711,))
            old = self._get_embeddings(c, tuple(admitted), spec, deadline=deadline)
            if any(value != admitted[key] for key, value in old.items()):
                raise HybridConflict("hybrid_embedding_conflict")
            registered = c.execute(
                "SELECT DISTINCT dimensions FROM pao_hybrid.candidates WHERE spec_fingerprint=%s",
                (spec,),
            ).fetchall()
            if registered != [(dimensions,)]:
                raise HybridError("hybrid_spec_dimensions_invalid")
            missing = {key: value for key, value in admitted.items() if key not in old}
            if (
                c.execute("SELECT count(*) FROM pao_hybrid.content").fetchone()[0] + len(missing)
                > MAX_UNITS
            ):
                raise HybridError("hybrid_content_limit")
            payload = [
                {
                    "content_key": key,
                    "dimensions": dimensions,
                    "embedding": _vector_sql(value),
                    "vector_sha256": _vector_hash(value),
                }
                for key, value in missing.items()
            ]
            inserted = (
                c.execute(
                    "INSERT INTO pao_hybrid.content SELECT content_key,%s,dimensions,embedding::public.vector,vector_sha256 FROM jsonb_to_recordset(%s::jsonb) AS v(content_key text,dimensions integer,embedding text,vector_sha256 text) ON CONFLICT DO NOTHING RETURNING content_key",
                    (spec, _json(payload)),
                ).fetchall()
                if payload
                else []
            )
            # Re-read even after ON CONFLICT: a concurrent noncooperating writer
            # must never turn conflicting immutable content into silent success.
            if self._get_embeddings(c, tuple(admitted), spec, deadline=deadline) != admitted:
                raise HybridConflict("hybrid_embedding_conflict")
            return len(inserted)

    def _windows(self, c, identity, hit, units, spec, dimensions, *, deadline=None, cached=None):
        if deadline is not None and not isinstance(c, _BudgetConnection):
            c = _BudgetConnection(c, deadline)
        if not isinstance(units, (tuple, list)) or not 1 <= len(units) <= MAX_WINDOWS:
            raise HybridError("hybrid_windows_invalid")
        result, covered, previous = [], 0, -1
        for ordinal, unit in enumerate(units):
            if deadline is not None:
                _check(deadline)
            if not isinstance(unit, dict) or set(unit) != {"start", "end", "text", "content_key"}:
                raise HybridError("hybrid_windows_invalid")
            start, end, text, key = (unit[k] for k in ("start", "end", "text", "content_key"))
            if (
                type(start) is not int
                or type(end) is not int
                or not previous < start == covered < end <= len(hit["text"])
                or text != hit["text"][start:end]
                or key != embedding_key(text, spec)
            ):
                raise HybridError("hybrid_windows_invalid")
            if cached is None:
                row = c.execute(
                    "SELECT spec_fingerprint,dimensions,embedding::text,vector_sha256 FROM pao_hybrid.content WHERE content_key=%s",
                    (key,),
                ).fetchone()
                if (
                    not row
                    or row[:2] != (spec, dimensions)
                    or row[3] != _vector_hash(_vector(json.loads(row[2]), dimensions))
                ):
                    raise HybridError("hybrid_embedding_missing")
            elif key not in cached or len(cached[key]) != dimensions:
                raise HybridError("hybrid_embedding_missing")
            result.append((ordinal, start, end, key, bool(text.strip())))
            previous, covered = start, end
            if deadline is not None:
                _check(deadline)
        if covered != len(hit["text"]):
            raise HybridError("hybrid_windows_incomplete")
        return result

    def link_passage(self, candidate_id, hit, embedding_units, *, deadline=None):
        if deadline is not None:
            deadline = _deadline(deadline)
        hit = _hit(hit)
        with self.connection(deadline=deadline) as c:
            row = self._candidate(c, candidate_id, lock=True)
            actual = self._passage(c, candidate_id, hit["passage_id"])
            if actual != hit:
                raise HybridError("hybrid_hit_mismatch")
            units = self._windows(
                c, candidate_id, hit, embedding_units, row[2], row[3], deadline=deadline
            )
            old = c.execute(
                "SELECT ordinal,start_offset,end_offset,content_key,eligible FROM pao_hybrid.windows WHERE candidate_id=%s AND passage_id=%s ORDER BY ordinal",
                (candidate_id, hit["passage_id"]),
            ).fetchall()
            if old:
                if old != units:
                    raise HybridConflict("hybrid_link_conflict")
                certificate = c.execute(
                    "SELECT linked,unit_count,mapping_sha256 FROM pao_hybrid.passages WHERE candidate_id=%s AND passage_id=%s",
                    (candidate_id, hit["passage_id"]),
                ).fetchone()
                if certificate != (True, len(units), _mapping_hash(units)):
                    raise HybridError("hybrid_mapping_invalid")
                return False
            if row[6] != "building":
                raise HybridConflict("hybrid_ready_immutable")
            if (
                c.execute(
                    "SELECT count(*) FROM pao_hybrid.windows WHERE candidate_id=%s", (candidate_id,)
                ).fetchone()[0]
                + len(units)
                > MAX_UNITS
            ):
                raise HybridError("hybrid_window_limit")
            for ordinal, start, end, key, eligible in units:
                c.execute(
                    "INSERT INTO pao_hybrid.windows VALUES(%s,%s,%s,%s,%s,%s,%s)",
                    (candidate_id, hit["passage_id"], ordinal, start, end, key, eligible),
                )
            c.execute(
                "UPDATE pao_hybrid.passages SET linked=true,unit_count=%s,mapping_sha256=%s WHERE candidate_id=%s AND passage_id=%s",
                (len(units), _mapping_hash(units), candidate_id, hit["passage_id"]),
            )
        return True

    def link_passages(self, candidate_id, items, *, deadline=None):
        if deadline is not None:
            deadline = _deadline(deadline)
        if not isinstance(items, (tuple, list)) or len(items) > 16:
            raise HybridError("hybrid_batch_invalid")
        admitted = {}
        keys = []
        for item in items:
            if deadline is not None:
                _check(deadline)
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                raise HybridError("hybrid_batch_invalid")
            hit, units = _hit(item[0]), item[1]
            if not isinstance(units, (tuple, list)) or not 1 <= len(units) <= MAX_WINDOWS:
                raise HybridError("hybrid_windows_invalid")
            for unit in units:
                if not isinstance(unit, dict) or set(unit) != {
                    "start",
                    "end",
                    "text",
                    "content_key",
                }:
                    raise HybridError("hybrid_windows_invalid")
                keys.append(_sha(unit["content_key"]))
            pid = hit["passage_id"]
            value = (hit, units)
            if pid in admitted and admitted[pid] != value:
                raise HybridConflict("hybrid_link_conflict")
            admitted[pid] = value
        if not admitted:
            return 0
        with self.connection(deadline=deadline) as c:
            row = self._candidate(c, candidate_id, lock=True, lock_source=False)
            cached = self._get_embeddings(c, tuple(dict.fromkeys(keys)), row[2], deadline=deadline)
            pending = {}
            for pid, (hit, raw_units) in admitted.items():
                if deadline is not None:
                    _check(deadline)
                if self._passage(c, candidate_id, pid) != hit:
                    raise HybridError("hybrid_hit_mismatch")
                units = self._windows(
                    c,
                    candidate_id,
                    hit,
                    raw_units,
                    row[2],
                    row[3],
                    deadline=deadline,
                    cached=cached,
                )
                old = c.execute(
                    "SELECT ordinal,start_offset,end_offset,content_key,eligible FROM pao_hybrid.windows WHERE candidate_id=%s AND passage_id=%s ORDER BY ordinal",
                    (candidate_id, pid),
                ).fetchall()
                if old:
                    if old != units:
                        raise HybridConflict("hybrid_link_conflict")
                    certificate = c.execute(
                        "SELECT linked,unit_count,mapping_sha256 FROM pao_hybrid.passages WHERE candidate_id=%s AND passage_id=%s",
                        (candidate_id, pid),
                    ).fetchone()
                    if certificate != (True, len(units), _mapping_hash(units)):
                        raise HybridError("hybrid_mapping_invalid")
                else:
                    if row[6] != "building":
                        raise HybridConflict("hybrid_ready_immutable")
                    pending[pid] = units
            added = sum(len(units) for units in pending.values())
            if (
                c.execute(
                    "SELECT count(*) FROM pao_hybrid.windows WHERE candidate_id=%s", (candidate_id,)
                ).fetchone()[0]
                + added
                > MAX_UNITS
            ):
                raise HybridError("hybrid_window_limit")
            if pending:
                windows = [
                    {
                        "passage_id": pid,
                        "ordinal": ordinal,
                        "start_offset": start,
                        "end_offset": end,
                        "content_key": key,
                        "eligible": eligible,
                    }
                    for pid, units in pending.items()
                    for ordinal, start, end, key, eligible in units
                ]
                c.execute(
                    "INSERT INTO pao_hybrid.windows SELECT %s,passage_id,ordinal,start_offset,end_offset,content_key,eligible FROM jsonb_to_recordset(%s::jsonb) AS w(passage_id text,ordinal integer,start_offset integer,end_offset integer,content_key text,eligible boolean)",
                    (candidate_id, _json(windows)),
                )
                receipts = [
                    {
                        "passage_id": pid,
                        "unit_count": len(units),
                        "mapping_sha256": _mapping_hash(units),
                    }
                    for pid, units in pending.items()
                ]
                updated = c.execute(
                    "UPDATE pao_hybrid.passages e SET linked=true,unit_count=r.unit_count,mapping_sha256=r.mapping_sha256 FROM jsonb_to_recordset(%s::jsonb) AS r(passage_id text,unit_count integer,mapping_sha256 text) WHERE e.candidate_id=%s AND e.passage_id=r.passage_id RETURNING e.passage_id",
                    (_json(receipts), candidate_id),
                ).fetchall()
                if {r[0] for r in updated} != set(pending):
                    raise HybridError("hybrid_mapping_invalid")
            self._fresh(c, row[0], row[1], lock=True)
            return len(pending)

    def _passage(self, c, identity, pid):
        row = c.execute(
            "SELECT p.message_id,p.start_offset,p.end_offset,p.body,m.body_sha256,m.source,e.text_sha256,e.source,e.message_id,e.start_offset,e.end_offset FROM pao_hybrid.passages e JOIN pao_passages.passages p ON p.candidate_id=e.component_id AND p.passage_id=e.passage_id JOIN pao_passages.messages m ON m.candidate_id=p.candidate_id AND m.message_id=p.message_id WHERE e.candidate_id=%s AND e.passage_id=%s",
            (identity, pid),
        ).fetchone()
        if not row or (row[6], row[7], row[8], row[9], row[10]) != (
            hashlib.sha256(row[3].encode()).hexdigest(),
            row[5],
            row[0],
            row[1],
            row[2],
        ):
            raise HybridError("hybrid_passage_invalid")
        return _hit(
            {
                "passage_id": pid,
                "message_id": row[0],
                "start": row[1],
                "end": row[2],
                "text": row[3],
                "body_sha256": row[4],
                "source": row[5],
            }
        )

    def pending_passages(self, candidate_id, *, limit=16, deadline=None):
        if deadline is not None:
            deadline = _deadline(deadline)
        if type(limit) is not int or not 1 <= limit <= 16:
            raise HybridError("hybrid_limit_invalid")
        with self.connection(readonly=True, deadline=deadline) as c:
            self._candidate(c, candidate_id)
            ids = c.execute(
                "SELECT passage_id FROM pao_hybrid.passages WHERE candidate_id=%s AND NOT linked ORDER BY passage_id LIMIT %s",
                (candidate_id, limit),
            ).fetchall()
            return tuple(self._passage(c, candidate_id, pid) for (pid,) in ids)

    def _coverage(self, c, identity, row):
        view = view_identity(row[0], row[1])
        actual = c.execute(
            "SELECT p.passage_id,p.candidate_id FROM pao_rag.members a JOIN pao_passages.passages p ON p.candidate_id=a.component_candidate_id AND p.message_id=a.message_id WHERE a.view_id=%s ORDER BY p.passage_id",
            (view,),
        ).fetchall()
        expected = c.execute(
            "SELECT passage_id,component_id FROM pao_hybrid.passages WHERE candidate_id=%s ORDER BY passage_id",
            (identity,),
        ).fetchall()
        if len(expected) != row[4] or actual != expected:
            raise HybridError("hybrid_coverage_mismatch")
        return expected

    def complete_candidate(self, candidate_id, *, deadline=None):
        deadline = _deadline(deadline)
        manifest, _records = _capture(
            self.dsn,
            self.stats(candidate_id, deadline=deadline)["scope_id"],
            max_records=50000,
            deadline=deadline,
        )
        _check(deadline)
        with self.connection(deadline=deadline) as c:
            row = self._candidate(c, candidate_id, lock=True, lock_source=False)
            if manifest.inventory_sha256 != row[1]:
                raise HybridError("hybrid_snapshot_stale")
            expected = self._coverage(c, candidate_id, row)
            fingerprints = []
            total = 0
            for pid, _component in expected:
                _check(deadline)
                hit = self._passage(c, candidate_id, pid)
                stored = c.execute(
                    "SELECT ordinal,start_offset,end_offset,content_key,eligible FROM pao_hybrid.windows WHERE candidate_id=%s AND passage_id=%s ORDER BY ordinal",
                    (candidate_id, pid),
                ).fetchall()
                if [w[0] for w in stored] != list(range(len(stored))):
                    raise HybridError("hybrid_windows_invalid")
                units = [
                    {"start": start, "end": end, "text": hit["text"][start:end], "content_key": key}
                    for _ord, start, end, key, _eligible in stored
                ]
                if (
                    self._windows(c, candidate_id, hit, units, row[2], row[3], deadline=deadline)
                    != stored
                ):
                    raise HybridError("hybrid_mapping_invalid")
                certificate = c.execute(
                    "SELECT linked,unit_count,mapping_sha256 FROM pao_hybrid.passages WHERE candidate_id=%s AND passage_id=%s",
                    (candidate_id, pid),
                ).fetchone()
                if certificate != (True, len(stored), _mapping_hash(stored)):
                    raise HybridError("hybrid_mapping_invalid")
                total += len(stored)
                if total > MAX_UNITS:
                    raise HybridError("hybrid_window_limit")
                fingerprints.append((pid, _hash(hit)))
            if _hash(sorted(fingerprints)) != row[5]:
                raise HybridError("hybrid_coverage_mismatch")
            _check(deadline)
            # Validation may take time; raw intake can progress meanwhile. The
            # final short lock both checks freshness and serializes publication.
            self._fresh(c, row[0], row[1], lock=True)
            _check(deadline)
            c.execute(
                "UPDATE pao_hybrid.candidates SET state='ready' WHERE candidate_id=%s",
                (candidate_id,),
            )
            _check(deadline)

    def stats(self, candidate_id, *, deadline=None):
        if deadline is not None:
            deadline = _deadline(deadline)
        with self.connection(readonly=True, deadline=deadline) as c:
            row = self._candidate(c, candidate_id)
            linked = c.execute(
                "SELECT count(*) FROM pao_hybrid.passages WHERE candidate_id=%s AND linked",
                (candidate_id,),
            ).fetchone()[0]
            return {
                "candidate_id": candidate_id,
                "scope_id": row[0],
                "snapshot_sha256": row[1],
                "spec_fingerprint": row[2],
                "dimensions": row[3],
                "state": row[6],
                "expected_passages": row[4],
                "linked_passages": linked,
            }

    def candidate_info(self, candidate_id, *, deadline=None):
        return self.stats(candidate_id, deadline=deadline)

    def search(self, scope_id, snapshot, fingerprint, query_vector, *, limit=20, deadline=None):
        deadline = _deadline(deadline)
        scope, snapshot, fingerprint = _scope(scope_id), _sha(snapshot), _sha(fingerprint)
        if type(limit) is not int or not 1 <= limit <= 20:
            raise HybridError("hybrid_limit_invalid")
        _check(deadline)
        manifest, _records = _capture(self.dsn, scope, max_records=50000, deadline=deadline)
        _check(deadline)
        if manifest.inventory_sha256 != snapshot:
            raise HybridError("hybrid_snapshot_stale")
        identity = candidate_identity(scope, snapshot, fingerprint)
        with self.connection(readonly=True, deadline=deadline) as c:
            row = self._candidate(c, identity)
            if row[6] != "ready":
                raise HybridError("hybrid_candidate_incomplete")
            invalid_content = c.execute(
                "SELECT count(*) FROM pao_hybrid.content v WHERE v.content_key IN(SELECT content_key FROM pao_hybrid.windows WHERE candidate_id=%s) AND (v.spec_fingerprint<>%s OR v.dimensions<>%s OR v.vector_sha256<>encode(sha256(public.vector_send(v.embedding)),'hex'))",
                (identity, fingerprint, row[3]),
            ).fetchone()[0]
            if invalid_content:
                raise HybridError("hybrid_embedding_invalid")
            self._coverage(c, identity, row)
            _check(deadline)
            if c.execute(
                "WITH mappings AS(SELECT candidate_id,passage_id,count(*) AS units,"
                "encode(sha256(convert_to(string_agg(ordinal::text||':'||start_offset::text||':'||end_offset::text||':'||content_key||':'||eligible::integer::text,',' ORDER BY ordinal),'UTF8')),'hex') AS checksum "
                "FROM pao_hybrid.windows WHERE candidate_id=%s GROUP BY candidate_id,passage_id) "
                "SELECT count(*) FROM pao_hybrid.passages e LEFT JOIN mappings m USING(candidate_id,passage_id) "
                "WHERE e.candidate_id=%s AND (NOT e.linked OR e.unit_count<1 OR e.unit_count<>coalesce(m.units,0) OR e.mapping_sha256<>coalesce(m.checksum,''))",
                (identity, identity),
            ).fetchone()[0]:
                raise HybridError("hybrid_candidate_incomplete")
            query = _vector(query_vector, row[3])
            _check(deadline)
            rows = c.execute(
                "SELECT w.passage_id,max(1-(v.embedding <=> %s::public.vector)) AS score FROM pao_hybrid.windows w JOIN pao_hybrid.content v USING(content_key) WHERE w.candidate_id=%s AND w.eligible AND v.spec_fingerprint=%s AND v.dimensions=%s GROUP BY w.passage_id ORDER BY score DESC,w.passage_id LIMIT %s",
                (_vector_sql(query), identity, fingerprint, row[3], limit),
            ).fetchall()
            _check(deadline)
            hits = []
            for pid, score in rows:
                _check(deadline)
                hit = self._passage(c, identity, pid)
                units = c.execute(
                    "SELECT start_offset,end_offset,content_key FROM pao_hybrid.windows WHERE candidate_id=%s AND passage_id=%s ORDER BY ordinal",
                    (identity, pid),
                ).fetchall()
                self._windows(
                    c,
                    identity,
                    hit,
                    [
                        {"start": s, "end": e, "text": hit["text"][s:e], "content_key": k}
                        for s, e, k in units
                    ],
                    row[2],
                    row[3],
                    deadline=deadline,
                )
                if not math.isfinite(score) or not -1.000001 <= score <= 1.000001:
                    raise HybridError("hybrid_score_invalid")
                hits.append(hit | {"semantic_score": score, "hybrid_candidate_id": identity})
                _check(deadline)
        with self.connection(readonly=True, deadline=deadline) as c:
            self._fresh(c, scope, snapshot)
        _check(deadline)
        return hits
