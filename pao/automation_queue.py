"""Orin-owned coalescing due-work intents. No model calls, export execution or sending."""

import json
from datetime import UTC, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from pao.filebot_contracts import WeeklyPolicy, WorkflowError, fingerprint
from pao.schema import SCHEMA_LOCK, connect

SQL = """
CREATE SCHEMA pao_automation;
REVOKE ALL ON SCHEMA pao_automation FROM PUBLIC;
CREATE TABLE pao_automation.migrations(version integer PRIMARY KEY,checksum text NOT NULL);
CREATE TABLE pao_automation.cursors(policy_sha text PRIMARY KEY,last_slot timestamptz NOT NULL);
CREATE TABLE pao_automation.intents(
 id uuid PRIMARY KEY,worker_binding text NOT NULL,policy_sha text NOT NULL,
 first_slot timestamptz NOT NULL,last_slot timestamptz NOT NULL,
 manual boolean NOT NULL,state text NOT NULL CHECK(state IN ('waiting','dispatched','cancelled')),
 run_id uuid,events jsonb NOT NULL
);
CREATE TABLE pao_automation.commands(
 request_id text PRIMARY KEY,policy_sha text NOT NULL,
 intent_id uuid NOT NULL REFERENCES pao_automation.intents(id)
);
"""
CHECKSUM = fingerprint(SQL)


def hourly_slot(now, *, start_hour=5, end_hour=18):
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise WorkflowError("automation_timezone_required")
    local = now.astimezone(ZoneInfo("America/Los_Angeles"))
    if (
        type(start_hour) is not int
        or type(end_hour) is not int
        or not 0 <= start_hour < end_hour <= 24
    ):
        raise WorkflowError("automation_window_invalid")
    if local.weekday() >= 5 or not start_hour <= local.hour < end_hour:
        return None
    return local.replace(minute=0, second=0, microsecond=0).astimezone(UTC)


class AutomationQueue:
    def __init__(self, dsn):
        self.dsn = dsn

    def _verify(self, c):
        if c.execute("SELECT to_regclass('pao_automation.migrations')").fetchone()[0] is None:
            raise WorkflowError("automation_schema_uninitialized")
        if c.execute("SELECT version,checksum FROM pao_automation.migrations").fetchall() != [
            (1, CHECKSUM)
        ]:
            raise WorkflowError("automation_schema_incompatible")
        columns = c.execute(
            "SELECT table_name,column_name,udt_name,is_nullable FROM information_schema.columns WHERE table_schema='pao_automation' ORDER BY table_name,ordinal_position"
        ).fetchall()
        expected = {
            "commands": [
                ("request_id", "text", "NO"),
                ("policy_sha", "text", "NO"),
                ("intent_id", "uuid", "NO"),
            ],
            "cursors": [("policy_sha", "text", "NO"), ("last_slot", "timestamptz", "NO")],
            "migrations": [("version", "int4", "NO"), ("checksum", "text", "NO")],
            "intents": [
                ("id", "uuid", "NO"),
                ("worker_binding", "text", "NO"),
                ("policy_sha", "text", "NO"),
                ("first_slot", "timestamptz", "NO"),
                ("last_slot", "timestamptz", "NO"),
                ("manual", "bool", "NO"),
                ("state", "text", "NO"),
                ("run_id", "uuid", "YES"),
                ("events", "jsonb", "NO"),
            ],
        }
        if columns != [(t, *v) for t in sorted(expected) for v in expected[t]]:
            raise WorkflowError("automation_schema_incompatible")
        keys = c.execute(
            "SELECT t.relname,k.contype,k.convalidated,pg_get_constraintdef(k.oid) FROM pg_constraint k JOIN pg_class t ON t.oid=k.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='pao_automation'"
        ).fetchall()
        if set(keys) != {
            ("commands", "p", True, "PRIMARY KEY (request_id)"),
            (
                "commands",
                "f",
                True,
                "FOREIGN KEY (intent_id) REFERENCES pao_automation.intents(id)",
            ),
            ("migrations", "p", True, "PRIMARY KEY (version)"),
            ("cursors", "p", True, "PRIMARY KEY (policy_sha)"),
            ("intents", "p", True, "PRIMARY KEY (id)"),
            (
                "intents",
                "c",
                True,
                "CHECK ((state = ANY (ARRAY['waiting'::text, 'dispatched'::text, 'cancelled'::text])))",
            ),
        }:
            raise WorkflowError("automation_schema_incompatible")

    def initialize(self):
        with connect(self.dsn) as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            if c.execute("SELECT to_regnamespace('pao_automation')").fetchone()[0] is None:
                c.execute(SQL)
                c.execute("INSERT INTO pao_automation.migrations VALUES(1,%s)", (CHECKSUM,))
            self._verify(c)

    def request(self, policy, *, manual=False, schedule_enabled=False, request_id=None):
        """Operator/controller only. No clock, commands, paths or scope supplied by a worker."""
        policy = WeeklyPolicy.model_validate_json(policy.model_dump_json())
        if policy.websites:
            raise WorkflowError("automation_hourly_source_scope_invalid")
        if type(manual) is not bool or type(schedule_enabled) is not bool:
            raise WorkflowError("automation_authorization_invalid")
        if request_id is not None and (
            not manual
            or not isinstance(request_id, str)
            or not 1 <= len(request_id) <= 64
            or any(not (c.isascii() and (c.isalnum() or c in "-_")) for c in request_id)
        ):
            raise WorkflowError("automation_request_id_invalid")
        if not policy.collection_enabled or (not manual and not schedule_enabled):
            raise WorkflowError("automation_not_authorized")
        with connect(self.dsn) as c:
            self._verify(c)
            c.execute("SELECT pg_advisory_xact_lock(%s)", (71472889,))
            if request_id is not None:
                command = c.execute(
                    "SELECT policy_sha,intent_id FROM pao_automation.commands WHERE request_id=%s",
                    (request_id,),
                ).fetchone()
                if command:
                    if command[0] != policy.digest:
                        raise WorkflowError("automation_request_scope_conflict")
                    return command[1]

            def recorded(intent):
                if request_id is not None:
                    c.execute(
                        "INSERT INTO pao_automation.commands VALUES(%s,%s,%s)",
                        (request_id, policy.digest, intent),
                    )
                return intent

            now = c.execute("SELECT clock_timestamp()").fetchone()[0]
            slot = hourly_slot(
                now, start_hour=policy.schedule.start_hour, end_hour=policy.schedule.end_hour
            )
            if slot is None and not manual:
                return None
            due = slot or now
            if manual:
                active = c.execute(
                    "SELECT i.id FROM pao_automation.intents i JOIN pao_filebot.runs r ON r.id=i.run_id WHERE i.policy_sha=%s AND r.state IN ('queued','collecting','handoff_pending','handoff_uncertain','handoff_accepted') LIMIT 1",
                    (policy.digest,),
                ).fetchone()
                if active:
                    c.execute(
                        "UPDATE pao_automation.intents SET manual=true,events=CASE WHEN NOT manual THEN events||'[\"manual_requested\"]'::jsonb ELSE events END WHERE id=%s",
                        (active[0],),
                    )
                    return recorded(active[0])
            prior = c.execute(
                "SELECT id,policy_sha FROM pao_automation.intents WHERE worker_binding=%s AND state='waiting' FOR UPDATE",
                (policy.worker_binding,),
            ).fetchall()
            if len(prior) > 1:
                raise WorkflowError("automation_multiple_waiting_intents")
            if prior and prior[0][1] != policy.digest:
                raise WorkflowError("automation_policy_reconciliation_required")
            cursor = c.execute(
                "SELECT last_slot FROM pao_automation.cursors WHERE policy_sha=%s", (policy.digest,)
            ).fetchone()
            if not manual and cursor and cursor[0] >= due:
                return prior[0][0] if prior else None
            if prior:
                intent = prior[0][0]
                c.execute(
                    "UPDATE pao_automation.intents SET last_slot=greatest(last_slot,%s),manual=manual OR %s,events=CASE WHEN %s AND NOT manual THEN events||'[\"manual_requested\"]'::jsonb ELSE events END WHERE id=%s",
                    (due, manual, manual, intent),
                )
            else:
                intent = uuid4()
                c.execute(
                    "INSERT INTO pao_automation.intents VALUES(%s,%s,%s,%s,%s,%s,'waiting',NULL,%s::jsonb)",
                    (
                        intent,
                        policy.worker_binding,
                        policy.digest,
                        due,
                        due,
                        manual,
                        json.dumps(["manual_requested"] if manual else ["due"]),
                    ),
                )
            if not manual:
                c.execute(
                    "INSERT INTO pao_automation.cursors VALUES(%s,%s) ON CONFLICT(policy_sha) DO UPDATE SET last_slot=greatest(pao_automation.cursors.last_slot,excluded.last_slot)",
                    (policy.digest, due),
                )
            return recorded(intent)

    def pending(self, policy):
        with connect(self.dsn) as c:
            self._verify(c)
            rows = c.execute(
                "SELECT id,manual FROM pao_automation.intents WHERE worker_binding=%s AND policy_sha=%s AND state='waiting'",
                (policy.worker_binding, policy.digest),
            ).fetchall()
            if len(rows) > 1:
                raise WorkflowError("automation_multiple_waiting_intents")
            return rows[0] if rows else None

    def dispatch(self, policy, workflows, *, worker_available):
        """Mint workflow only after a trusted availability check. Waiting never uses a lease.

        Stable workflow key reconciles a crash after enqueue but before this intent commits.
        This does not claim/execute the workflow, approve tools, or replay an existing export.
        """
        policy = WeeklyPolicy.model_validate_json(policy.model_dump_json())
        if policy.websites:
            raise WorkflowError("automation_hourly_source_scope_invalid")
        if not policy.collection_enabled or worker_available is not True:
            return None
        with connect(self.dsn) as c:
            self._verify(c)
            c.execute("SELECT pg_advisory_xact_lock(%s)", (71472889,))
            row = c.execute(
                "SELECT id,manual FROM pao_automation.intents WHERE worker_binding=%s AND policy_sha=%s AND state='waiting' ORDER BY first_slot LIMIT 1 FOR UPDATE",
                (policy.worker_binding, policy.digest),
            ).fetchone()
            if row is None:
                return None
            now = c.execute("SELECT clock_timestamp()").fetchone()[0]
            if (
                not row[1]
                and hourly_slot(
                    now, start_hour=policy.schedule.start_hour, end_hour=policy.schedule.end_hour
                )
                is None
            ):
                return None
            run = workflows.enqueue(policy, "automation-" + row[0].hex)
            admitted = c.execute(
                "SELECT policy_sha FROM pao_filebot.runs WHERE id=%s", (run,)
            ).fetchone()
            if admitted != (policy.digest,):
                raise WorkflowError("automation_workflow_admission_mismatch")
            c.execute(
                "UPDATE pao_automation.intents SET state='dispatched',run_id=%s,events=events||'[\"workflow_queued\"]'::jsonb WHERE id=%s",
                (run, row[0]),
            )
            return run

    def cancel_waiting(self, intent):
        admitted = False
        with connect(self.dsn) as c:
            self._verify(c)
            c.execute("SELECT pg_advisory_xact_lock(%s)", (71472889,))
            waiting = c.execute(
                "SELECT policy_sha FROM pao_automation.intents WHERE id=%s AND state='waiting' FOR UPDATE",
                (intent,),
            ).fetchone()
            if waiting is None:
                raise WorkflowError("automation_not_waiting")
            workflow = c.execute(
                "SELECT id,policy_sha FROM pao_filebot.runs WHERE idempotency_key=%s",
                ("automation-" + intent.hex,),
            ).fetchone()
            if workflow:
                if workflow[1] != waiting[0]:
                    raise WorkflowError("automation_workflow_admission_mismatch")
                c.execute(
                    "UPDATE pao_automation.intents SET state='dispatched',run_id=%s,events=events||'[\"admission_reconciled\"]'::jsonb WHERE id=%s",
                    (workflow[0], intent),
                )
                admitted = True
            else:
                c.execute(
                    "UPDATE pao_automation.intents SET state='cancelled',events=events||'[\"operator_cancelled\"]'::jsonb WHERE id=%s",
                    (intent,),
                )
        if admitted:
            # Keep the reconciliation committed, including when the caller sees refusal.
            raise WorkflowError("automation_already_admitted")
