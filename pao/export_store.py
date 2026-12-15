"""Orin-owned export leases and receipts. Explicit migration; never a chat tool."""

import hashlib
import json
import os
import stat
import tempfile
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

from pao.chat_config import in_source_tree
from pao.export_gate import (
    CorpusRequest,
    ExportGateError,
    ExportManifest,
    ExportPolicy,
    ExportRequest,
    parse_export_request,
    verify_export,
)
from pao.schema import SCHEMA_LOCK, connect

SQL = """
CREATE SCHEMA pao_export;
REVOKE ALL ON SCHEMA pao_export FROM PUBLIC;
CREATE TABLE pao_export.migrations(version integer PRIMARY KEY, checksum text NOT NULL);
CREATE TABLE pao_export.jobs(
 id uuid PRIMARY KEY, idempotency_key text UNIQUE NOT NULL,
 request jsonb NOT NULL, state text NOT NULL CHECK(state IN ('queued','leased','cancelled','accepted')),
 lease_until timestamptz, receipt jsonb, events jsonb NOT NULL
);
"""
CHECKSUM = hashlib.sha256(SQL.encode()).hexdigest()


def verify_export_schema(c):
    if c.execute("SELECT to_regclass('pao_export.migrations')").fetchone()[0] is None:
        raise ExportGateError("export_schema_uninitialized")
    if c.execute(
        "SELECT version,checksum FROM pao_export.migrations ORDER BY version"
    ).fetchall() != [(1, CHECKSUM)]:
        raise ExportGateError("export_schema_incompatible")
    columns = c.execute(
        "SELECT column_name,data_type,is_nullable FROM information_schema.columns "
        "WHERE table_schema='pao_export' AND table_name='jobs' ORDER BY ordinal_position"
    ).fetchall()
    if columns != [
        ("id", "uuid", "NO"),
        ("idempotency_key", "text", "NO"),
        ("request", "jsonb", "NO"),
        ("state", "text", "NO"),
        ("lease_until", "timestamp with time zone", "YES"),
        ("receipt", "jsonb", "YES"),
        ("events", "jsonb", "NO"),
    ]:
        raise ExportGateError("export_schema_incompatible")
    constraints = set(
        c.execute(
            "SELECT contype,pg_get_constraintdef(oid),convalidated FROM pg_constraint "
            "WHERE conrelid=to_regclass('pao_export.jobs')"
        ).fetchall()
    )
    if constraints != {
        ("p", "PRIMARY KEY (id)", True),
        ("u", "UNIQUE (idempotency_key)", True),
        (
            "c",
            "CHECK ((state = ANY (ARRAY['queued'::text, 'leased'::text, 'cancelled'::text, 'accepted'::text])))",
            True,
        ),
    }:
        raise ExportGateError("export_schema_incompatible")


def private_root(root: Path) -> Path:
    if not root.is_absolute() or root.is_symlink() or in_source_tree(root):
        raise ExportGateError("export_private_root_required")
    resolved = root.resolve()
    if root != resolved:
        raise ExportGateError("export_private_root_required")
    info = root.stat()
    if not stat.S_ISDIR(info.st_mode):
        raise ExportGateError("export_private_root_required")
    if os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise ExportGateError("export_private_root_permissions")
    return resolved


def sync_directory(path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def publish(root, manifest, payloads):
    """Caller holds row lock; private root has no untrusted filesystem writers.

    Publication precedes DB commit. A crash can leave an unreferenced archive; an exact
    digest retry reconciles it. Never overwrite a different archive, never delete originals.
    """
    root = private_root(root)
    target = root / str(manifest.request.batch_id)
    canonical = manifest.model_dump_json().encode()
    if target.exists() or target.is_symlink():
        if target.is_symlink() or (target / "manifest.json").is_symlink():
            raise ExportGateError("export_archive_conflict")
        if (target / "manifest.json").read_bytes() != canonical:
            raise ExportGateError("export_archive_conflict")
        for name, content in payloads.items():
            path = target / "files" / name
            if any(p.is_symlink() for p in (path, *path.parents)):
                raise ExportGateError("export_archive_conflict")
            if path.read_bytes() != content:
                raise ExportGateError("export_archive_conflict")
        # A prior process may have died after rename but before syncing this entry.
        # Reconciliation must establish durability, not just observe readable files.
        sync_directory(root)
        return
    staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=root))
    for name, content in {
        "manifest.json": canonical,
        **{"files/" + name: content for name, content in payloads.items()},
    }.items():
        path = staging / name
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with path.open("xb") as handle:
            os.chmod(path, 0o600)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    for directory, _, _ in os.walk(staging, topdown=False):
        sync_directory(directory)
    os.rename(staging, target)
    sync_directory(root)


class ExportStore:
    def __init__(self, dsn: str, archive: Path, inventory=None):
        self.dsn, self.archive = dsn, archive
        self.inventory = inventory

    @contextmanager
    def connection(self):
        with connect(self.dsn) as c:
            c.execute("SELECT pg_advisory_xact_lock_shared(%s)", (SCHEMA_LOCK,))
            verify_export_schema(c)
            yield c

    def initialize(self):
        private_root(self.archive)
        with connect(self.dsn) as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            if not c.execute(
                "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='pao_export')"
            ).fetchone()[0]:
                c.execute(SQL)
                c.execute("INSERT INTO pao_export.migrations VALUES(1,%s)", (CHECKSUM,))
            verify_export_schema(c)

    def enqueue(
        self, policy: ExportPolicy, key: str, batch_index: int | None = None, attempt: int = 1
    ):
        if not 1 <= len(key) <= 128 or type(attempt) is not int or not 1 <= attempt <= 3:
            raise ExportGateError("export_invalid_key")
        with self.connection() as c:
            now = c.execute("SELECT clock_timestamp()").fetchone()[0]
            extra = {}
            request_type = ExportRequest
            if batch_index is not None:
                if self.inventory is None or policy.corpus_inventory_sha256 is None:
                    raise ExportGateError("corpus_inventory_required")
                if not 0 <= batch_index < len(self.inventory.groups()):
                    raise ExportGateError("corpus_batch_invalid")
                request_type = CorpusRequest
                extra = {
                    "batch_index": batch_index,
                    "inventory_sha256": policy.corpus_inventory_sha256,
                }
            elif self.inventory is not None:
                raise ExportGateError("corpus_batch_required")
            request = request_type(
                job_id=uuid4(),
                batch_id=uuid4(),
                binding=policy.binding,
                policy_version=policy.version,
                lease_fence=attempt,
                deadline=min(now + timedelta(hours=1), policy.expires_at),
                **extra,
            )
            from pao.export_gate import authorize_export

            authorize_export(request, policy, current_fence=attempt, now=now)
            c.execute(
                "INSERT INTO pao_export.jobs VALUES(%s,%s,%s::jsonb,'queued',NULL,NULL,'[]') "
                "ON CONFLICT(idempotency_key) DO NOTHING",
                (request.job_id, key, request.model_dump_json()),
            )
            row = c.execute(
                "SELECT request FROM pao_export.jobs WHERE idempotency_key=%s", (key,)
            ).fetchone()
            old = parse_export_request(json.dumps(row[0]))
            if old.binding != policy.binding or old.policy_version != policy.version:
                raise ExportGateError("export_idempotency_conflict")
            if getattr(old, "batch_index", None) != batch_index or old.lease_fence != attempt:
                raise ExportGateError("export_idempotency_conflict")
            return old

    def queue_corpus(self, policy, *, retry_failed=False):
        if self.inventory is None or policy.corpus_inventory_sha256 is None:
            raise ExportGateError("corpus_inventory_required")
        pending = []
        accepted_count = blocked = cancelled = 0
        with self.connection() as c:
            c.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                (policy.corpus_inventory_sha256,),
            )
            now = c.execute("SELECT clock_timestamp()").fetchone()[0]
            rows = c.execute(
                "SELECT request,state,lease_until FROM pao_export.jobs "
                "WHERE request->>'inventory_sha256'=%s FOR UPDATE",
                (policy.corpus_inventory_sha256,),
            ).fetchall()
            grouped = {}
            for body, state, lease_until in rows:
                request = parse_export_request(json.dumps(body))
                grouped.setdefault(request.batch_index, []).append((request, state, lease_until))
            for index in range(len(self.inventory.groups())):
                attempts = grouped.get(index, [])
                if any(state == "accepted" for _, state, _ in attempts):
                    accepted_count += 1
                    continue
                live = [(r, s, lease) for r, s, lease in attempts if s != "cancelled"]
                if any(
                    r.deadline > now
                    and r.binding == policy.binding
                    and r.policy_version == policy.version
                    and (s == "queued" or (s == "leased" and lease and lease > now))
                    for r, s, lease in live
                ):
                    continue
                if attempts and not retry_failed:
                    blocked += 1
                    continue
                if len(attempts) >= 3:
                    raise ExportGateError("corpus_retries_exhausted")
                for request, state, _ in live:
                    c.execute(
                        "UPDATE pao_export.jobs SET state='cancelled',events=events || "
                        "'[\"cancelled\"]'::jsonb WHERE id=%s",
                        (request.job_id,),
                    )
                    cancelled += 1
                pending.append((index, len(attempts) + 1))
        # Stable keys make concurrent operator runs converge without duplicating attempts.
        for index, attempt in pending:
            self.enqueue(
                policy, f"corpus-{policy.corpus_inventory_sha256}-{index}-{attempt}", index, attempt
            )
        return {
            "code": "corpus_queue_blocked" if blocked else "corpus_queued",
            "batches": len(self.inventory.groups()),
            "queued": len(pending),
            "already_accepted": accepted_count,
            "blocked": blocked,
            "cancelled": cancelled,
        }

    def claim(self, policy: ExportPolicy):
        with self.connection() as c:
            # One enrolled profile/worker may not run overlapping jobs, even after disconnect.
            c.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (policy.binding.worker_id,)
            )
            rows = c.execute(
                "SELECT request,state FROM pao_export.jobs "
                "ORDER BY (request->>'batch_index')::integer NULLS LAST FOR UPDATE"
            ).fetchall()
            for body, state in rows:
                request = parse_export_request(json.dumps(body))
                if request.binding.worker_id == policy.binding.worker_id and state == "leased":
                    return None  # explicit cancellation required after expiry; never auto replay
            for body, state in rows:
                request = parse_export_request(json.dumps(body))
                if state != "queued" or request.binding != policy.binding:
                    continue
                from pao.export_gate import authorize_export

                now = c.execute("SELECT clock_timestamp()").fetchone()[0]
                authorize_export(request, policy, current_fence=request.lease_fence, now=now)
                c.execute(
                    "UPDATE pao_export.jobs SET state='leased',lease_until=%s,"
                    "events=events || '[\"claimed\"]'::jsonb WHERE id=%s",
                    (min(now + timedelta(seconds=90), request.deadline), request.job_id),
                )
                return request
            return None

    def locked(self, c, job_id, worker_id):
        row = c.execute(
            "SELECT request,state,lease_until,receipt FROM pao_export.jobs WHERE id=%s FOR UPDATE",
            (job_id,),
        ).fetchone()
        if not row:
            raise ExportGateError("export_job_unknown")
        request = parse_export_request(json.dumps(row[0]))
        if request.binding.worker_id != worker_id:
            raise ExportGateError("export_worker_mismatch")
        return request, *row[1:]

    def active(self, c, request, state, lease_until, policy):
        from pao.export_gate import authorize_export

        now = c.execute("SELECT clock_timestamp()").fetchone()[0]
        authorize_export(request, policy, current_fence=request.lease_fence, now=now)
        if state != "leased" or lease_until is None or now >= lease_until:
            raise ExportGateError("export_lease_inactive")
        return now

    def heartbeat(self, job_id: UUID, policy: ExportPolicy):
        with self.connection() as c:
            request, state, lease_until, _ = self.locked(c, job_id, policy.binding.worker_id)
            now = self.active(c, request, state, lease_until, policy)
            c.execute(
                "UPDATE pao_export.jobs SET lease_until=%s WHERE id=%s",
                (
                    min(now + timedelta(seconds=90), request.deadline),
                    job_id,
                ),
            )

    def cancel(self, job_id: UUID, worker_id: str):
        with self.connection() as c:
            _, state, _, _ = self.locked(c, job_id, worker_id)
            if state == "accepted":
                raise ExportGateError("export_already_accepted")
            c.execute(
                "UPDATE pao_export.jobs SET state='cancelled',events=events || "
                "'[\"cancelled\"]'::jsonb WHERE id=%s",
                (job_id,),
            )

    def receipt(self, job_id: UUID, worker_id: str):
        with self.connection() as c:
            return self.locked(c, job_id, worker_id)[3]

    def status(self, job_id: UUID, worker_id: str):
        with self.connection() as c:
            request, state, lease_until, receipt = self.locked(c, job_id, worker_id)
            return {
                "job_id": str(request.job_id),
                "state": state,
                "lease_until": lease_until.isoformat() if lease_until else None,
                "archive_verified": receipt is not None,
                "coverage": "local_snapshot_only" if receipt else None,
            }

    def accept(self, manifest: ExportManifest, payloads: dict[str, bytes], policy: ExportPolicy):
        with self.connection() as c:
            request, state, lease_until, receipt = self.locked(
                c,
                manifest.request.job_id,
                policy.binding.worker_id,
            )
            # Reconcile accepted batches without re-executing export, even after policy expiry.
            if receipt:
                if (
                    hashlib.sha256(manifest.model_dump_json().encode()).hexdigest()
                    != receipt["manifest_sha256"]
                ):
                    raise ExportGateError("export_archive_conflict")
                return receipt
            now = self.active(c, request, state, lease_until, policy)
            evidence = verify_export(
                manifest,
                payloads,
                expected_request=request,
                policy=policy,
                current_fence=request.lease_fence,
                now=now,
            )
            from pao.corpus import validate_corpus_batch

            if (
                isinstance(request, CorpusRequest)
                and request.inventory_sha256 != policy.corpus_inventory_sha256
            ):
                raise ExportGateError("corpus_inventory_mismatch")
            validate_corpus_batch(manifest, payloads, self.inventory)
            publish(self.archive, manifest, payloads)
            # Recheck deadline/lease after durable I/O; never acknowledge stale completion.
            self.active(c, request, state, lease_until, policy)
            receipt = {
                **evidence.model_dump(mode="json"),
                "archive_id": str(request.batch_id),
                "coverage": "local_snapshot_only",
            }
            c.execute(
                "UPDATE pao_export.jobs SET state='accepted',receipt=%s::jsonb,"
                "events=events || '[\"accepted\"]'::jsonb WHERE id=%s",
                (json.dumps(receipt), request.job_id),
            )
        return receipt
