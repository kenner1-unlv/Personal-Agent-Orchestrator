"""Durable candidate/recovery state IN the existing Filebot SQLite index, not a new ledger.

Never advances the reviewed-mail boundary or modifies messages/attachments/trello_files.
The established verified-success ledger/outbox remain separate existing owner state.
"""

import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from pao.chat_config import SOURCE_ROOT
from pao.corpus import no_link
from pao.filebot_contracts import WorkflowError, fingerprint

SQL = """
CREATE TABLE pao_candidate_migrations(version INTEGER PRIMARY KEY,checksum TEXT NOT NULL);
CREATE TABLE pao_candidates(
 id TEXT PRIMARY KEY,scope TEXT NOT NULL,source_sha TEXT NOT NULL,message_id TEXT NOT NULL,
 source_path TEXT NOT NULL,classification TEXT,proposed_card TEXT,proposed_filename TEXT,
 proposal_json TEXT,plan_binding TEXT,last_scan_at TEXT,
 scan_state TEXT NOT NULL CHECK(scan_state='source_hash_verified'),
 status TEXT NOT NULL CHECK(status IN ('discovered','classified','waiting_trello','held_review',
 'upload_uncertain','uploaded_verified','duplicate_verified')),
 created_at TEXT NOT NULL,updated_at TEXT NOT NULL,attempt_id TEXT,last_attempt_at TEXT,
 remote_id TEXT,remote_sha TEXT,UNIQUE(scope,source_sha)
);
CREATE TABLE pao_candidate_origins(
 candidate_id TEXT NOT NULL REFERENCES pao_candidates(id),message_id TEXT NOT NULL,
 source_path TEXT NOT NULL,PRIMARY KEY(candidate_id,message_id,source_path)
);
CREATE TABLE pao_candidate_access(scope TEXT PRIMARY KEY,state TEXT NOT NULL,
 transition_id TEXT NOT NULL,updated_at TEXT NOT NULL);
CREATE TABLE pao_candidate_run_results(
 run_id TEXT NOT NULL,candidate_id TEXT NOT NULL REFERENCES pao_candidates(id),
 scope TEXT NOT NULL,source_sha TEXT NOT NULL,card_id TEXT NOT NULL,card_name TEXT NOT NULL,card_url TEXT,
 outcome TEXT NOT NULL CHECK(outcome IN ('uploaded_verified','duplicate_verified')),
 remote_id TEXT NOT NULL,remote_sha TEXT NOT NULL,recorded_at TEXT NOT NULL,
 PRIMARY KEY(run_id,candidate_id)
);
"""
CHECKSUM = hashlib.sha256(SQL.encode()).hexdigest()


def now():
    return datetime.now(UTC).isoformat()


def verify_schema(c):
    rows = c.execute("SELECT version,checksum FROM pao_candidate_migrations").fetchall()
    if [tuple(r) for r in rows] != [(1, CHECKSUM)]:
        raise WorkflowError("candidate_schema_invalid")
    expected = {}
    for statement in SQL.split(";"):
        if statement.strip():
            normalized = " ".join(statement.split()).lower()
            name = normalized.split("(", 1)[0].split()[-1]
            expected[name] = normalized
    actual = {
        r[0]: " ".join(r[1].split()).lower()
        for r in c.execute(
            "SELECT name,sql FROM sqlite_master WHERE type='table' AND name LIKE 'pao_candidate%'"
        )
    }
    if actual != expected:
        raise WorkflowError("candidate_schema_invalid")


class CandidateQueue:
    def __init__(self, path, scope):
        self.path = Path(path)
        self.scope = scope

    @contextmanager
    def connect(self, *, initialized=True):
        # Existing DB only: a typo must not create a replacement index.
        if (
            not self.path.is_absolute()
            or self.path.resolve() != self.path
            or not self.path.is_file()
            or self.path.is_symlink()
        ):
            raise WorkflowError("candidate_existing_index_required")
        if SOURCE_ROOT in self.path.parents or any(
            (parent / "PROJECT_SCOPE.md").is_file() and (parent / "pao").is_dir()
            for parent in self.path.parents
        ):
            raise WorkflowError("candidate_index_in_pao_source")
        info = no_link(self.path)
        if info.st_nlink != 1 or not stat.S_ISREG(info.st_mode):
            raise WorkflowError("candidate_existing_index_required")
        if os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise WorkflowError("candidate_index_permissions_invalid")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=5)) as c, c:
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("BEGIN IMMEDIATE")
            if initialized:
                verify_schema(c)
            yield c

    def origins(self, identifier):
        with self.connect() as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT message_id,source_path FROM pao_candidate_origins WHERE candidate_id=? "
                    "AND candidate_id IN (SELECT id FROM pao_candidates WHERE scope=?) "
                    "ORDER BY message_id,source_path",
                    (identifier, self.scope),
                )
            ]

    def install(self):
        with self.connect(initialized=False) as c:
            if c.execute(
                "SELECT 1 FROM sqlite_master WHERE name='pao_candidate_migrations'"
            ).fetchone():
                verify_schema(c)
                return
            # Existing owner index shape is required; never replace its schema/checkpoint.
            if not {"messages", "attachments", "trello_files"} <= {
                r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }:
                raise WorkflowError("candidate_existing_index_shape_required")
            for statement in SQL.split(";"):
                if statement.strip():
                    c.execute(statement)
            c.execute("INSERT INTO pao_candidate_migrations VALUES(1,?)", (CHECKSUM,))

    def discover(self, inventory, *, message_ids=None):
        """Use an intake-verified scan; rehash actual bytes again before any upload."""
        stamp = now()
        added = 0
        with self.connect() as c:
            reviewed = {r[0] for r in c.execute("SELECT id FROM messages")}
            for item in inventory.files:
                if message_ids is not None and item.message_id not in message_ids:
                    continue
                if not item.name.startswith("attachment-") or item.message_id in reviewed:
                    continue
                identifier = fingerprint([self.scope, item.sha256])
                source = str(Path(inventory.source_root) / item.relative)
                changed = c.execute(
                    "INSERT OR IGNORE INTO pao_candidates(id,scope,source_sha,message_id,source_path,scan_state,status,created_at,updated_at) VALUES(?,?,?,?,?,'source_hash_verified','discovered',?,?)",
                    (identifier, self.scope, item.sha256, item.message_id, source, stamp, stamp),
                ).rowcount
                added += changed
                c.execute(
                    "INSERT OR IGNORE INTO pao_candidate_origins VALUES(?,?,?)",
                    (identifier, item.message_id, source),
                )
        return added

    def snapshot_digest(self):
        digest = hashlib.sha256()
        with self.connect() as c:
            for row in c.execute(
                "SELECT id,source_sha,status,proposed_card,remote_id,remote_sha FROM pao_candidates WHERE scope=? ORDER BY id",
                (self.scope,),
            ):
                digest.update(json.dumps(tuple(row), separators=(",", ":")).encode())
            for row in c.execute(
                "SELECT run_id,candidate_id,source_sha,card_id,card_name,card_url,outcome,remote_id,remote_sha FROM pao_candidate_run_results WHERE scope=? ORDER BY run_id,candidate_id",
                (self.scope,),
            ):
                digest.update(json.dumps(tuple(row), separators=(",", ":")).encode())
        return digest.hexdigest()

    def run_results(self, run_id):
        run_id = str(UUID(str(run_id)))
        with self.connect() as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM pao_candidate_run_results WHERE run_id=? AND scope=? ORDER BY recorded_at,candidate_id LIMIT 26",
                    (run_id, self.scope),
                )
            ]

    def references(self, *, limit=25):
        if type(limit) is not int or not 1 <= limit <= 25:
            raise WorkflowError("candidate_batch_bound")
        with self.connect() as c:
            return tuple(
                r[0]
                for r in c.execute(
                    "SELECT source_sha FROM pao_candidates WHERE scope=? ORDER BY id LIMIT ?",
                    (self.scope, limit),
                )
            )

    def access(self, available):
        """One stable transition notification key; caller uses existing outbox idempotency."""
        state = "ready" if available is True else "waiting_trello"
        with self.connect() as c:
            prior = c.execute(
                "SELECT state,transition_id FROM pao_candidate_access WHERE scope=?", (self.scope,)
            ).fetchone()
            changed = not prior or prior["state"] != state
            transition = str(uuid4()) if changed else prior["transition_id"]
            c.execute(
                "INSERT INTO pao_candidate_access VALUES(?,?,?,?) ON CONFLICT(scope) DO UPDATE SET state=excluded.state,transition_id=excluded.transition_id,updated_at=excluded.updated_at",
                (self.scope, state, transition, now()),
            )
            if not available:
                c.execute(
                    "UPDATE pao_candidates SET status='waiting_trello',updated_at=? WHERE scope=? AND status IN ('discovered','classified')",
                    (now(), self.scope),
                )
            return {"state": state, "transition_id": transition, "changed": changed}

    def classify(
        self,
        identifier,
        classification,
        card=None,
        *,
        hold=False,
        filename=None,
        proposal_json=None,
        plan_binding=None,
    ):
        with self.connect() as c:
            changed = c.execute(
                "UPDATE pao_candidates SET classification=?,proposed_card=?,proposed_filename=?,proposal_json=?,plan_binding=?,status=?,updated_at=? WHERE id=? AND scope=? AND status IN ('discovered','classified','waiting_trello')",
                (
                    classification,
                    card,
                    filename,
                    proposal_json,
                    plan_binding,
                    "held_review" if hold else "classified",
                    now(),
                    identifier,
                    self.scope,
                ),
            ).rowcount
            if changed != 1:
                raise WorkflowError("candidate_not_classifiable")

    def pending(self, *, limit=25):
        if type(limit) is not int or not 1 <= limit <= 25:
            raise WorkflowError("candidate_batch_bound")
        with self.connect() as c:
            rows = [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM pao_candidates WHERE scope=? AND status IN ('discovered','classified','waiting_trello','upload_uncertain') ORDER BY coalesce(last_scan_at,created_at),created_at,id LIMIT ?",
                    (self.scope, limit),
                )
            ]
            return rows

    def visit(self, identifier):
        with self.connect() as c:
            c.execute(
                "UPDATE pao_candidates SET last_scan_at=? WHERE id=? AND scope=?",
                (now(), identifier, self.scope),
            )

    def begin_upload(self, identifier):
        attempt = str(uuid4())
        with self.connect() as c:
            access = c.execute(
                "SELECT state FROM pao_candidate_access WHERE scope=?", (self.scope,)
            ).fetchone()
            if not access or access[0] != "ready":
                raise WorkflowError("candidate_trello_unavailable")
            changed = c.execute(
                "UPDATE pao_candidates SET status='upload_uncertain',attempt_id=?,last_attempt_at=?,updated_at=? WHERE id=? AND scope=? AND status IN ('classified','waiting_trello') AND proposed_card IS NOT NULL",
                (attempt, now(), now(), identifier, self.scope),
            ).rowcount
            if changed != 1:
                raise WorkflowError("candidate_upload_reconciliation_required")
        return attempt

    def verified(
        self,
        identifier,
        remote_id,
        remote_sha,
        card,
        *,
        attempt=None,
        duplicate=False,
        run_id=None,
        card_name=None,
        card_url=None,
    ):
        """Only trusted adapter readback may call this. No model assertions accepted."""
        with self.connect() as c:
            row = c.execute(
                "SELECT * FROM pao_candidates WHERE id=? AND scope=?", (identifier, self.scope)
            ).fetchone()
            if (
                not row
                or row["source_sha"] != remote_sha
                or (row["proposed_card"] and row["proposed_card"] != card)
            ):
                raise WorkflowError("candidate_remote_evidence_mismatch")
            if not duplicate and (
                row["status"] != "upload_uncertain" or row["attempt_id"] != attempt
            ):
                raise WorkflowError("candidate_attempt_mismatch")
            if row["status"] == "held_review":
                raise WorkflowError("candidate_owner_review_required")
            if run_id is not None:
                run = str(UUID(str(run_id)))
                if not isinstance(card_name, str) or not 1 <= len(card_name) <= 120:
                    raise WorkflowError("candidate_run_card_name_invalid")
                if card_url is not None and (
                    not isinstance(card_url, str)
                    or not re.fullmatch(r"https://trello\.com/c/[A-Za-z0-9]{1,64}", card_url)
                ):
                    raise WorkflowError("candidate_run_card_url_invalid")
                prior = c.execute(
                    "SELECT card_id,source_sha,remote_id,remote_sha FROM pao_candidate_run_results WHERE run_id=? AND candidate_id=?",
                    (run, identifier),
                ).fetchone()
                if prior is not None and tuple(prior) != (card, remote_sha, remote_id, remote_sha):
                    raise WorkflowError("candidate_run_result_conflict")
                if prior is None:
                    n = c.execute(
                        "SELECT count(*) FROM pao_candidate_run_results WHERE run_id=? AND scope=?",
                        (run, self.scope),
                    ).fetchone()[0]
                    if n >= 25:
                        raise WorkflowError("candidate_run_result_bound")
                    c.execute(
                        "INSERT INTO pao_candidate_run_results VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            run,
                            identifier,
                            self.scope,
                            remote_sha,
                            card,
                            card_name,
                            card_url,
                            "duplicate_verified" if duplicate else "uploaded_verified",
                            remote_id,
                            remote_sha,
                            now(),
                        ),
                    )
            c.execute(
                "UPDATE pao_candidates SET status=?,remote_id=?,remote_sha=?,proposed_card=?,updated_at=? WHERE id=? AND scope=?",
                (
                    "duplicate_verified" if duplicate else "uploaded_verified",
                    remote_id,
                    remote_sha,
                    card,
                    now(),
                    identifier,
                    self.scope,
                ),
            )

    def counts(self):
        # Other filing clients may mark a row complete without PAO's remote identity
        # and byte proof. Surface those as review work, never as permission to POST.
        with self.connect() as c:
            return {
                r[0]: r[1]
                for r in c.execute(
                    "SELECT CASE WHEN status IN ('uploaded_verified','duplicate_verified') "
                    "AND (remote_sha IS NOT source_sha OR coalesce(trim(remote_id),'')='' "
                    "OR coalesce(trim(proposed_card),'')='') THEN 'held_review' ELSE status END, "
                    "count(*) FROM pao_candidates WHERE scope=? GROUP BY 1",
                    (self.scope,),
                )
            }
