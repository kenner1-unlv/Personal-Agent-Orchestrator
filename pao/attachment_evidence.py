"""Content-addressed attachment evidence and immutable email-delivery provenance.

Original bytes stay in the caller's verified archive. This module hashes supplied bytes only;
it never reads/writes files, extracts content, calls models or infers business transactions.
Duplicate document delivery is multiple evidence edges, not a financial/inventory event count.
"""

import hashlib
import json
import re
from contextlib import contextmanager
from typing import Annotated

import psycopg
from pydantic import Field, ValidationError, field_validator

from pao.export_gate import MAX_BATCH_BYTES, Digest, ExportContract
from pao.knowledge import Source
from pao.schema import SCHEMA_LOCK, connect

SQL = f"""
CREATE SCHEMA pao_attachment_evidence;
REVOKE ALL ON SCHEMA pao_attachment_evidence FROM PUBLIC;
CREATE TABLE pao_attachment_evidence.migrations(version integer PRIMARY KEY,checksum text NOT NULL);
CREATE TABLE pao_attachment_evidence.documents(
 document_id text PRIMARY KEY,
 size bigint NOT NULL CHECK(size>=0 AND size<={MAX_BATCH_BYTES}),
 extraction_status text NOT NULL CHECK(extraction_status='not_attempted')
);
CREATE TABLE pao_attachment_evidence.links(
 inventory_sha256 text NOT NULL,
 message_id text NOT NULL,
 ordinal integer NOT NULL CHECK(ordinal>=1 AND ordinal<=1024),
 document_id text NOT NULL REFERENCES pao_attachment_evidence.documents(document_id),
 original_name text NOT NULL,
 source jsonb NOT NULL,
 fingerprint text NOT NULL,
 PRIMARY KEY(inventory_sha256,message_id,ordinal)
);
"""
CHECKSUM = hashlib.sha256(SQL.encode()).hexdigest()
TABLES = frozenset(
    "pao_attachment_evidence." + name for name in ("migrations", "documents", "links")
)


class AttachmentError(ValueError):
    """Fixed diagnostic code only, never private metadata, bytes or SQL error values."""


class AttachmentConflict(AttachmentError):
    """An immutable delivery slot already records different evidence; do not overwrite it."""


class SourceLink(ExportContract):
    inventory_sha256: Digest
    message_id: Digest
    ordinal: Annotated[int, Field(ge=1, le=1024)]
    original_name: Annotated[str, Field(min_length=1, max_length=256)]
    source: Source

    @field_validator("original_name")
    @classmethod
    def flat_original_metadata(cls, value):
        # Preserve Unicode, quotes, middle colons and other flat metadata exactly. This
        # value is NEVER interpreted as a filesystem path; the archive Source is separate.
        if (
            value in {".", ".."}
            or any(c in value for c in "/\\\x00")
            or re.match(r"^[A-Za-z]:", value)
        ):
            raise ValueError("attachment_original_name_invalid")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("attachment_original_name_invalid") from None
        return value


AttachmentLink = SourceLink


def _link(value):
    try:
        if isinstance(value, SourceLink):
            raw = value.model_dump_json(warnings="error")
        elif isinstance(value, dict):
            data = dict(value)
            if isinstance(data.get("source"), Source):
                data["source"] = data["source"].model_dump(mode="json", warnings="error")
            raw = json.dumps(data, ensure_ascii=True, allow_nan=False)
        else:
            raise TypeError("invalid_type")
        return SourceLink.model_validate_json(raw)
    except (ValueError, TypeError, ValidationError):
        raise AttachmentError("attachment_link_invalid") from None


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise AttachmentError("attachment_document_invalid")
    return value


def _fingerprint(link, document_id):
    raw = json.dumps(
        {"document_id": document_id, "link": link.model_dump(mode="json")},
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def _result(link, document_id):
    return {
        "document_id": document_id,
        **link.model_dump(mode="json"),
        "extraction_status": "not_attempted",
    }


@contextmanager
def _transaction(dsn):
    try:
        with connect(dsn) as c:
            yield c
    except psycopg.Error:
        # Database errors can include complete private rows or connection details.
        raise AttachmentError("attachment_database_failed") from None


def verify_attachment_schema(c):
    """Fail closed on absent/partial/ahead/drifted schema. Runtime calls never migrate."""
    if c.execute("SELECT to_regclass('pao_attachment_evidence.migrations')").fetchone()[0] is None:
        raise AttachmentError("attachment_schema_uninitialized")
    if c.execute(
        "SELECT version,checksum FROM pao_attachment_evidence.migrations ORDER BY version"
    ).fetchall() != [(1, CHECKSUM)]:
        raise AttachmentError("attachment_schema_incompatible")
    columns = {
        "migrations": [("version", "integer", "NO", None), ("checksum", "text", "NO", None)],
        "documents": [
            ("document_id", "text", "NO", None),
            ("size", "bigint", "NO", None),
            ("extraction_status", "text", "NO", None),
        ],
        "links": [
            ("inventory_sha256", "text", "NO", None),
            ("message_id", "text", "NO", None),
            ("ordinal", "integer", "NO", None),
            ("document_id", "text", "NO", None),
            ("original_name", "text", "NO", None),
            ("source", "jsonb", "NO", None),
            ("fingerprint", "text", "NO", None),
        ],
    }
    constraints = {
        "migrations": {("p", "PRIMARY KEY (version)", True)},
        "documents": {
            ("p", "PRIMARY KEY (document_id)", True),
            ("c", f"CHECK (((size >= 0) AND (size <= {MAX_BATCH_BYTES})))", True),
            ("c", "CHECK ((extraction_status = 'not_attempted'::text))", True),
        },
        "links": {
            ("p", "PRIMARY KEY (inventory_sha256, message_id, ordinal)", True),
            (
                "f",
                "FOREIGN KEY (document_id) REFERENCES pao_attachment_evidence.documents(document_id)",
                True,
            ),
            ("c", "CHECK (((ordinal >= 1) AND (ordinal <= 1024)))", True),
        },
    }
    for table, expected in columns.items():
        if (
            c.execute(
                "SELECT column_name,data_type,is_nullable,column_default FROM information_schema.columns "
                "WHERE table_schema='pao_attachment_evidence' AND table_name=%s ORDER BY ordinal_position",
                (table,),
            ).fetchall()
            != expected
        ):
            raise AttachmentError("attachment_schema_incompatible")
        actual = set(
            c.execute(
                "SELECT contype,pg_get_constraintdef(oid),convalidated FROM pg_constraint "
                "WHERE conrelid=to_regclass(%s)",
                ("pao_attachment_evidence." + table,),
            ).fetchall()
        )
        if actual != constraints[table]:
            raise AttachmentError("attachment_schema_incompatible")


class AttachmentCatalog:
    def __init__(self, dsn: str):
        self.dsn = dsn

    @contextmanager
    def connection(self):
        with _transaction(self.dsn) as c:
            c.execute("SELECT pg_advisory_xact_lock_shared(%s)", (SCHEMA_LOCK,))
            verify_attachment_schema(c)
            yield c

    def initialize(self):
        """Explicit schema-owner operation; refuses an unrelated/partial existing namespace."""
        with _transaction(self.dsn) as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            exists = c.execute(
                "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='pao_attachment_evidence')"
            ).fetchone()[0]
            if not exists:
                c.execute(SQL)
                c.execute(
                    "INSERT INTO pao_attachment_evidence.migrations VALUES(1,%s)", (CHECKSUM,)
                )
            verify_attachment_schema(c)

    def register(self, content: bytes, link: SourceLink | dict):
        """Hash supplied immutable bytes; retain every separate email/ordinal delivery edge.

        Caller owns archive verification/authorization. Only references and identity enter
        PostgreSQL, never bytes. Exact retries return the same record; conflicts roll back.
        """
        if type(content) is not bytes or len(content) > MAX_BATCH_BYTES:
            raise AttachmentError("attachment_content_invalid")
        link = _link(link)  # typed instances are revalidated too (model_copy is not trusted)
        document_id = hashlib.sha256(content).hexdigest()
        if link.source.sha256 != document_id or link.source.size != len(content):
            raise AttachmentError("attachment_content_mismatch")
        fingerprint = _fingerprint(link, document_id)
        with self.connection() as c:
            c.execute(
                "INSERT INTO pao_attachment_evidence.documents VALUES(%s,%s,'not_attempted') "
                "ON CONFLICT(document_id) DO NOTHING",
                (document_id, len(content)),
            )
            if c.execute(
                "SELECT size,extraction_status FROM pao_attachment_evidence.documents WHERE document_id=%s",
                (document_id,),
            ).fetchone() != (len(content), "not_attempted"):
                raise AttachmentConflict("attachment_document_conflict")
            row = c.execute(
                "INSERT INTO pao_attachment_evidence.links VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s) "
                "ON CONFLICT(inventory_sha256,message_id,ordinal) DO NOTHING RETURNING fingerprint",
                (
                    link.inventory_sha256,
                    link.message_id,
                    link.ordinal,
                    document_id,
                    link.original_name,
                    link.source.model_dump_json(),
                    fingerprint,
                ),
            ).fetchone()
            if row is None:
                row = c.execute(
                    "SELECT fingerprint FROM pao_attachment_evidence.links "
                    "WHERE inventory_sha256=%s AND message_id=%s AND ordinal=%s",
                    (link.inventory_sha256, link.message_id, link.ordinal),
                ).fetchone()
            if row[0] != fingerprint:
                raise AttachmentConflict("attachment_link_conflict")
        return _result(link, document_id)

    def get_document(self, document_id: str):
        document_id = _digest(document_id)
        with self.connection() as c:
            row = c.execute(
                "SELECT size,extraction_status FROM pao_attachment_evidence.documents WHERE document_id=%s",
                (document_id,),
            ).fetchone()
        if row is None:
            return None
        if not 0 <= row[0] <= MAX_BATCH_BYTES or row[1] != "not_attempted":
            raise AttachmentError("attachment_catalog_corrupt")
        return {"document_id": document_id, "size": row[0], "extraction_status": row[1]}

    def links_for_document(self, document_id: str, *, limit: int = 10000):
        """Bounded convenience read; fail rather than silently drop excess evidence edges."""
        document_id = _digest(document_id)
        if type(limit) is not int or not 1 <= limit <= 10000:
            raise AttachmentError("attachment_link_limit_invalid")
        with self.connection() as c:
            rows = c.execute(
                "SELECT l.inventory_sha256,l.message_id,l.ordinal,l.original_name,l.source,l.fingerprint,d.size "
                "FROM pao_attachment_evidence.links l JOIN pao_attachment_evidence.documents d "
                "ON d.document_id=l.document_id WHERE l.document_id=%s "
                "ORDER BY l.inventory_sha256,l.message_id,l.ordinal LIMIT %s",
                (document_id, limit + 1),
            ).fetchall()
        if len(rows) > limit:
            raise AttachmentError("attachment_link_limit_exceeded")
        results = []
        for inventory, message, ordinal, name, source, fingerprint, size in rows:
            link = _link(
                {
                    "inventory_sha256": inventory,
                    "message_id": message,
                    "ordinal": ordinal,
                    "original_name": name,
                    "source": source,
                }
            )
            if (link.source.sha256, link.source.size) != (document_id, size) or _fingerprint(
                link, document_id
            ) != fingerprint:
                raise AttachmentError("attachment_catalog_corrupt")
            results.append(_result(link, document_id))
        return results

    def stats(self):
        """Evidence counts only; they are not inferred financial/inventory transactions."""
        with self.connection() as c:
            documents = c.execute(
                "SELECT count(*) FROM pao_attachment_evidence.documents"
            ).fetchone()[0]
            links = c.execute("SELECT count(*) FROM pao_attachment_evidence.links").fetchone()[0]
        return {
            "documents": documents,
            "delivery_links": links,
            "extraction_status": "not_attempted",
        }
