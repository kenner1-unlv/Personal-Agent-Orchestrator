"""Orin creation journal. AHP-ready is observed host state; CLI-ready is a staged packet.

Neither is model acceptance. Dispatch intent must precede native process/turn submission.
"""

from pao.filebot_contracts import WorkflowError, fingerprint

SQL = """
CREATE SCHEMA pao_agent_jobs;
REVOKE ALL ON SCHEMA pao_agent_jobs FROM PUBLIC;
CREATE TABLE pao_agent_jobs.migrations(version integer PRIMARY KEY,checksum text NOT NULL);
CREATE TABLE pao_agent_jobs.sessions(
 run_id uuid PRIMARY KEY REFERENCES pao_filebot.runs(id),session_uri text UNIQUE NOT NULL,
 profile_sha text NOT NULL,state text NOT NULL CHECK(state IN ('create_requested','ready')),
 events jsonb NOT NULL
);
"""
CHECKSUM = fingerprint(SQL)


def verify(c):
    if c.execute("SELECT to_regclass('pao_agent_jobs.migrations')").fetchone()[0] is None:
        raise WorkflowError("agent_schema_uninitialized")
    if c.execute("SELECT version,checksum FROM pao_agent_jobs.migrations").fetchall() != [
        (1, CHECKSUM)
    ]:
        raise WorkflowError("agent_schema_invalid")
    columns = c.execute(
        "SELECT column_name,udt_name,is_nullable FROM information_schema.columns WHERE table_schema='pao_agent_jobs' AND table_name='sessions' ORDER BY ordinal_position"
    ).fetchall()
    if columns != [
        ("run_id", "uuid", "NO"),
        ("session_uri", "text", "NO"),
        ("profile_sha", "text", "NO"),
        ("state", "text", "NO"),
        ("events", "jsonb", "NO"),
    ]:
        raise WorkflowError("agent_schema_invalid")
    keys = set(
        c.execute(
            "SELECT contype,pg_get_constraintdef(oid),convalidated FROM pg_constraint WHERE conrelid=to_regclass('pao_agent_jobs.sessions')"
        ).fetchall()
    )
    if keys != {
        ("p", "PRIMARY KEY (run_id)", True),
        ("u", "UNIQUE (session_uri)", True),
        ("f", "FOREIGN KEY (run_id) REFERENCES pao_filebot.runs(id)", True),
        ("c", "CHECK ((state = ANY (ARRAY['create_requested'::text, 'ready'::text])))", True),
    }:
        raise WorkflowError("agent_schema_invalid")


def initialize(c):
    if c.execute("SELECT to_regnamespace('pao_agent_jobs')").fetchone()[0] is None:
        c.execute(SQL)
        c.execute("INSERT INTO pao_agent_jobs.migrations VALUES(1,%s)", (CHECKSUM,))
    verify(c)


def state(store, handoff):
    if handoff.agent_profile is None:
        return None
    with store.connection() as c:
        verify(c)
        row = c.execute(
            "SELECT session_uri,profile_sha,state FROM pao_agent_jobs.sessions WHERE run_id=%s",
            (handoff.run_id,),
        ).fetchone()
        if row and row[:2] != (handoff.session_uri, handoff.agent_profile.digest):
            raise WorkflowError("agent_scope_mismatch")
        return row[2] if row else "not_requested"


def transition(store, handoff, *, ready=False):
    if handoff.agent_profile is None:
        raise WorkflowError("agent_profile_required")
    with store.connection() as c:
        verify(c)
        row = c.execute(
            "SELECT handoff_sha,state FROM pao_filebot.handoffs WHERE run_id=%s FOR UPDATE",
            (handoff.run_id,),
        ).fetchone()
        if not row or row != (handoff.digest, "pending"):
            raise WorkflowError("agent_handoff_not_pending")
        if c.execute(
            "SELECT state FROM pao_filebot.runs WHERE id=%s FOR UPDATE", (handoff.run_id,)
        ).fetchone() != ("handoff_pending",):
            raise WorkflowError("agent_run_not_pending")
        if ready:
            changed = c.execute(
                "UPDATE pao_agent_jobs.sessions SET state='ready',events=CASE WHEN state='ready' THEN events ELSE events||'[\"ready\"]'::jsonb END WHERE run_id=%s AND session_uri=%s AND profile_sha=%s RETURNING run_id",
                (handoff.run_id, handoff.session_uri, handoff.agent_profile.digest),
            ).fetchone()
            if not changed:
                raise WorkflowError("agent_creation_not_recorded")
        else:
            changed = c.execute(
                "INSERT INTO pao_agent_jobs.sessions VALUES(%s,%s,%s,'create_requested','[\"create_requested\"]'::jsonb) ON CONFLICT DO NOTHING RETURNING run_id",
                (handoff.run_id, handoff.session_uri, handoff.agent_profile.digest),
            ).fetchone()
            if not changed:
                raise WorkflowError("agent_creation_reconciliation_required")
    return {"code": "agent_ready_recorded" if ready else "agent_create_permitted"}


def abandon_unstarted(store, run_id):
    """Operator after host inspection; never cancels/replays a dispatched or uncertain turn."""
    with store.connection() as c:
        verify(c)
        row = c.execute(
            "SELECT handoff,state FROM pao_filebot.handoffs WHERE run_id=%s FOR UPDATE", (run_id,)
        ).fetchone()
        if not row or row[1] != "pending" or not row[0].get("agent_profile"):
            raise WorkflowError("agent_turn_may_have_started")
        changed = c.execute(
            "UPDATE pao_filebot.runs SET state='incomplete',updated_at=now(),events=events||'[\"operator_abandoned_unstarted_agent\"]'::jsonb WHERE id=%s AND state='handoff_pending' RETURNING id",
            (run_id,),
        ).fetchone()
        if not changed:
            raise WorkflowError("agent_run_not_pending")
