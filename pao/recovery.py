"""Private candidate backups and restore drills into provisioned disposable databases only."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic import Field, SecretStr

from pao.attachment_evidence import TABLES as ATTACHMENT_TABLES
from pao.attachment_evidence import verify_attachment_schema
from pao.chat_config import in_source_tree
from pao.chat_store import CHECKSUM as CHAT_CHECKSUM
from pao.export_store import verify_export_schema
from pao.intake_store import TABLES as INTAKE_TABLES
from pao.intake_store import verify_intake_schema
from pao.knowledge import verify_knowledge_schema
from pao.models import Contract
from pao.passage_store import TABLES as PASSAGE_TABLES
from pao.passage_store import verify_passage_schema
from pao.rag_views import TABLES as RAG_TABLES
from pao.rag_views import verify_rag_schema
from pao.schema import SCHEMA_LOCK, connect, inspect_schema, validate_task_data, verify_chat_shape

ALLOWED = {
    "public.pao_tasks",
    "public.pao_task_events",
    "public.pao_schema_migrations",
    "pao_chat.migrations",
    "pao_chat.settings",
    "pao_chat.inbox",
    "pao_export.migrations",
    "pao_export.jobs",
    "pao_knowledge.migrations",
    "pao_knowledge.documents",
    "pao_knowledge.inventories",
}
ALLOWED |= INTAKE_TABLES
ALLOWED |= ATTACHMENT_TABLES
ALLOWED |= PASSAGE_TABLES
ALLOWED |= RAG_TABLES
CONNECTION_ENV = {
    "hostaddr": "PGHOSTADDR",
    "sslmode": "PGSSLMODE",
    "sslrootcert": "PGSSLROOTCERT",
    "sslcert": "PGSSLCERT",
    "sslkey": "PGSSLKEY",
    "sslcrl": "PGSSLCRL",
    "sslcrldir": "PGSSLCRLDIR",
    "ssl_min_protocol_version": "PGSSLMINPROTOCOLVERSION",
    "ssl_max_protocol_version": "PGSSLMAXPROTOCOLVERSION",
    "sslnegotiation": "PGSSLNEGOTIATION",
    "sslcertmode": "PGSSLCERTMODE",
    "channel_binding": "PGCHANNELBINDING",
    "target_session_attrs": "PGTARGETSESSIONATTRS",
    "gssencmode": "PGGSSENCMODE",
    "krbsrvname": "PGKRBSRVNAME",
    "gsslib": "PGGSSLIB",
    "require_auth": "PGREQUIREAUTH",
}


class RecoveryError(ValueError):
    """Fixed safe code. No underlying stderr, database URL, rows or credentials."""


class Manifest(Contract):
    format_version: Literal[1] = 1
    backup_id: UUID
    created_at: datetime
    pg_major: int
    schema_version: int
    schema_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_identity: str = Field(pattern=r"^[a-f0-9]{64}$")
    dump_file: Literal["database.dump"] = "database.dump"
    dump_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    dump_bytes: int = Field(gt=0)
    fingerprints: dict[str, str]
    state: Literal["candidate"] = "candidate"


@dataclass(frozen=True)
class DisposableTarget:
    connection: SecretStr
    name: str
    oid: int
    nonce: UUID


def tables(c):
    return [
        a + "." + b
        for a, b in c.execute(
            "SELECT table_schema,table_name FROM information_schema.tables "
            "WHERE table_type='BASE TABLE' AND table_schema NOT IN ('pg_catalog','information_schema') "
            "ORDER BY table_schema,table_name"
        ).fetchall()
    ]


def identity(c):
    value = c.execute(
        "SELECT current_database(),oid,inet_server_port() FROM pg_database "
        "WHERE datname=current_database()"
    ).fetchone()
    return hashlib.sha256(json.dumps(value, default=str).encode()).hexdigest()


def fingerprints(c):
    found = set(tables(c)) - {"public.pao_restore_guard"}
    if not found <= ALLOWED:
        raise RecoveryError("unknown_application_tables")
    if inspect_schema(c).status != "compatible":
        raise RecoveryError("schema_incompatible")
    validate_task_data(c)
    rag_tables = {name for name in found if name.startswith("pao_rag.")}
    if rag_tables:
        if rag_tables != RAG_TABLES:
            raise RecoveryError("rag_schema_incompatible")
        verify_rag_schema(c)
    passage_tables = {name for name in found if name.startswith("pao_passages.")}
    if passage_tables:
        if passage_tables != PASSAGE_TABLES:
            raise RecoveryError("passage_schema_incompatible")
        verify_passage_schema(c)
    attachment_tables = {name for name in found if name.startswith("pao_attachment_evidence.")}
    if attachment_tables:
        if attachment_tables != ATTACHMENT_TABLES:
            raise RecoveryError("attachment_schema_incompatible")
        verify_attachment_schema(c)
    intake_tables = {name for name in found if name.startswith("pao_intake.")}
    if intake_tables:
        if intake_tables != INTAKE_TABLES:
            raise RecoveryError("intake_schema_incompatible")
        verify_intake_schema(c)
    knowledge_tables = {name for name in found if name.startswith("pao_knowledge.")}
    if knowledge_tables:
        if knowledge_tables != {
            "pao_knowledge.migrations",
            "pao_knowledge.documents",
            "pao_knowledge.inventories",
        }:
            raise RecoveryError("knowledge_schema_incompatible")
        verify_knowledge_schema(c)
    export_tables = {name for name in found if name.startswith("pao_export.")}
    if export_tables:
        if export_tables != {"pao_export.migrations", "pao_export.jobs"}:
            raise RecoveryError("export_schema_incompatible")
        verify_export_schema(c)
    if "pao_chat.migrations" in found and c.execute(
        "SELECT version,checksum FROM pao_chat.migrations ORDER BY version"
    ).fetchall() != [(1, CHAT_CHECKSUM)]:
        raise RecoveryError("chat_schema_incompatible")
    if "pao_chat.migrations" in found:
        verify_chat_shape(c)
    result = {}
    for name in sorted(found):
        namespace, table = name.split(".")
        digest = hashlib.sha256()
        for (value,) in c.execute(
            sql.SQL("SELECT to_jsonb(t) FROM {}.{} t ORDER BY to_jsonb(t)::text").format(
                sql.Identifier(namespace), sql.Identifier(table)
            )
        ):
            digest.update(json.dumps(value, sort_keys=True, separators=(",", ":")).encode() + b"\n")
        result[name] = digest.hexdigest()
    return result


def file_digest(path: Path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sync_directory(path: Path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class Recovery:
    def __init__(self, root: Path, *, dump="pg_dump", restore="pg_restore", timeout=300):
        if (
            not root.is_absolute()
            or root.is_symlink()
            or in_source_tree(root)
            or not 1 <= timeout <= 600
        ):
            raise RecoveryError("invalid_backup_root")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name != "nt" and (root.stat().st_mode & 0o077 or root.stat().st_uid != os.getuid()):
            raise RecoveryError("backup_root_permissions")
        self.root, self.dump, self.restore, self.timeout = root.resolve(), dump, restore, timeout

    def run(self, command, *, env=None):
        try:
            result = subprocess.run(
                command, env=env, capture_output=True, timeout=self.timeout, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            raise RecoveryError("backup_process_failed") from None
        if result.returncode:
            raise RecoveryError("backup_process_failed")
        return result.stdout

    def check_versions(self, c):
        major = int(c.execute("SHOW server_version_num").fetchone()[0]) // 10000
        for command in (self.dump, self.restore):
            match = re.search(rb"PostgreSQL\) (\d+)", self.run([command, "--version"]))
            if match is None or int(match[1]) != major:
                raise RecoveryError("postgres_client_mismatch")
        return major

    @contextmanager
    def snapshot(self, dsn: str):
        # Acquire the session lock BEFORE establishing the repeatable-read snapshot. Otherwise
        # a migration committed while waiting for the lock could leave metadata on an old view.
        with connect(dsn, autocommit=True) as c:
            c.execute("SELECT pg_advisory_lock_shared(%s)", (SCHEMA_LOCK,))
            try:
                with c.transaction():
                    c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                    yield c
            finally:
                c.execute("SELECT pg_advisory_unlock_shared(%s)", (SCHEMA_LOCK,))

    @contextmanager
    def credentials(self, dsn: str):
        """Pass a temporary mode-600 pgpass FILE, never a password in argv or diagnostics."""
        values = conninfo_to_dict(dsn)
        supported = {"host", "port", "dbname", "user", "password", *CONNECTION_ENV}
        if (
            set(values) - supported
            or any(key not in values for key in ("host", "port", "dbname", "user"))
            or "PGSSLPASSWORD" in os.environ
        ):
            raise RecoveryError("unsupported_connection_options")
        allowed = {
            key: values.get(key, default)
            for key, default in (
                ("host", "127.0.0.1"),
                ("port", "5432"),
                ("dbname", ""),
                ("user", ""),
            )
        }
        if any(not value or any(ch in value for ch in "\r\n") for value in allowed.values()):
            raise RecoveryError("invalid_connection_handle")
        password = values.get("password", "")
        if any(ch in password for ch in "\r\n"):
            raise RecoveryError("invalid_connection_handle")
        with tempfile.TemporaryDirectory(prefix="pgpass-", dir=self.root) as folder:
            path = Path(folder) / "pgpass"
            escape = lambda s: s.replace("\\", "\\\\").replace(":", "\\:")
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as handle:
                handle.write(
                    ":".join(escape(allowed[k]) for k in ("host", "port", "dbname", "user"))
                    + ":"
                    + escape(password)
                    + "\n"
                )
            # Preserve security policy from libpq's environment, then give explicit connection
            # file settings precedence. Unsupported file options fail rather than disappear.
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith("PG") or k in CONNECTION_ENV.values()
            }
            env.update(
                {variable: values[key] for key, variable in CONNECTION_ENV.items() if key in values}
            )
            env.update(
                PGHOST=allowed["host"],
                PGPORT=allowed["port"],
                PGDATABASE=allowed["dbname"],
                PGUSER=allowed["user"],
            )
            env.update(PGPASSFILE=str(path), PGCONNECT_TIMEOUT="5", PGCLIENTENCODING="UTF8")
            yield env

    def backup(self, dsn: str) -> Path:
        backup_id = uuid4()
        folder = self.root / str(backup_id)
        folder.mkdir(mode=0o700)
        partial = folder / "database.partial"
        fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        with self.snapshot(dsn) as c:
            state = inspect_schema(c)
            expected = fingerprints(c)
            major = self.check_versions(c)
            snapshot = c.execute("SELECT pg_export_snapshot()").fetchone()[0]
            with self.credentials(dsn) as env:
                self.run(
                    [
                        self.dump,
                        "--format=custom",
                        "--no-owner",
                        "--no-acl",
                        "--snapshot=" + snapshot,
                        "--file",
                        str(partial),
                    ],
                    env=env,
                )
            self.run([self.restore, "--list", str(partial)])
            manifest = Manifest(
                backup_id=backup_id,
                created_at=datetime.now(UTC),
                pg_major=major,
                schema_version=state.version,
                schema_digest=state.digest,
                source_identity=identity(c),
                dump_bytes=partial.stat().st_size,
                dump_sha256=file_digest(partial),
                fingerprints=expected,
            )
        with partial.open("rb") as handle:
            os.fsync(handle.fileno())
        partial.rename(folder / "database.dump")
        fd = os.open(folder / "manifest.partial", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(manifest.model_dump_json())
            handle.flush()
            os.fsync(handle.fileno())
        (folder / "manifest.partial").rename(folder / "manifest.json")
        sync_directory(folder)
        sync_directory(self.root)
        return folder

    def read_backup(self, folder: Path):
        if (
            folder.is_symlink()
            or folder.resolve().parent != self.root
            or str(UUID(folder.name)) != folder.name
        ):
            raise RecoveryError("invalid_backup_reference")
        path, archive = folder / "manifest.json", folder / "database.dump"
        if path.is_symlink() or archive.is_symlink() or path.stat().st_size > 32768:
            raise RecoveryError("invalid_backup_reference")
        manifest = Manifest.model_validate_json(path.read_text())
        if (
            str(manifest.backup_id) != folder.name
            or not set(manifest.fingerprints) <= ALLOWED
            or any(not re.fullmatch("[a-f0-9]{64}", v) for v in manifest.fingerprints.values())
            or archive.stat().st_size != manifest.dump_bytes
            or file_digest(archive) != manifest.dump_sha256
        ):
            raise RecoveryError("backup_invalid")
        return manifest, archive

    def provision_target(self, admin_dsn: str) -> DisposableTarget:
        name, nonce = "pao_restore_" + uuid4().hex, uuid4()
        with connect(admin_dsn, autocommit=True) as c:
            c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        dsn = make_conninfo(admin_dsn, dbname=name)
        with connect(dsn) as c:
            c.execute("CREATE TABLE pao_restore_guard(nonce uuid PRIMARY KEY)")
            c.execute("INSERT INTO pao_restore_guard VALUES (%s)", (nonce,))
            oid = c.execute(
                "SELECT oid FROM pg_database WHERE datname=current_database()"
            ).fetchone()[0]
        return DisposableTarget(SecretStr(dsn), name, oid, nonce)

    def verify_target(self, target: DisposableTarget, *, empty: bool):
        if not isinstance(target, DisposableTarget) or not re.fullmatch(
            "pao_restore_[a-f0-9]{32}", target.name
        ):
            raise RecoveryError("target_not_disposable")
        with connect(target.connection.get_secret_value()) as c:
            actual = c.execute(
                "SELECT datname,oid FROM pg_database WHERE datname=current_database()"
            ).fetchone()
            if actual != (target.name, target.oid) or c.execute(
                "SELECT nonce FROM pao_restore_guard"
            ).fetchall() != [(target.nonce,)]:
                raise RecoveryError("target_not_disposable")
            if empty and tables(c) != ["public.pao_restore_guard"]:
                raise RecoveryError("target_not_empty")
            if empty:
                extra = c.execute(
                    "SELECT 1 FROM pg_class r JOIN pg_namespace n ON n.oid=r.relnamespace "
                    "WHERE n.nspname='public' AND r.relname NOT IN "
                    "('pao_restore_guard','pao_restore_guard_pkey') UNION ALL "
                    "SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
                    "WHERE n.nspname='public' UNION ALL SELECT 1 FROM pg_namespace "
                    "WHERE nspname NOT IN ('public','information_schema') "
                    "AND nspname NOT LIKE 'pg_%' LIMIT 1"
                ).fetchone()
                if extra:
                    raise RecoveryError("target_not_empty")

    def restore_disposable(self, folder: Path, target: DisposableTarget):
        manifest, archive = self.read_backup(folder)
        self.verify_target(target, empty=True)
        dsn = target.connection.get_secret_value()
        with connect(dsn) as c:
            if identity(c) == manifest.source_identity:
                raise RecoveryError("source_equals_target")
            if self.check_versions(c) != manifest.pg_major:
                raise RecoveryError("postgres_client_mismatch")
        with self.credentials(dsn) as env:
            self.run(
                [
                    self.restore,
                    "--exit-on-error",
                    "--single-transaction",
                    "--no-owner",
                    "--no-acl",
                    "--dbname",
                    target.name,
                    str(archive),
                ],
                env=env,
            )
        with connect(dsn) as c:
            state = inspect_schema(c)
            if (
                state.version != manifest.schema_version
                or state.digest != manifest.schema_digest
                or fingerprints(c) != manifest.fingerprints
            ):
                raise RecoveryError("restore_validation_failed")
        return {
            "status": "verified",
            "backup_id": str(manifest.backup_id),
            "tables_verified": len(manifest.fingerprints),
            "scope": "database_only",
        }

    def drop_target(self, admin_dsn: str, target: DisposableTarget):
        self.verify_target(target, empty=False)
        # Validate the same guard through the administrative cluster connection before deleting.
        # A caller cannot substitute a different cluster's admin handle with a same-named DB.
        local = DisposableTarget(
            SecretStr(make_conninfo(admin_dsn, dbname=target.name)),
            target.name,
            target.oid,
            target.nonce,
        )
        self.verify_target(local, empty=False)
        with connect(admin_dsn, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(target.name)))
