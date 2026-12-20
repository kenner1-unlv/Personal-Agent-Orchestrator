"""Orin-authoritative standing-scope delta intake; no model or document grants authority."""

import hashlib
import json
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid5

from pao.corpus import CorpusInventory
from pao.export_gate import (
    ExportBinding,
    ExportManifest,
    ExportPolicy,
    ExportRequest,
    verify_export,
)
from pao.export_store import private_root, publish
from pao.intake_models import (
    FolderGrant,
    FolderNotice,
    IntakeError,
    authorize,
    content_key,
    inventory_sha,
)
from pao.knowledge import KnowledgeStore, Source
from pao.schema import SCHEMA_LOCK, connect

SQL = """
CREATE SCHEMA pao_intake;
REVOKE ALL ON SCHEMA pao_intake FROM PUBLIC;
CREATE TABLE pao_intake.migrations(version integer PRIMARY KEY,checksum text NOT NULL);
CREATE TABLE pao_intake.folders(grant_id uuid PRIMARY KEY,scope_sha256 text NOT NULL,snapshot_sha256 text NOT NULL);
CREATE TABLE pao_intake.snapshots(
 sha256 text NOT NULL,grant_id uuid NOT NULL REFERENCES pao_intake.folders(grant_id),
 inventory jsonb NOT NULL,sources jsonb NOT NULL,PRIMARY KEY(grant_id,sha256)
);
CREATE TABLE pao_intake.notices(
 id text PRIMARY KEY,grant_id uuid NOT NULL REFERENCES pao_intake.folders(grant_id),
 scope_sha256 text NOT NULL,body jsonb NOT NULL,delta jsonb NOT NULL,
 state text NOT NULL CHECK(state IN ('receiving','ready','observed','cancelled')),
 deadline timestamptz NOT NULL,receipt jsonb,events jsonb NOT NULL
);
CREATE TABLE pao_intake.artifacts(
 grant_id uuid NOT NULL REFERENCES pao_intake.folders(grant_id),relative text NOT NULL,
 sha256 text NOT NULL,size bigint NOT NULL,source jsonb NOT NULL,
 PRIMARY KEY(grant_id,relative,sha256)
);
CREATE TABLE pao_intake.batches(
 notice_id text NOT NULL REFERENCES pao_intake.notices(id),batch_index integer NOT NULL,
 manifest jsonb NOT NULL,receipt jsonb NOT NULL,PRIMARY KEY(notice_id,batch_index)
);
ALTER TABLE pao_intake.folders ADD CONSTRAINT folders_snapshot_fkey
 FOREIGN KEY(grant_id,snapshot_sha256) REFERENCES pao_intake.snapshots(grant_id,sha256)
 DEFERRABLE INITIALLY DEFERRED;
"""
CHECKSUM = hashlib.sha256(SQL.encode()).hexdigest()
TABLES = {
    "pao_intake." + name
    for name in ("migrations", "folders", "snapshots", "notices", "artifacts", "batches")
}


def verify_intake_schema(c):
    if c.execute("SELECT to_regclass('pao_intake.migrations')").fetchone()[0] is None:
        raise IntakeError("intake_schema_uninitialized")
    if c.execute(
        "SELECT version,checksum FROM pao_intake.migrations ORDER BY version"
    ).fetchall() != [(1, CHECKSUM)]:
        raise IntakeError("intake_schema_incompatible")
    expected = {
        "migrations": [("version", "integer", "NO"), ("checksum", "text", "NO")],
        "folders": [
            ("grant_id", "uuid", "NO"),
            ("scope_sha256", "text", "NO"),
            ("snapshot_sha256", "text", "NO"),
        ],
        "snapshots": [
            ("sha256", "text", "NO"),
            ("grant_id", "uuid", "NO"),
            ("inventory", "jsonb", "NO"),
            ("sources", "jsonb", "NO"),
        ],
        "notices": [
            ("id", "text", "NO"),
            ("grant_id", "uuid", "NO"),
            ("scope_sha256", "text", "NO"),
            ("body", "jsonb", "NO"),
            ("delta", "jsonb", "NO"),
            ("state", "text", "NO"),
            ("deadline", "timestamp with time zone", "NO"),
            ("receipt", "jsonb", "YES"),
            ("events", "jsonb", "NO"),
        ],
        "artifacts": [
            ("grant_id", "uuid", "NO"),
            ("relative", "text", "NO"),
            ("sha256", "text", "NO"),
            ("size", "bigint", "NO"),
            ("source", "jsonb", "NO"),
        ],
        "batches": [
            ("notice_id", "text", "NO"),
            ("batch_index", "integer", "NO"),
            ("manifest", "jsonb", "NO"),
            ("receipt", "jsonb", "NO"),
        ],
    }
    primary = {
        "migrations": "version",
        "folders": "grant_id",
        "snapshots": "grant_id, sha256",
        "notices": "id",
        "artifacts": "grant_id, relative, sha256",
        "batches": "notice_id, batch_index",
    }
    for table, columns in expected.items():
        actual = c.execute(
            "SELECT column_name,data_type,is_nullable FROM information_schema.columns "
            "WHERE table_schema='pao_intake' AND table_name=%s ORDER BY ordinal_position",
            (table,),
        ).fetchall()
        if actual != columns:
            raise IntakeError("intake_schema_incompatible")
        if c.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid=to_regclass(%s) AND contype='p'",
            ("pao_intake." + table,),
        ).fetchall() != [("PRIMARY KEY (" + primary[table] + ")",)]:
            raise IntakeError("intake_schema_incompatible")
        wanted = {("p", "PRIMARY KEY (" + primary[table] + ")", True)}
        if table in {"snapshots", "notices", "artifacts"}:
            wanted.add(
                ("f", "FOREIGN KEY (grant_id) REFERENCES pao_intake.folders(grant_id)", True)
            )
        if table == "folders":
            wanted.add(
                (
                    "f",
                    "FOREIGN KEY (grant_id, snapshot_sha256) REFERENCES pao_intake.snapshots(grant_id, sha256) DEFERRABLE INITIALLY DEFERRED",
                    True,
                )
            )
        if table == "batches":
            wanted.add(("f", "FOREIGN KEY (notice_id) REFERENCES pao_intake.notices(id)", True))
        if table == "notices":
            wanted.add(
                (
                    "c",
                    "CHECK ((state = ANY (ARRAY['receiving'::text, 'ready'::text, 'observed'::text, 'cancelled'::text])))",
                    True,
                )
            )
        actual_constraints = set(
            c.execute(
                "SELECT contype,pg_get_constraintdef(oid),convalidated FROM pg_constraint "
                "WHERE conrelid=to_regclass(%s)",
                ("pao_intake." + table,),
            ).fetchall()
        )
        if actual_constraints != wanted:
            raise IntakeError("intake_schema_incompatible")


def _inventory(data):
    return CorpusInventory.model_validate_json(json.dumps(data))


def _pointer(item, value):
    pointer = Source.model_validate_json(json.dumps(value)).model_dump(mode="json")
    if (pointer["filename"], pointer["sha256"], pointer["size"]) != (
        item.name,
        item.sha256,
        item.size,
    ):
        raise IntakeError("intake_catalog_conflict")
    return pointer


def _binding(grant):
    return ExportBinding(
        worker_id=grant.worker_id,
        profile_id=grant.profile_id,
        scope_id=grant.grant_id.hex,
        exporter_sha256="0" * 64,
        configuration_sha256=grant.configuration_sha256,
    )


def batch_request(grant, notice, index, deadline):
    namespace = UUID(notice.notice_id()[:32])
    return ExportRequest(
        job_id=uuid5(namespace, "intake-notice"),
        batch_id=uuid5(namespace, f"batch-{index}"),
        binding=_binding(grant),
        policy_version=grant.version,
        lease_fence=1,
        deadline=deadline,
    )


class IntakeStore:
    def __init__(self, dsn: str, archive: Path, grant_loader):
        self.dsn, self.archive, self.grant_loader = dsn, archive, grant_loader

    def grant(self):
        grant = self.grant_loader()
        if not isinstance(grant, FolderGrant):
            raise IntakeError("intake_grant_invalid")
        return grant

    @contextmanager
    def connection(self):
        with connect(self.dsn) as c:
            c.execute("SELECT pg_advisory_xact_lock_shared(%s)", (SCHEMA_LOCK,))
            verify_intake_schema(c)
            c.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,710093005))",
                (str(self.grant().grant_id),),
            )
            yield c

    def initialize(self):
        private_root(self.archive)
        with connect(self.dsn) as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            if not c.execute(
                "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='pao_intake')"
            ).fetchone()[0]:
                c.execute(SQL)
                c.execute("INSERT INTO pao_intake.migrations VALUES(1,%s)", (CHECKSUM,))
            verify_intake_schema(c)

    def _folder(self, c, grant):
        row = c.execute(
            "SELECT f.scope_sha256,f.snapshot_sha256,s.inventory,s.sources FROM pao_intake.folders f "
            "JOIN pao_intake.snapshots s ON s.sha256=f.snapshot_sha256 AND s.grant_id=f.grant_id "
            "WHERE f.grant_id=%s FOR UPDATE OF f",
            (grant.grant_id,),
        ).fetchone()
        if not row:
            raise IntakeError("intake_baseline_unseeded")
        if row[0] != grant.scope_sha256():
            raise IntakeError("intake_scope_changed")
        return row[1], _inventory(row[2]), row[3]

    def _authorize(self, c, notice):
        grant = self.grant()  # fresh trusted settings, never notice-supplied authority
        now = c.execute("SELECT clock_timestamp()").fetchone()[0]
        authorize(grant, notice, now)
        persisted = c.execute(
            "SELECT scope_sha256 FROM pao_intake.notices WHERE id=%s AND grant_id=%s",
            (notice.notice_id(), grant.grant_id),
        ).fetchone()
        if persisted and persisted[0] != grant.scope_sha256():
            raise IntakeError("intake_scope_changed")
        return grant, now

    def seed(self, baseline: CorpusInventory, baseline_sha: str, sources: dict):
        """Operator only: caller provides independently verified baseline receipt pointers."""
        grant = self.grant()
        if baseline.source_root != grant.source_root or inventory_sha(baseline) != baseline_sha:
            raise IntakeError("intake_baseline_mismatch")
        if KnowledgeStore(self.dsn).stats(baseline_sha)["state"] != "ready":
            raise IntakeError("intake_baseline_unindexed")
        by_relative = {}
        for item in baseline.files:
            candidates = [p for p in sources.get(item.message_id, []) if p["filename"] == item.name]
            if len(candidates) != 1:
                raise IntakeError("intake_baseline_incomplete")
            by_relative[item.relative] = _pointer(item, candidates[0])
        if (
            len(by_relative) > grant.max_inventory_files
            or len(by_relative) > grant.max_catalog_versions
        ):
            raise IntakeError("intake_catalog_quota_exceeded")
        with self.connection() as c:
            existing = c.execute(
                "SELECT scope_sha256,snapshot_sha256 FROM pao_intake.folders WHERE grant_id=%s FOR UPDATE",
                (grant.grant_id,),
            ).fetchone()
            if existing:
                if existing != (grant.scope_sha256(), baseline_sha):
                    raise IntakeError("intake_seed_conflict")
                return {"code": "intake_already_seeded", "files": len(baseline.files)}
            c.execute(
                "INSERT INTO pao_intake.folders VALUES(%s,%s,%s)",
                (grant.grant_id, grant.scope_sha256(), baseline_sha),
            )
            c.execute(
                "INSERT INTO pao_intake.snapshots VALUES(%s,%s,%s::jsonb,%s::jsonb)",
                (baseline_sha, grant.grant_id, baseline.model_dump_json(), json.dumps(by_relative)),
            )
            for item in baseline.files:
                c.execute(
                    "INSERT INTO pao_intake.artifacts VALUES(%s,%s,%s,%s,%s::jsonb)",
                    (
                        grant.grant_id,
                        item.relative,
                        item.sha256,
                        item.size,
                        json.dumps(by_relative[item.relative]),
                    ),
                )
        return {"code": "intake_seeded", "files": len(baseline.files)}

    def checkpoint(self):
        with self.connection() as c:
            # Lock acquisition may wait while the owner revokes scope. Scan admission
            # must use current trusted settings, not the pre-wait grant snapshot.
            grant = self.grant()
            now = c.execute("SELECT clock_timestamp()").fetchone()[0]
            if not grant.enabled or now >= grant.expires_at:
                raise IntakeError("intake_not_authorized")
            snapshot, _, _ = self._folder(c, grant)
            return {
                "snapshot_sha256": snapshot,
                "grant_id": str(grant.grant_id),
                "configuration_sha256": grant.configuration_sha256,
            }

    def _notice(self, c, notice_id, grant):
        row = c.execute(
            "SELECT body,delta,state,deadline,receipt,scope_sha256 FROM pao_intake.notices "
            "WHERE id=%s AND grant_id=%s FOR UPDATE",
            (notice_id, grant.grant_id),
        ).fetchone()
        if not row:
            return None
        notice = FolderNotice.model_validate_json(json.dumps(row[0]))
        if notice.notice_id() != notice_id or row[5] != grant.scope_sha256():
            raise IntakeError("intake_notice_scope_mismatch")
        return notice, _inventory(row[1]), row[2], row[3], row[4]

    def status(self, notice_id):
        grant = self.grant()
        with self.connection() as c:
            row = self._notice(c, notice_id, grant)
            if row is None:
                return {"state": "unknown", "notice_id": notice_id, "receipt": None}
            _, delta, state, deadline, receipt = row
            accepted = [
                r[0]
                for r in c.execute(
                    "SELECT batch_index FROM pao_intake.batches WHERE notice_id=%s ORDER BY batch_index",
                    (notice_id,),
                ).fetchall()
            ]
            return {
                "state": state,
                "notice_id": notice_id,
                "receipt": receipt,
                "accepted_batches": accepted,
                "batch_count": len(delta.groups()),
                "deadline": deadline.isoformat(),
            }

    def notice(self, notice: FolderNotice):
        notice_id = notice.notice_id()
        with self.connection() as c:
            grant, now = self._authorize(c, notice)
            previous = self._notice(c, notice_id, grant)
            if previous:
                return self._plan(c, notice_id, grant)
            snapshot, baseline, _ = self._folder(c, grant)
            if snapshot != notice.predecessor_sha256:
                raise IntakeError("intake_checkpoint_changed")
            if c.execute(
                "SELECT 1 FROM pao_intake.notices WHERE grant_id=%s AND state='receiving' LIMIT 1",
                (grant.grant_id,),
            ).fetchone():
                raise IntakeError("intake_previous_notice_incomplete")
            known = {f.relative: f for f in baseline.files}
            present = {f.relative: f for f in notice.inventory.files}
            if len(set(known) | set(present)) > grant.max_inventory_files:
                raise IntakeError("intake_catalog_quota_exceeded")
            changes = [
                f
                for f in notice.inventory.files
                if f.relative not in known or content_key(f) != content_key(known[f.relative])
            ]
            if (
                len(changes) > grant.max_changed_files
                or sum(f.size for f in changes) > grant.max_changed_bytes
            ):
                raise IntakeError("intake_delta_quota_exceeded")
            records = c.execute(
                "SELECT relative,sha256,size FROM pao_intake.artifacts WHERE grant_id=%s LIMIT %s",
                (grant.grant_id, grant.max_catalog_versions + 1),
            ).fetchall()
            if len(records) > grant.max_catalog_versions:
                raise IntakeError("intake_catalog_quota_exceeded")
            accepted = {(r[0], r[1], r[2]) for r in records}
            needed = tuple(f for f in changes if (f.relative, f.sha256, f.size) not in accepted)
            if len(records) + len(needed) > grant.max_catalog_versions:
                raise IntakeError("intake_catalog_quota_exceeded")
            delta = CorpusInventory(
                source_root=grant.source_root, incomplete_messages=0, files=needed
            )
            missing = len(set(known) - set(present))
            deadline = min(now + timedelta(seconds=grant.max_notice_seconds), grant.expires_at)
            receipt = None
            state = "receiving"
            if not changes:
                code = (
                    "incomplete_exports"
                    if notice.inventory.incomplete_messages
                    else "observed_source_gaps"
                    if missing
                    else "no_observed_changes"
                )
                state = "observed"
                receipt = {
                    "code": code,
                    "notice_id": notice_id,
                    "snapshot_sha256": snapshot,
                    "accepted_changed_files": 0,
                    "checkpoint_advanced": False,
                    "observed_missing_files": missing,
                    "incomplete_exports": notice.inventory.incomplete_messages,
                }
            c.execute(
                "INSERT INTO pao_intake.notices VALUES(%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s,%s::jsonb,'[\"noticed\"]')",
                (
                    notice_id,
                    grant.grant_id,
                    grant.scope_sha256(),
                    notice.model_dump_json(),
                    delta.model_dump_json(),
                    state,
                    deadline,
                    json.dumps(receipt) if receipt else None,
                ),
            )
            return self._plan(c, notice_id, grant)

    def _plan(self, c, notice_id, grant):
        notice, delta, state, deadline, receipt = self._notice(c, notice_id, grant)
        if state == "cancelled":
            raise IntakeError("intake_notice_cancelled")
        if receipt:
            return {"state": state, "notice_id": notice_id, "receipt": receipt, "requests": []}
        self._authorize(c, notice)
        now = c.execute("SELECT clock_timestamp()").fetchone()[0]
        if now >= deadline:
            raise IntakeError("intake_notice_expired")
        received = {
            r[0]
            for r in c.execute(
                "SELECT batch_index FROM pao_intake.batches WHERE notice_id=%s", (notice_id,)
            ).fetchall()
        }
        return {
            "state": state,
            "notice_id": notice_id,
            "receipt": None,
            "requests": [
                {
                    "index": i,
                    "request": batch_request(grant, notice, i, deadline).model_dump(mode="json"),
                    "files": [f.model_dump() for f in group],
                }
                for i, group in enumerate(delta.groups())
                if i not in received
            ],
        }

    def plan(self, notice_id):
        grant = self.grant()
        with self.connection() as c:
            if self._notice(c, notice_id, grant) is None:
                raise IntakeError("intake_notice_unknown")
            return self._plan(c, notice_id, grant)

    def accept(self, notice_id, index, manifest: ExportManifest, payloads):
        with self.connection() as c:
            grant = self.grant()
            row = self._notice(c, notice_id, grant)
            if row is None:
                raise IntakeError("intake_notice_unknown")
            notice, delta, state, deadline, _ = row
            grant, now = self._authorize(c, notice)
            self._folder(c, grant)
            if state != "receiving" or now >= deadline:
                raise IntakeError("intake_notice_inactive")
            groups = delta.groups()
            if type(index) is not int or not 0 <= index < len(groups):
                raise IntakeError("intake_batch_invalid")
            expected = batch_request(grant, notice, index, deadline)
            policy = ExportPolicy(
                binding=_binding(grant),
                version=grant.version,
                enabled=grant.enabled,
                expires_at=grant.expires_at,
                max_files=400,
                max_bytes=64 * 1024 * 1024,
            )
            evidence = verify_export(
                manifest,
                payloads,
                expected_request=expected,
                policy=policy,
                current_fence=1,
                now=now,
            )
            group = groups[index]
            if set(payloads) != {f"objects/{i:04d}" for i in range(len(group))}:
                raise IntakeError("intake_batch_membership_mismatch")
            for i, item in enumerate(group):
                content = payloads[f"objects/{i:04d}"]
                if len(content) != item.size or hashlib.sha256(content).hexdigest() != item.sha256:
                    raise IntakeError("intake_batch_membership_mismatch")
            prior = c.execute(
                "SELECT receipt FROM pao_intake.batches WHERE notice_id=%s AND batch_index=%s",
                (notice_id, index),
            ).fetchone()
            if prior:
                if prior[0]["manifest_sha256"] != evidence.manifest_sha256:
                    raise IntakeError("intake_batch_conflict")
                return prior[0]
            # Ordinary batches precede oversized singletons; receiver independently enforces order.
            accepted_count = c.execute(
                "SELECT count(*) FROM pao_intake.batches WHERE notice_id=%s", (notice_id,)
            ).fetchone()[0]
            if index != accepted_count:
                raise IntakeError("intake_batch_out_of_order")
            publish(self.archive, manifest, payloads)
            self._authorize(
                c, notice
            )  # revocation/expiry during filesystem I/O must stop acknowledgement
            if c.execute("SELECT clock_timestamp()").fetchone()[0] >= deadline:
                raise IntakeError("intake_notice_expired")
            receipt = {
                **evidence.model_dump(mode="json"),
                "archive_id": str(expected.batch_id),
                "notice_id": notice_id,
                "batch_index": index,
            }
            c.execute(
                "INSERT INTO pao_intake.batches VALUES(%s,%s,%s::jsonb,%s::jsonb)",
                (notice_id, index, manifest.model_dump_json(), json.dumps(receipt)),
            )
            for i, item in enumerate(group):
                pointer = {
                    "filename": item.name,
                    "sha256": item.sha256,
                    "size": item.size,
                    "archive_id": str(expected.batch_id),
                    "object_path": f"objects/{i:04d}",
                }
                c.execute(
                    "INSERT INTO pao_intake.artifacts VALUES(%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING",
                    (grant.grant_id, item.relative, item.sha256, item.size, json.dumps(pointer)),
                )
            c.execute(
                "UPDATE pao_intake.notices SET events=events || '[\"batch_accepted\"]'::jsonb WHERE id=%s",
                (notice_id,),
            )
        return receipt

    def cancel(self, notice_id):
        """Operator only. Preserve accepted files/receipts; never delete archives."""
        grant = self.grant()
        with self.connection() as c:
            row = self._notice(c, notice_id, grant)
            if row is None or row[4] is not None:
                raise IntakeError("intake_notice_not_cancellable")
            self._folder(c, grant)
            c.execute(
                "UPDATE pao_intake.notices SET state='cancelled',events=events || '[\"cancelled\"]'::jsonb WHERE id=%s",
                (notice_id,),
            )

    def finish(self, notice_id):
        from pao.intake_index import index_changed_message

        with self.connection() as c:
            grant = self.grant()
            row = self._notice(c, notice_id, grant)
            if row is None:
                raise IntakeError("intake_notice_unknown")
            notice, delta, state, deadline, receipt = row
            if receipt:
                return receipt
            grant, now = self._authorize(c, notice)
            predecessor, baseline, prior_sources = self._folder(c, grant)
            if predecessor != notice.predecessor_sha256 or state != "receiving" or now >= deadline:
                raise IntakeError("intake_notice_inactive")
            received = {
                r[0]
                for r in c.execute(
                    "SELECT batch_index FROM pao_intake.batches WHERE notice_id=%s", (notice_id,)
                ).fetchall()
            }
            if received != set(range(len(delta.groups()))):
                raise IntakeError("intake_transfer_incomplete")
            merged = {f.relative: f for f in baseline.files}
            baseline_by_relative = dict(merged)
            changed_messages = set()
            for item in notice.inventory.files:
                if item.relative not in merged or content_key(item) != content_key(
                    merged[item.relative]
                ):
                    changed_messages.add(item.message_id)
                    merged[item.relative] = item
            snapshot = CorpusInventory(
                source_root=grant.source_root,
                incomplete_messages=notice.inventory.incomplete_messages,
                files=tuple(sorted(merged.values(), key=lambda f: f.relative)),
            )
            target = inventory_sha(snapshot)
            catalog = dict(prior_sources)
            artifacts = {
                (relative, sha): (size, pointer)
                for relative, sha, size, pointer in c.execute(
                    "SELECT relative,sha256,size,source FROM pao_intake.artifacts WHERE grant_id=%s LIMIT %s",
                    (grant.grant_id, grant.max_catalog_versions + 1),
                ).fetchall()
            }
            if len(artifacts) > grant.max_catalog_versions:
                raise IntakeError("intake_catalog_quota_exceeded")
            for item in snapshot.files:
                artifact = artifacts.get((item.relative, item.sha256))
                if not artifact or artifact[0] != item.size:
                    raise IntakeError("intake_catalog_incomplete")
                catalog[item.relative] = _pointer(item, artifact[1])
            messages = {f.message_id for f in snapshot.files}
            by_message = {message_id: [] for message_id in messages}
            for item in snapshot.files:
                by_message[item.message_id].append(catalog[item.relative])
            knowledge = KnowledgeStore(self.dsn)
            knowledge.reuse_messages(predecessor, target, sorted(messages - changed_messages))
            decode_failures = truncated_reads = 0
            for message_id in sorted(changed_messages):
                self._authorize(c, notice)
                files = by_message[message_id]
                outcome = index_changed_message(knowledge, target, message_id, files, self.archive)
                decode_failures += outcome["body_decode_failure"]
                truncated_reads += outcome["body_read_truncated"]
            self._authorize(c, notice)
            if c.execute("SELECT clock_timestamp()").fetchone()[0] >= deadline:
                raise IntakeError("intake_notice_expired")
            knowledge.complete_inventory(target, sorted(messages), connection=c)
            self._authorize(c, notice)
            if c.execute("SELECT clock_timestamp()").fetchone()[0] >= deadline:
                raise IntakeError("intake_notice_expired")
            # Only this final transaction changes the authoritative folder checkpoint.
            c.execute(
                "INSERT INTO pao_intake.snapshots VALUES(%s,%s,%s::jsonb,%s::jsonb) ON CONFLICT DO NOTHING",
                (target, grant.grant_id, snapshot.model_dump_json(), json.dumps(catalog)),
            )
            c.execute(
                "UPDATE pao_intake.folders SET snapshot_sha256=%s WHERE grant_id=%s",
                (target, grant.grant_id),
            )
            missing = len(
                {f.relative for f in baseline.files} - {f.relative for f in notice.inventory.files}
            )
            receipt = {
                "code": "intake_ready",
                "notice_id": notice_id,
                "snapshot_sha256": target,
                "checkpoint_advanced": True,
                "accepted_changed_files": sum(
                    f.relative not in baseline_by_relative
                    or content_key(f) != content_key(baseline_by_relative[f.relative])
                    for f in notice.inventory.files
                ),
                "uploaded_files": len(delta.files),
                "reused_messages": len(messages - changed_messages),
                "indexed_changed_messages": len(changed_messages),
                "body_decode_failures": decode_failures,
                "body_read_truncated": truncated_reads,
                "observed_missing_files": missing,
                "incomplete_exports": notice.inventory.incomplete_messages,
                "coverage": "accepted_catalog_with_retained_originals",
            }
            c.execute(
                "UPDATE pao_intake.notices SET state='ready',receipt=%s::jsonb,events=events || '[\"ready\"]'::jsonb WHERE id=%s",
                (json.dumps(receipt), notice_id),
            )
        return receipt
