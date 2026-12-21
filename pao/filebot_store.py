"""Orin-owned collection records and non-replaying handoff state; no active scheduler."""

import json
from contextlib import contextmanager
from uuid import uuid4

from pao.filebot_contracts import (
    ArchivedSource,
    FilebotHandoff,
    FilebotSummary,
    WeeklyPolicy,
    WorkflowError,
    fingerprint,
)
from pao.schema import SCHEMA_LOCK, connect

SQL = """
CREATE SCHEMA pao_filebot;
REVOKE ALL ON SCHEMA pao_filebot FROM PUBLIC;
CREATE TABLE pao_filebot.migrations(version integer PRIMARY KEY,checksum text NOT NULL);
CREATE TABLE pao_filebot.runs(
 id uuid PRIMARY KEY,idempotency_key text UNIQUE NOT NULL,policy_sha text NOT NULL,
 policy jsonb NOT NULL,state text NOT NULL CHECK(state IN
 ('queued','collecting','handoff_pending','handoff_uncertain','handoff_accepted',
 'awaiting_owner_review','cancelled','failed','incomplete','authentication_required','no_new_documents')),
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),lease_fence integer NOT NULL DEFAULT 0,
 lease_until timestamptz,source_results jsonb NOT NULL DEFAULT '{}'::jsonb,
 summary jsonb,events jsonb NOT NULL DEFAULT '[]'::jsonb
);
CREATE TABLE pao_filebot.sources(
 run_id uuid NOT NULL REFERENCES pao_filebot.runs(id),reference_id text NOT NULL,
 source jsonb NOT NULL,source_sha text NOT NULL,PRIMARY KEY(run_id,reference_id)
);
CREATE TABLE pao_filebot.handoffs(
 run_id uuid PRIMARY KEY REFERENCES pao_filebot.runs(id),handoff jsonb NOT NULL,
 handoff_sha text NOT NULL,state text NOT NULL CHECK(state IN
 ('pending','dispatch_started','accepted','summary_received')),
 client_id text,client_seq bigint,turn_id uuid NOT NULL,ack jsonb,result jsonb
);
"""
CHECKSUM = fingerprint(SQL)
MIGRATION2 = """
ALTER TABLE pao_filebot.runs ADD COLUMN collection_started_at timestamptz;
UPDATE pao_filebot.runs SET collection_started_at=created_at WHERE state='collecting';
"""
CHECKSUM2 = fingerprint(MIGRATION2)
TABLE_COLUMNS = {
    "migrations": [("version", "int4", "NO"), ("checksum", "text", "NO")],
    "runs": [
        ("id", "uuid", "NO"),
        ("idempotency_key", "text", "NO"),
        ("policy_sha", "text", "NO"),
        ("policy", "jsonb", "NO"),
        ("state", "text", "NO"),
        ("created_at", "timestamptz", "NO"),
        ("updated_at", "timestamptz", "NO"),
        ("lease_fence", "int4", "NO"),
        ("lease_until", "timestamptz", "YES"),
        ("source_results", "jsonb", "NO"),
        ("summary", "jsonb", "YES"),
        ("events", "jsonb", "NO"),
        ("collection_started_at", "timestamptz", "YES"),
    ],
    "sources": [
        ("run_id", "uuid", "NO"),
        ("reference_id", "text", "NO"),
        ("source", "jsonb", "NO"),
        ("source_sha", "text", "NO"),
    ],
    "handoffs": [
        ("run_id", "uuid", "NO"),
        ("handoff", "jsonb", "NO"),
        ("handoff_sha", "text", "NO"),
        ("state", "text", "NO"),
        ("client_id", "text", "YES"),
        ("client_seq", "int8", "YES"),
        ("turn_id", "uuid", "NO"),
        ("ack", "jsonb", "YES"),
        ("result", "jsonb", "YES"),
    ],
}


def verify_schema(c, *, version=2):
    tables = {
        r[0]
        for r in c.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='pao_filebot'"
        ).fetchall()
    }
    if tables != set(TABLE_COLUMNS):
        raise WorkflowError("filebot_schema_invalid")
    if c.execute(
        "SELECT version,checksum FROM pao_filebot.migrations ORDER BY version"
    ).fetchall() != ([(1, CHECKSUM)] if version == 1 else [(1, CHECKSUM), (2, CHECKSUM2)]):
        raise WorkflowError("filebot_schema_invalid")
    for table, expected in TABLE_COLUMNS.items():
        if version == 1 and table == "runs":
            expected = expected[:-1]
        if (
            c.execute(
                "SELECT column_name,udt_name,is_nullable FROM information_schema.columns WHERE table_schema='pao_filebot' AND table_name=%s ORDER BY ordinal_position",
                (table,),
            ).fetchall()
            != expected
        ):
            raise WorkflowError("filebot_schema_invalid")
    constraints = c.execute(
        "SELECT t.relname,c.contype,c.convalidated,pg_get_constraintdef(c.oid) FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='pao_filebot'"
    ).fetchall()
    shapes = {(t, k) for t, k, valid, _ in constraints if valid}
    if len(constraints) != 9 or shapes != {
        ("migrations", "p"),
        ("runs", "p"),
        ("runs", "u"),
        ("runs", "c"),
        ("sources", "p"),
        ("sources", "f"),
        ("handoffs", "p"),
        ("handoffs", "f"),
        ("handoffs", "c"),
    }:
        raise WorkflowError("filebot_schema_invalid")
    expected_keys = {
        ("migrations", "p"): "PRIMARY KEY (version)",
        ("runs", "p"): "PRIMARY KEY (id)",
        ("runs", "u"): "UNIQUE (idempotency_key)",
        ("sources", "p"): "PRIMARY KEY (run_id, reference_id)",
        ("sources", "f"): "FOREIGN KEY (run_id) REFERENCES pao_filebot.runs(id)",
        ("handoffs", "p"): "PRIMARY KEY (run_id)",
        ("handoffs", "f"): "FOREIGN KEY (run_id) REFERENCES pao_filebot.runs(id)",
    }
    for table, states in {
        "runs": (
            "queued",
            "collecting",
            "handoff_pending",
            "handoff_uncertain",
            "handoff_accepted",
            "awaiting_owner_review",
            "cancelled",
            "failed",
            "incomplete",
            "authentication_required",
            "no_new_documents",
        ),
        "handoffs": ("pending", "dispatch_started", "accepted", "summary_received"),
    }.items():
        expected_keys[table, "c"] = (
            "CHECK ((state = ANY (ARRAY["
            + ", ".join("'" + state + "'::text" for state in states)
            + "])))"
        )
    if any(
        (t, k) in expected_keys and definition != expected_keys[t, k]
        for t, k, _, definition in constraints
    ):
        raise WorkflowError("filebot_schema_invalid")


class FilebotStore:
    def __init__(self, dsn):
        self.dsn = dsn

    @contextmanager
    def connection(self):
        with connect(self.dsn) as c:
            c.execute("SET LOCAL statement_timeout='15s'")
            c.execute("SET LOCAL lock_timeout='3s'")
            verify_schema(c)

            yield c

    def initialize(self):
        with connect(self.dsn) as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            if c.execute("SELECT to_regnamespace('pao_filebot')").fetchone()[0] is None:
                c.execute(SQL)
                c.execute("INSERT INTO pao_filebot.migrations VALUES(1,%s)", (CHECKSUM,))
            if c.execute(
                "SELECT version,checksum FROM pao_filebot.migrations ORDER BY version"
            ).fetchall() == [(1, CHECKSUM)]:
                verify_schema(c, version=1)
                c.execute(MIGRATION2)
                c.execute("INSERT INTO pao_filebot.migrations VALUES(2,%s)", (CHECKSUM2,))
            verify_schema(c)

            from pao.agent_sessions import initialize

            initialize(c)

    def enqueue(self, policy, key, *, scheduled=False):
        policy = WeeklyPolicy.model_validate_json(policy.model_dump_json())
        if scheduled:
            raise WorkflowError("weekly_schedule_disabled")
        if not policy.collection_enabled or not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise WorkflowError("filebot_run_not_authorized")
        with self.connection() as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", (71472888,))
            old = c.execute(
                "SELECT id,policy_sha FROM pao_filebot.runs WHERE idempotency_key=%s", (key,)
            ).fetchone()
            if old:
                if old[1] != policy.digest:
                    raise WorkflowError("filebot_run_conflict")
                return old[0]
            busy = c.execute(
                "SELECT 1 FROM pao_filebot.runs WHERE state IN ('queued','collecting','handoff_pending','handoff_uncertain','handoff_accepted','triaging') LIMIT 1"
            ).fetchone()
            if busy:
                raise WorkflowError("filebot_run_overlap")
            run = uuid4()
            c.execute(
                "INSERT INTO pao_filebot.runs(id,idempotency_key,policy_sha,policy,state,events) VALUES(%s,%s,%s,%s::jsonb,'queued','[\"queued\"]')",
                (run, key, policy.digest, policy.model_dump_json()),
            )
            return run

    def claim(self, run_id, policy_sha):
        with self.connection() as c:
            row = c.execute(
                "UPDATE pao_filebot.runs SET state='collecting',collection_started_at=now(),lease_fence=lease_fence+1,lease_until=now()+interval '120 seconds',updated_at=now(),events=events||'[\"claimed\"]'::jsonb WHERE id=%s AND policy_sha=%s AND state='queued' RETURNING lease_fence",
                (run_id, policy_sha),
            ).fetchone()
            if not row:
                raise WorkflowError("filebot_run_not_claimable")
            return row[0]

    def expire_collection(self, run_id):
        """Operator only, after stopping the worker. No export retry or handoff mutation."""
        with self.connection() as c:
            row = c.execute(
                "UPDATE pao_filebot.runs SET state='incomplete',lease_fence=lease_fence+1,"
                "lease_until=NULL,updated_at=now(),events=events||'[\"operator_expired\"]'::jsonb "
                "WHERE id=%s AND state='collecting' AND (lease_until<=now() OR "
                "collection_started_at+make_interval(secs=>(policy->>'total_timeout_seconds')::int)<=now()) "
                "RETURNING id",
                (run_id,),
            ).fetchone()
            if not row:
                raise WorkflowError("filebot_collection_not_expired")

    def _lease(self, c, run_id, fence):
        row = c.execute(
            "SELECT policy,state,lease_fence,lease_until>now(),collection_started_at+make_interval(secs=>(policy->>'total_timeout_seconds')::int)>now() FROM pao_filebot.runs WHERE id=%s FOR UPDATE",
            (run_id,),
        ).fetchone()
        if not row or row[1] != "collecting" or row[2] != fence or row[3] is not True:
            raise WorkflowError("filebot_lease_invalid")
        if row[4] is not True:
            raise WorkflowError("filebot_total_deadline_exceeded")
        return WeeklyPolicy.model_validate_json(json.dumps(row[0]))

    def heartbeat(self, run_id, fence):
        with self.connection() as c:
            self._lease(c, run_id, fence)
            c.execute(
                "UPDATE pao_filebot.runs SET lease_until=now()+interval '120 seconds' WHERE id=%s",
                (run_id,),
            )

    def recover_collection(self, run_id, fence, policy_sha, request_id):
        """Reacquire a fixed unfinished job, never replay its exporter or reset total budget.

        The same nonce reconciles a lost acknowledgment. Old fences cannot authorize
        later actions. Only the trusted enrolled controller exposes this operation.
        """
        from uuid import UUID

        if type(fence) is not int or fence < 1 or not isinstance(request_id, UUID):
            raise WorkflowError("filebot_recovery_invalid")
        with self.connection() as c:
            row = c.execute(
                "SELECT policy_sha,state,lease_fence,lease_until>clock_timestamp(),"
                "collection_started_at+make_interval(secs=>(policy->>'total_timeout_seconds')::int)>clock_timestamp(),events "
                "FROM pao_filebot.runs WHERE id=%s FOR UPDATE",
                (run_id,),
            ).fetchone()
            if not row or row[0] != policy_sha or row[1] != "collecting" or row[4] is not True:
                raise WorkflowError("filebot_recovery_not_admitted")
            prior = None
            for event in reversed(row[5]):
                if (
                    isinstance(event, dict)
                    and event.get("type") == "collection_recovered"
                    and event.get("request_id") == str(request_id)
                ):
                    if event["from_fence"] != fence or event["fence"] != row[2]:
                        raise WorkflowError("filebot_recovery_stale")
                    if row[3] is True:
                        return row[2]
                    prior = event
                    break
            if prior is None and row[2] != fence:
                raise WorkflowError("filebot_recovery_stale")
            current = row[2] if row[3] is True else row[2] + 1
            event = {
                "type": "collection_recovered",
                "request_id": str(request_id),
                "from_fence": fence,
                "fence": current,
            }
            c.execute(
                "UPDATE pao_filebot.runs SET lease_fence=%s,lease_until=now()+interval '120 seconds',"
                "updated_at=now(),events=events||%s::jsonb WHERE id=%s",
                (current, json.dumps([event]), run_id),
            )
            return current

    def source_outcome(self, run_id, fence, source_id, status):
        if status not in {
            "archive_verified",
            "authentication_required",
            "incomplete",
            "waiting_worker",
            "failed",
            "no_new_documents",
        }:
            raise WorkflowError("filebot_source_outcome_invalid")
        with self.connection() as c:
            policy = self._lease(c, run_id, fence)
            if source_id not in {"outlook", *(s.source_id for s in policy.websites)}:
                raise WorkflowError("filebot_source_not_allowed")
            c.execute(
                "UPDATE pao_filebot.runs SET source_results=jsonb_set(source_results,ARRAY[%s],to_jsonb(%s::text)),updated_at=now() WHERE id=%s",
                (source_id, status, run_id),
            )

    def record_source(self, run_id, fence, source, verify_receipt):
        source = ArchivedSource.model_validate_json(source.model_dump_json())
        # Independent server-owned archive lookup, not a worker/model receipt_verified assertion.
        if verify_receipt(source) is not True:
            raise WorkflowError("filebot_archive_receipt_unverified")
        with self.connection() as c:
            policy = self._lease(c, run_id, fence)
            if source.source_id not in {"outlook", *(s.source_id for s in policy.websites)}:
                raise WorkflowError("filebot_source_not_allowed")
            old = c.execute(
                "SELECT source_sha FROM pao_filebot.sources WHERE run_id=%s AND reference_id=%s",
                (run_id, source.reference_id),
            ).fetchone()
            digest = fingerprint(source.model_dump(mode="json"))
            if old and old[0] != digest:
                raise WorkflowError("filebot_source_conflict")
            if not old:
                count, size = c.execute(
                    "SELECT count(*),coalesce(sum((source->>'byte_size')::bigint),0) "
                    "FROM pao_filebot.sources WHERE run_id=%s",
                    (run_id,),
                ).fetchone()
                if count >= policy.max_files or size + source.byte_size > policy.max_bytes:
                    raise WorkflowError("filebot_intake_quota")
            c.execute(
                "INSERT INTO pao_filebot.sources VALUES(%s,%s,%s::jsonb,%s) ON CONFLICT DO NOTHING",
                (run_id, source.reference_id, source.model_dump_json(), digest),
            )

    def seal_intake(self, run_id, fence, *, documents=()):
        with self.connection() as c:
            policy = self._lease(c, run_id, fence)
            rows = c.execute(
                "SELECT source FROM pao_filebot.sources WHERE run_id=%s ORDER BY reference_id",
                (run_id,),
            ).fetchall()
            sources = tuple(ArchivedSource.model_validate_json(json.dumps(r[0])) for r in rows)
            if (
                len(sources) > policy.max_files
                or sum(s.byte_size for s in sources) > policy.max_bytes
            ):
                raise WorkflowError("filebot_intake_quota")
            outcomes = c.execute(
                "SELECT source_results FROM pao_filebot.runs WHERE id=%s", (run_id,)
            ).fetchone()[0]
            if set(outcomes) != {"outlook", *(s.source_id for s in policy.websites)}:
                raise WorkflowError("filebot_source_coverage_incomplete")
            if any(
                not any(s.source_id == key for s in sources)
                for key, value in outcomes.items()
                if value == "archive_verified"
            ):
                raise WorkflowError("filebot_source_coverage_incomplete")
            if not rows:
                terminal = (
                    "no_new_documents"
                    if all(value == "no_new_documents" for value in outcomes.values())
                    else "incomplete"
                )
                c.execute(
                    "UPDATE pao_filebot.runs SET state=%s,lease_until=NULL,updated_at=now(),"
                    "events=events||'[\"collection_without_verified_sources\"]'::jsonb WHERE id=%s",
                    (terminal, run_id),
                )
                return None  # Context manager commits; no fabricated handoff or model call.
            handoff = FilebotHandoff(
                documents=documents,
                run_id=run_id,
                policy_sha256=policy.digest,
                session_uri=policy.agent_profile.session_uri(policy.policy_id, run_id)
                if policy.agent_profile
                else policy.session_uri,
                agent_profile=policy.agent_profile,
                turn_id=uuid4(),
                sources=sources,
                source_outcomes=outcomes,
            )
            size = len(
                json.dumps(
                    handoff.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":")
                ).encode()
            )
            if size > 60000:  # Same compact UTF-8 packet limit as bridge/handoff.mjs.
                c.execute(
                    "UPDATE pao_filebot.runs SET state='incomplete',lease_until=NULL,"
                    "updated_at=now(),events=events||'[\"handoff_context_budget_exceeded\"]'::jsonb "
                    "WHERE id=%s",
                    (run_id,),
                )
                handoff = None
            else:
                c.execute(
                    "INSERT INTO pao_filebot.handoffs VALUES(%s,%s::jsonb,%s,'pending',NULL,NULL,%s,NULL,NULL)",
                    (run_id, handoff.model_dump_json(), handoff.digest, handoff.turn_id),
                )
                c.execute(
                    "UPDATE pao_filebot.runs SET state='handoff_pending',lease_until=NULL,updated_at=now(),events=events||'[\"intake_sealed\"]'::jsonb WHERE id=%s",
                    (run_id,),
                )
        # Raise only after committing the terminal outcome; never roll it back into a busy run.
        if handoff is None:
            raise WorkflowError("filebot_handoff_context_budget_exceeded")
        return handoff

    def pending_handoff(self, run_id):
        with self.connection() as c:
            row = c.execute(
                "SELECT handoff,handoff_sha,state FROM pao_filebot.handoffs WHERE run_id=%s",
                (run_id,),
            ).fetchone()
            if not row:
                raise WorkflowError("filebot_handoff_missing")
            result = FilebotHandoff.model_validate_json(json.dumps(row[0]))
            if result.digest != row[1]:
                raise WorkflowError("filebot_handoff_corrupt")
            return result, row[2]

    def next_handoff(self, policy):
        with self.connection() as c:
            row = c.execute(
                "SELECT h.run_id FROM pao_filebot.handoffs h JOIN pao_filebot.runs r ON r.id=h.run_id WHERE r.policy_sha=%s AND r.state IN ('handoff_pending','handoff_uncertain','handoff_accepted') AND h.state IN ('pending','dispatch_started','accepted') ORDER BY r.created_at LIMIT 1",
                (policy.digest,),
            ).fetchone()
        return self.pending_handoff(row[0]) if row else None

    def begin_dispatch(self, run_id, digest, client_id, client_seq):
        if (
            not isinstance(client_id, str)
            or not 1 <= len(client_id) <= 64
            or type(client_seq) is not int
            or client_seq < 1
        ):
            raise WorkflowError("filebot_dispatch_invalid")
        with self.connection() as c:
            bound = c.execute(
                "SELECT handoff FROM pao_filebot.handoffs WHERE run_id=%s FOR UPDATE", (run_id,)
            ).fetchone()
            if bound and bound[0].get("agent_profile"):
                from pao.agent_sessions import verify

                verify(c)
                h = FilebotHandoff.model_validate_json(json.dumps(bound[0]))
                if c.execute(
                    "SELECT state,session_uri,profile_sha FROM pao_agent_jobs.sessions WHERE run_id=%s",
                    (run_id,),
                ).fetchone() != ("ready", h.session_uri, h.agent_profile.digest):
                    raise WorkflowError("agent_not_ready")
            changed = c.execute(
                "UPDATE pao_filebot.handoffs SET state='dispatch_started',client_id=%s,client_seq=%s WHERE run_id=%s AND handoff_sha=%s AND state='pending' AND EXISTS(SELECT 1 FROM pao_filebot.runs r WHERE r.id=run_id AND r.state='handoff_pending') RETURNING run_id",
                (client_id, client_seq, run_id, digest),
            ).fetchall()
            if len(changed) != 1:
                raise WorkflowError("filebot_dispatch_reconciliation_required")
            c.execute(
                "UPDATE pao_filebot.runs SET state='handoff_uncertain',events=events||'[\"dispatch_started\"]'::jsonb WHERE id=%s",
                (run_id,),
            )

    def acknowledge_handoff(self, run_id, digest, turn_id, ack, *, ledger_snapshot_sha256=None):
        if ack != "host_turn_accepted":
            raise WorkflowError("filebot_handoff_ack_invalid")
        evidence = {"kind": ack}
        if ledger_snapshot_sha256 is not None:
            import re

            if not isinstance(ledger_snapshot_sha256, str) or not re.fullmatch(
                r"[a-f0-9]{64}", ledger_snapshot_sha256
            ):
                raise WorkflowError("filebot_ledger_evidence_invalid")
            evidence["ledger_snapshot_sha256"] = ledger_snapshot_sha256
        with self.connection() as c:
            previous = c.execute(
                "SELECT ack FROM pao_filebot.handoffs WHERE run_id=%s FOR UPDATE", (run_id,)
            ).fetchone()
            if previous and previous[0] is not None and previous[0] != evidence:
                raise WorkflowError("filebot_handoff_ack_conflict")
            changed = c.execute(
                "UPDATE pao_filebot.handoffs SET state='accepted',ack=%s::jsonb WHERE run_id=%s AND handoff_sha=%s AND turn_id=%s AND state IN ('dispatch_started','accepted') RETURNING run_id",
                (json.dumps(evidence), run_id, digest, turn_id),
            ).fetchall()
            if len(changed) != 1:
                raise WorkflowError("filebot_handoff_ack_mismatch")
            c.execute(
                "UPDATE pao_filebot.runs SET state='handoff_accepted',updated_at=now() WHERE id=%s AND state='handoff_uncertain'",
                (run_id,),
            )

    def summary(self, summary):
        summary = FilebotSummary.model_validate_json(summary.model_dump_json())
        with self.connection() as c:
            row = c.execute(
                "SELECT handoff,state,result FROM pao_filebot.handoffs WHERE run_id=%s FOR UPDATE",
                (summary.run_id,),
            ).fetchone()
            if not row or row[1] not in {"accepted", "summary_received"}:
                raise WorkflowError("filebot_summary_before_ack")
            handoff = FilebotHandoff.model_validate_json(json.dumps(row[0]))
            summary.verify_handoff(handoff)
            data = summary.model_dump(mode="json")
            if row[2] is not None and row[2] != data:
                raise WorkflowError("filebot_summary_conflict")
            if row[1] == "summary_received":
                return
            c.execute(
                "UPDATE pao_filebot.handoffs SET state='summary_received',result=%s::jsonb WHERE run_id=%s",
                (summary.model_dump_json(), summary.run_id),
            )
            c.execute(
                "UPDATE pao_filebot.runs SET state='awaiting_owner_review',summary=%s::jsonb,updated_at=now(),events=events||'[\"summary_received\"]'::jsonb WHERE id=%s",
                (summary.model_dump_json(), summary.run_id),
            )

    def status(self, run_id):
        with self.connection() as c:
            row = c.execute(
                "SELECT state,source_results,(SELECT state FROM pao_filebot.handoffs h WHERE h.run_id=r.id),summary IS NOT NULL FROM pao_filebot.runs r WHERE id=%s",
                (run_id,),
            ).fetchone()
            if not row:
                raise WorkflowError("filebot_run_missing")
            return {
                "state": row[0],
                "sources": row[1],
                "handoff_state": row[2],
                "summary_received": row[3],
                "schedule_state": "not_installed",
            }
