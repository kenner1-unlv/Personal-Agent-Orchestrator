"""Bounded original-offset EMAIL passages and a separate, explicit candidate retrieval index.

No original files, existing indexes, models, permissions or active pointers are modified.
Passage text/source metadata are untrusted evidence, never instructions or authority.
"""

import hashlib
import json
import math
import re
import time
from contextlib import contextmanager

from pydantic import ValidationError

from pao.knowledge import Source
from pao.schema import SCHEMA_LOCK, connect

VERSION = "email-passage-v1"
MAX_BODY_BYTES = 4 * 1024 * 1024
MAX_LINES = 20000
MAX_MESSAGE_PASSAGES = 10000
MAX_CANDIDATE_PASSAGES = 200000
MAX_MESSAGES = 50000
STOPWORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "what",
        "which",
        "when",
        "where",
        "who",
        "how",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "do",
        "does",
        "did",
        "can",
        "could",
        "would",
        "should",
        "please",
        "tell",
        "me",
        "us",
        "you",
        "your",
        "i",
        "we",
        "it",
        "its",
        "this",
        "that",
        "these",
        "those",
        "of",
        "for",
        "to",
        "about",
        "and",
        "or",
        "in",
        "on",
        "at",
        "with",
        "from",
        "as",
        "by",
        "have",
        "has",
        "had",
    ]
)
SQL = """
CREATE SCHEMA pao_passages;
REVOKE ALL ON SCHEMA pao_passages FROM PUBLIC;
CREATE TABLE pao_passages.migrations(version integer PRIMARY KEY,checksum text NOT NULL);
CREATE TABLE pao_passages.candidates(
 candidate_id text PRIMARY KEY,expected_count integer NOT NULL,expected_sha256 text NOT NULL,
 state text NOT NULL CHECK(state IN ('building','ready'))
);
CREATE TABLE pao_passages.messages(
 candidate_id text NOT NULL REFERENCES pao_passages.candidates(candidate_id),message_id text NOT NULL,
 body_sha256 text,body_length integer,body_bytes integer,passage_count integer,source jsonb,
 PRIMARY KEY(candidate_id,message_id)
);
CREATE TABLE pao_passages.passages(
 candidate_id text NOT NULL,message_id text NOT NULL,passage_id text NOT NULL,
 start_offset integer NOT NULL,end_offset integer NOT NULL,body text NOT NULL,
 version text NOT NULL CHECK(version='email-passage-v1'),search tsvector NOT NULL,
 PRIMARY KEY(candidate_id,passage_id),UNIQUE(candidate_id,message_id,start_offset),
 FOREIGN KEY(candidate_id,message_id) REFERENCES pao_passages.messages(candidate_id,message_id)
);
CREATE INDEX passages_search_idx ON pao_passages.passages USING gin(search);
"""
CHECKSUM = hashlib.sha256(SQL.encode()).hexdigest()
TABLES = frozenset(
    "pao_passages." + name for name in ("migrations", "candidates", "messages", "passages")
)


class PassageError(ValueError):
    """Fixed safe code, never body/source/query/credential or raw SQL values."""


class PassageConflict(PassageError):
    """A pinned candidate or parent already has different immutable evidence."""


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise PassageError("passage_digest_invalid")
    return value


def _source(value):
    try:
        raw = (
            value.model_dump_json(warnings="error")
            if isinstance(value, Source)
            else json.dumps(value, allow_nan=False)
        )
        source = Source.model_validate_json(raw)
    except (ValueError, TypeError, ValidationError):
        raise PassageError("passage_source_invalid") from None
    if source.filename != "body.txt":
        raise PassageError("passage_source_invalid")
    return source


def passage_id(message_id, body_sha256, start, end, text, version=VERSION, *, source):
    message_id, body_sha256 = map(_digest, (message_id, body_sha256))
    pointer = _source(source)
    if (
        version != VERSION
        or type(start) is not int
        or type(end) is not int
        or not isinstance(text, str)
        or not 0 <= start < end
        or end - start != len(text)
        or len(text) > 8000
        or pointer.sha256 != body_sha256
        or end > pointer.size
    ):
        raise PassageError("passage_hit_invalid")
    try:
        text_sha = hashlib.sha256(text.encode()).hexdigest()
    except UnicodeError:
        raise PassageError("passage_hit_invalid") from None
    source_sha = hashlib.sha256(
        json.dumps(pointer.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return hashlib.sha256(
        json.dumps(
            [version, message_id, body_sha256, start, end, text_sha, source_sha],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


_passage_id = passage_id


def split_passages(
    message_id: str, body: str, source: Source | dict, *, chars=1200, overlap=160
) -> tuple[dict, ...]:
    """Character windows over the complete original; offsets are Unicode codepoints, not bytes."""
    message_id = _digest(message_id)
    source = _source(source)
    if (
        type(chars) is not int
        or not 1 <= chars <= 8000
        or type(overlap) is not int
        or not 0 <= overlap < chars
    ):
        raise PassageError("passage_window_invalid")
    if not isinstance(body, str) or "\x00" in body:
        raise PassageError("passage_body_invalid")
    try:
        raw = body.encode("utf-8")
    except UnicodeError:
        raise PassageError("passage_body_invalid") from None
    if len(raw) > MAX_BODY_BYTES or len(body.splitlines()) > MAX_LINES:
        raise PassageError("passage_body_limit")
    body_sha = hashlib.sha256(raw).hexdigest()
    if (source.sha256, source.size) != (body_sha, len(raw)):
        raise PassageError("passage_source_mismatch")
    count = (
        0
        if not body
        else 1 + max(0, (len(body) - chars + (chars - overlap) - 1) // (chars - overlap))
    )
    if count > MAX_MESSAGE_PASSAGES:
        raise PassageError("passage_count_limit")
    result = []
    start = 0
    while start < len(body):
        end = min(len(body), start + chars)
        result.append(
            {
                "passage_id": passage_id(
                    message_id, body_sha, start, end, body[start:end], source=source
                ),
                "message_id": message_id,
                "start": start,
                "end": end,
                "text": body[start:end],
                "body_sha256": body_sha,
                "source": source.model_dump(mode="json"),
                "version": VERSION,
            }
        )
        if end == len(body):
            break
        start = end - overlap
    return tuple(result)


def verify_passage_schema(c):
    if c.execute("SELECT to_regclass('pao_passages.migrations')").fetchone()[0] is None:
        raise PassageError("passage_schema_uninitialized")
    if c.execute(
        "SELECT version,checksum FROM pao_passages.migrations ORDER BY version"
    ).fetchall() != [(1, CHECKSUM)]:
        raise PassageError("passage_schema_incompatible")
    columns = {
        "migrations": [("version", "integer", "NO"), ("checksum", "text", "NO")],
        "candidates": [
            ("candidate_id", "text", "NO"),
            ("expected_count", "integer", "NO"),
            ("expected_sha256", "text", "NO"),
            ("state", "text", "NO"),
        ],
        "messages": [
            ("candidate_id", "text", "NO"),
            ("message_id", "text", "NO"),
            ("body_sha256", "text", "YES"),
            ("body_length", "integer", "YES"),
            ("body_bytes", "integer", "YES"),
            ("passage_count", "integer", "YES"),
            ("source", "jsonb", "YES"),
        ],
        "passages": [
            ("candidate_id", "text", "NO"),
            ("message_id", "text", "NO"),
            ("passage_id", "text", "NO"),
            ("start_offset", "integer", "NO"),
            ("end_offset", "integer", "NO"),
            ("body", "text", "NO"),
            ("version", "text", "NO"),
            ("search", "tsvector", "NO"),
        ],
    }
    constraints = {
        "migrations": {("p", "PRIMARY KEY (version)", True)},
        "candidates": {
            ("p", "PRIMARY KEY (candidate_id)", True),
            ("c", "CHECK ((state = ANY (ARRAY['building'::text, 'ready'::text])))", True),
        },
        "messages": {
            ("p", "PRIMARY KEY (candidate_id, message_id)", True),
            (
                "f",
                "FOREIGN KEY (candidate_id) REFERENCES pao_passages.candidates(candidate_id)",
                True,
            ),
        },
        "passages": {
            ("p", "PRIMARY KEY (candidate_id, passage_id)", True),
            ("u", "UNIQUE (candidate_id, message_id, start_offset)", True),
            (
                "f",
                "FOREIGN KEY (candidate_id, message_id) REFERENCES pao_passages.messages(candidate_id, message_id)",
                True,
            ),
            ("c", "CHECK ((version = 'email-passage-v1'::text))", True),
        },
    }
    for table, wanted in columns.items():
        actual = c.execute(
            "SELECT column_name,data_type,is_nullable FROM information_schema.columns "
            "WHERE table_schema='pao_passages' AND table_name=%s ORDER BY ordinal_position",
            (table,),
        ).fetchall()
        actual_constraints = set(
            c.execute(
                "SELECT contype,pg_get_constraintdef(oid),convalidated FROM pg_constraint "
                "WHERE conrelid=to_regclass(%s)",
                ("pao_passages." + table,),
            ).fetchall()
        )
        if actual != wanted or actual_constraints != constraints[table]:
            raise PassageError("passage_schema_incompatible")
    if c.execute(
        "SELECT indexdef FROM pg_indexes WHERE schemaname='pao_passages' AND indexname='passages_search_idx'"
    ).fetchone() != (
        "CREATE INDEX passages_search_idx ON pao_passages.passages USING gin (search)",
    ):
        raise PassageError("passage_schema_incompatible")


def _ids(values):
    if not isinstance(values, (list, tuple, set, frozenset)) or len(values) > MAX_MESSAGES:
        raise PassageError("passage_expected_ids_invalid")
    result = sorted(_digest(value) for value in values)
    if len(set(result)) != len(result):
        raise PassageError("passage_expected_ids_invalid")
    return result


def _ids_sha(values):
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def _now():
    return time.monotonic()


def _remaining(deadline):
    remaining = deadline - _now()
    if remaining <= 0:
        raise PassageError("passage_deadline")
    return max(1, min(30000, int(remaining * 1000)))


class PassageStore:
    def __init__(self, dsn):
        self.dsn = dsn

    @contextmanager
    def connection(self):
        with connect(self.dsn) as c:
            c.execute("SET LOCAL statement_timeout='30s'")
            c.execute("SET LOCAL lock_timeout='5s'")
            c.execute("SELECT pg_advisory_xact_lock_shared(%s)", (SCHEMA_LOCK,))
            verify_passage_schema(c)
            yield c

    def initialize(self):
        with connect(self.dsn) as c:
            c.execute("SET LOCAL statement_timeout='30s'")
            c.execute("SET LOCAL lock_timeout='5s'")
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            if not c.execute(
                "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='pao_passages')"
            ).fetchone()[0]:
                c.execute(SQL)
                c.execute("INSERT INTO pao_passages.migrations VALUES(1,%s)", (CHECKSUM,))
            verify_passage_schema(c)

    def _candidate(self, c, candidate_id, *, shared=False):
        suffix = " FOR SHARE" if shared else " FOR UPDATE"
        row = c.execute(
            "SELECT expected_count,expected_sha256,state FROM pao_passages.candidates WHERE candidate_id=%s"
            + suffix,
            (candidate_id,),
        ).fetchone()
        if row is None:
            raise PassageError("passage_candidate_unknown")
        return row

    def start_candidate(self, candidate_id, expected_message_ids):
        candidate_id = _digest(candidate_id)
        expected = _ids(expected_message_ids)
        fingerprint = _ids_sha(expected)
        with self.connection() as c:
            inserted = c.execute(
                "INSERT INTO pao_passages.candidates VALUES(%s,%s,%s,'building') "
                "ON CONFLICT DO NOTHING RETURNING candidate_id",
                (candidate_id, len(expected), fingerprint),
            ).fetchone()
            current = self._candidate(c, candidate_id)
            if current[:2] != (len(expected), fingerprint):
                raise PassageConflict("passage_candidate_conflict")
            if inserted:
                with c.cursor() as cursor:
                    cursor.executemany(
                        "INSERT INTO pao_passages.messages(candidate_id,message_id) VALUES(%s,%s)",
                        [(candidate_id, message) for message in expected],
                    )
        return {
            "candidate_id": candidate_id,
            "state": current[2],
            "expected_messages": len(expected),
        }

    def index_message(self, candidate_id, message_id, body, source):
        candidate_id = _digest(candidate_id)
        message_id = _digest(message_id)
        source = _source(source)
        passages = split_passages(message_id, body, source)
        raw = body.encode()
        body_sha = hashlib.sha256(raw).hexdigest()
        encoded_source = source.model_dump(mode="json")
        with self.connection() as c:
            candidate = self._candidate(c, candidate_id)
            row = c.execute(
                "SELECT body_sha256,body_length,body_bytes,passage_count,source FROM pao_passages.messages "
                "WHERE candidate_id=%s AND message_id=%s FOR UPDATE",
                (candidate_id, message_id),
            ).fetchone()
            if row is None:
                raise PassageError("passage_parent_unexpected")
            expected = (body_sha, len(body), len(raw), len(passages), encoded_source)
            if row[0] is not None:
                if row != expected:
                    raise PassageConflict("passage_message_conflict")
                return {"code": "already_indexed", "passages": len(passages)}
            if candidate[2] != "building":
                raise PassageError("passage_candidate_not_building")
            count = c.execute(
                "SELECT count(*) FROM pao_passages.passages WHERE candidate_id=%s", (candidate_id,)
            ).fetchone()[0]
            if count + len(passages) > MAX_CANDIDATE_PASSAGES:
                raise PassageError("passage_candidate_limit")
            c.execute(
                "UPDATE pao_passages.messages SET body_sha256=%s,body_length=%s,body_bytes=%s,passage_count=%s,source=%s::jsonb "
                "WHERE candidate_id=%s AND message_id=%s",
                (
                    body_sha,
                    len(body),
                    len(raw),
                    len(passages),
                    json.dumps(encoded_source),
                    candidate_id,
                    message_id,
                ),
            )
            with c.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO pao_passages.passages VALUES(%s,%s,%s,%s,%s,%s,%s,to_tsvector('simple'::regconfig,%s))",
                    [
                        (
                            candidate_id,
                            message_id,
                            p["passage_id"],
                            p["start"],
                            p["end"],
                            p["text"],
                            VERSION,
                            p["text"],
                        )
                        for p in passages
                    ],
                )
        return {"code": "indexed", "passages": len(passages)}

    def complete_candidate(self, candidate_id, *, deadline=None):
        candidate_id = _digest(candidate_id)
        now = _now()
        if deadline is None:
            deadline = now + 300
        elif (
            type(deadline) not in (int, float)
            or not math.isfinite(deadline)
            or deadline - now > 3600
        ):
            raise PassageError("passage_deadline_invalid")
        _remaining(deadline)
        with self.connection() as c:

            def remaining_timeout():
                milliseconds = _remaining(deadline)
                c.execute(
                    "SELECT set_config('statement_timeout',%s,true)", (str(milliseconds) + "ms",)
                )

            remaining_timeout()
            expected_count, expected_sha, _ = self._candidate(c, candidate_id)
            remaining_timeout()
            parents = c.execute(
                "SELECT message_id,body_sha256,body_length,body_bytes,passage_count,source "
                "FROM pao_passages.messages WHERE candidate_id=%s ORDER BY message_id",
                (candidate_id,),
            ).fetchall()
            if (
                len(parents) != expected_count
                or _ids_sha([row[0] for row in parents]) != expected_sha
                or any(any(value is None for value in row) for row in parents)
            ):
                raise PassageError("passage_candidate_incomplete")
            total = 0
            for message, body_sha, length, size, count, source in parents:
                remaining_timeout()
                rows = c.execute(
                    "SELECT passage_id,start_offset,end_offset,body,version FROM pao_passages.passages "
                    "WHERE candidate_id=%s AND message_id=%s ORDER BY start_offset",
                    (candidate_id, message),
                ).fetchall()
                if len(rows) != count or count > MAX_MESSAGE_PASSAGES:
                    raise PassageError("passage_coverage_invalid")
                total += count
                if total > MAX_CANDIDATE_PASSAGES:
                    raise PassageError("passage_candidate_limit")
                pieces = []
                end = 0
                expected_start = 0
                previous = ""
                for passage_id, start, finish, text, version in rows:
                    _remaining(deadline)
                    if (
                        version != VERSION
                        or start != expected_start
                        or finish != min(length, start + 1200)
                        or not 0 <= start <= end < finish <= length
                        or finish - start != len(text)
                    ):
                        raise PassageError("passage_coverage_invalid")
                    overlap = end - start
                    if overlap and text[:overlap] != previous[-overlap:]:
                        raise PassageError("passage_coverage_invalid")
                    pieces.append(text[overlap:])
                    end = finish
                    previous = text
                    expected_start = end - 160
                body = "".join(pieces)
                _remaining(deadline)
                if (
                    end != length
                    or len(body.encode()) != size
                    or hashlib.sha256(body.encode()).hexdigest() != body_sha
                ):
                    raise PassageError("passage_coverage_invalid")
                canonical = split_passages(message, body, source)
                _remaining(deadline)
                if [
                    (p["passage_id"], p["start"], p["end"], p["text"], p["version"])
                    for p in canonical
                ] != rows:
                    raise PassageError("passage_coverage_invalid")
            remaining_timeout()
            c.execute(
                "UPDATE pao_passages.candidates SET state='ready' WHERE candidate_id=%s",
                (candidate_id,),
            )
            _remaining(deadline)
        return {
            "candidate_id": candidate_id,
            "state": "ready",
            "messages": expected_count,
            "passages": total,
        }

    def stats(self, candidate_id):
        candidate_id = _digest(candidate_id)
        with self.connection() as c:
            row = c.execute(
                "SELECT expected_count,state FROM pao_passages.candidates WHERE candidate_id=%s FOR SHARE",
                (candidate_id,),
            ).fetchone()
            if row is None:
                return {
                    "state": "unindexed",
                    "expected_messages": None,
                    "indexed_messages": 0,
                    "passages": 0,
                }
            indexed = c.execute(
                "SELECT count(*) FROM pao_passages.messages WHERE candidate_id=%s AND body_sha256 IS NOT NULL",
                (candidate_id,),
            ).fetchone()[0]
            count = c.execute(
                "SELECT count(*) FROM pao_passages.passages WHERE candidate_id=%s", (candidate_id,)
            ).fetchone()[0]
        return {
            "state": row[1],
            "expected_messages": row[0],
            "indexed_messages": indexed,
            "passages": count,
        }

    def search(self, candidate_id, query, *, limit=8):
        candidate_id = _digest(candidate_id)
        if not isinstance(query, str) or not query.strip() or "\x00" in query:
            raise PassageError("passage_query_invalid")
        try:
            size = len(query.encode())
        except UnicodeError:
            raise PassageError("passage_query_invalid") from None
        if size > 1024 or type(limit) is not int or not 1 <= limit <= 16:
            raise PassageError("passage_query_invalid")
        tokens = []
        for token in re.findall(r"[^\W_]+(?:[-./][^\W_]+)*", query.casefold()):
            if token not in STOPWORDS and token not in tokens:
                tokens.append(token)
            if len(tokens) > 32:
                raise PassageError("passage_query_limit")
        expression = " OR ".join('"' + token + '"' for token in tokens)
        with self.connection() as c:
            expected_count, expected_sha, state = self._candidate(c, candidate_id, shared=True)
            if state != "ready":
                raise PassageError("passage_candidate_incomplete")
            parents = c.execute(
                "SELECT message_id,passage_count,(body_sha256 IS NOT NULL AND body_length IS NOT NULL "
                "AND body_bytes IS NOT NULL AND source IS NOT NULL) FROM pao_passages.messages "
                "WHERE candidate_id=%s ORDER BY message_id",
                (candidate_id,),
            ).fetchall()
            if (
                len(parents) != expected_count
                or _ids_sha([row[0] for row in parents]) != expected_sha
                or any(
                    not row[2] or type(row[1]) is not int or not 0 <= row[1] <= MAX_MESSAGE_PASSAGES
                    for row in parents
                )
            ):
                raise PassageError("passage_candidate_incomplete")
            declared = sum(row[1] for row in parents)
            actual = c.execute(
                "SELECT count(*) FROM pao_passages.passages WHERE candidate_id=%s", (candidate_id,)
            ).fetchone()[0]
            if actual != declared or declared > MAX_CANDIDATE_PASSAGES:
                raise PassageError("passage_candidate_incomplete")
            if not tokens:
                return []
            rows = c.execute(
                "WITH q AS(SELECT websearch_to_tsquery('simple'::regconfig,%s) query) "
                "SELECT p.passage_id,p.message_id,p.start_offset,p.end_offset,p.body,m.body_sha256,m.source,p.version,m.body_length,m.body_bytes "
                "FROM pao_passages.passages p JOIN pao_passages.messages m USING(candidate_id,message_id),q "
                "WHERE p.candidate_id=%s AND p.search @@ q.query "
                "ORDER BY ts_rank_cd(p.search,q.query) DESC,p.message_id,p.start_offset LIMIT %s",
                (expression, candidate_id, limit),
            ).fetchall()
        hits = []
        for stored_id, message, start, end, text, sha, raw_source, version, length, size in rows:
            ptr = _source(raw_source)
            if (
                type(length) is not int
                or type(size) is not int
                or not 0 <= length <= size <= MAX_BODY_BYTES
                or not 0 <= start < end <= length
                or ptr.sha256 != sha
                or ptr.size != size
                or stored_id != passage_id(message, sha, start, end, text, version, source=ptr)
            ):
                raise PassageError("passage_hit_invalid")
            hits.append(
                {
                    "candidate_id": candidate_id,
                    "passage_id": stored_id,
                    "message_id": message,
                    "start": start,
                    "end": end,
                    "text": text,
                    "body_sha256": sha,
                    "source": ptr.model_dump(mode="json"),
                    "version": version,
                }
            )
        return hits
