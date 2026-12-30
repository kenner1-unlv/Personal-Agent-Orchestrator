"""Versioned, isolated PostgreSQL chat state. Does not adopt/migrate legacy task tables."""

import hashlib
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from pao.chat_identity import Owner
from pao.schema import SCHEMA_LOCK, verify_chat_shape

DDL = """
CREATE SCHEMA pao_chat;
CREATE TABLE pao_chat.migrations (version integer PRIMARY KEY, checksum text NOT NULL);
CREATE TABLE pao_chat.settings (
    id integer PRIMARY KEY CHECK (id=1), user_id bigint NOT NULL, chat_id bigint NOT NULL,
    paused boolean NOT NULL DEFAULT false, next_offset bigint NOT NULL DEFAULT 0
);
CREATE TABLE pao_chat.inbox (
    update_id bigint PRIMARY KEY, content text NOT NULL, kind text NOT NULL,
    state text NOT NULL CHECK (state IN
        ('queued','processing','ready','sending','sent','uncertain','cancelled','failed')),
    reply text, message_id bigint, model_attempts integer NOT NULL DEFAULT 0,
    send_attempts integer NOT NULL DEFAULT 0,
    next_attempt timestamptz NOT NULL DEFAULT now(), created_at timestamptz NOT NULL DEFAULT now()
);
"""
CHECKSUM = hashlib.sha256(DDL.encode()).hexdigest()
LOCK = 71472015


class ChatStore:
    def __init__(self, dsn: str, owner: Owner, *, history_turns: int = 64, filebot_commands=None):
        if type(history_turns) is not int or not 0 <= history_turns <= 128:
            raise ValueError("history_turn_limit")
        self._dsn, self.owner = dsn, owner
        self.history_turns = history_turns
        self.filebot_commands = filebot_commands
        self.document_lookup_enabled = False

    def connect(self):
        return psycopg.connect(
            self._dsn,
            connect_timeout=5,
            row_factory=dict_row,
            options="-c statement_timeout=10000 -c lock_timeout=5000",
        )

    def install(self):
        """Explicit operator operation, never automatic schema reset/adoption."""
        with self.connect() as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            c.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
            if c.execute("SELECT to_regnamespace('pao_chat') AS ns").fetchone()["ns"] is None:
                c.execute(DDL)
                c.execute("INSERT INTO pao_chat.migrations VALUES (1,%s)", (CHECKSUM,))
                c.execute(
                    "INSERT INTO pao_chat.settings(id,user_id,chat_id) VALUES (1,%s,%s)",
                    (self.owner.user_id, self.owner.chat_id),
                )
            self._verify(c)

    def _verify(self, c):
        verify_chat_shape(c)
        rows = c.execute(
            "SELECT version,checksum FROM pao_chat.migrations ORDER BY version"
        ).fetchall()
        if rows != [{"version": 1, "checksum": CHECKSUM}]:
            raise ValueError("chat_schema_incompatible")
        row = c.execute("SELECT user_id,chat_id FROM pao_chat.settings WHERE id=1").fetchone()
        if row != {"user_id": self.owner.user_id, "chat_id": self.owner.chat_id}:
            raise ValueError("chat_owner_mismatch")

    @contextmanager
    def single_poller(self):
        # Session-scoped lock: separate connections handle receipt and generation concurrently.
        with self.connect() as c:
            if not c.execute("SELECT pg_try_advisory_lock(%s) AS ok", (LOCK + 1,)).fetchone()["ok"]:
                raise ValueError("chat_already_running")
            self._verify(c)
            c.commit()
            try:
                yield c
            finally:
                c.execute("SELECT pg_advisory_unlock(%s)", (LOCK + 1,))

    def recover(self):
        """Only call while holding the single-poller lock. Never replay an ambiguous send."""
        with self.connect() as c:
            c.execute("UPDATE pao_chat.inbox SET state='uncertain' WHERE state='sending'")
            c.execute(
                "UPDATE pao_chat.inbox SET state=CASE WHEN model_attempts<3 THEN 'queued' "
                "ELSE 'failed' END WHERE state='processing'"
            )

    def offset(self) -> int:
        with self.connect() as c:
            return c.execute("SELECT next_offset FROM pao_chat.settings WHERE id=1").fetchone()[
                "next_offset"
            ]

    def receive(self, update: dict) -> bool:
        update_id = update.get("update_id")
        if type(update_id) is not int or not 0 <= update_id < 2**63 - 1:
            return False
        text = self.owner.text(update)  # No unauthorized body is stored or passed to inference.
        with self.connect() as c:
            settings = c.execute("SELECT * FROM pao_chat.settings WHERE id=1 FOR UPDATE").fetchone()
            if text is not None:
                existing = c.execute(
                    "SELECT 1 FROM pao_chat.inbox WHERE update_id=%s", (update_id,)
                ).fetchone()
                if existing:
                    return False
                command = text.strip()
                kind, state, reply = "chat", "queued", None
                if (
                    command.startswith("/")
                    and command.casefold() not in {"/source", "/sources"}
                    and not (
                        self.document_lookup_enabled and command.casefold().startswith("/file ")
                    )
                ):
                    kind, state = "control", "ready"
                    if command == "/filebot_run":
                        if self.filebot_commands is None:
                            reply = "Filebot automation is not configured. No job started."
                        else:
                            try:
                                reply = self.filebot_commands.request_check(update_id)
                            except Exception:  # noqa: BLE001 -- never expose private runtime exceptions
                                reply = "Filebot request could not be confirmed. Check its status before retrying."
                    elif command == "/pause":
                        c.execute("UPDATE pao_chat.settings SET paused=true WHERE id=1")
                        c.execute(
                            "UPDATE pao_chat.inbox SET state='cancelled' WHERE kind IN ('chat','evidence') "
                            "AND state IN ('queued','processing','ready')"
                        )
                        reply = (
                            "Paused. New model work is stopped; an in-flight send cannot be undone."
                        )
                    elif command == "/resume":
                        c.execute("UPDATE pao_chat.settings SET paused=false WHERE id=1")
                        reply = "Resumed. Cancelled work will not replay automatically."
                    elif command == "/status":
                        uncertain_counts = c.execute(
                            "SELECT count(*) AS n, count(*) FILTER (WHERE kind IN ('chat','evidence')) AS blocking "
                            "FROM pao_chat.inbox WHERE state='uncertain'"
                        ).fetchone()
                        uncertain = uncertain_counts["n"]
                        chat_blocked = uncertain_counts["blocking"] > 0
                        mode = (
                            "paused"
                            if settings["paused"]
                            else ("blocked" if chat_blocked else "ready")
                        )
                        failed = c.execute(
                            "SELECT count(*) AS n FROM pao_chat.inbox WHERE state='failed'"
                        ).fetchone()["n"]
                        reply = (
                            f"Chat {mode}. Uncertain deliveries: {uncertain}. "
                            f"Failed/rejected: {failed}. Tool actions disabled."
                        )
                        if chat_blocked:
                            reply += " New chat waits for operator delivery reconciliation."
                    elif command == "/start":
                        reply = "Local PAO chat. /status /pause /resume. No external tool actions enabled."
                    else:
                        reply = "Unknown command. Use /status, /pause or /resume."
                elif settings["paused"]:
                    kind, state, reply = (
                        "control",
                        "ready",
                        "Paused. Use /resume to accept new work.",
                    )
                else:
                    pending = c.execute(
                        "SELECT count(*) AS n FROM pao_chat.inbox WHERE state "
                        "IN ('queued','processing','ready','sending')"
                    ).fetchone()["n"]
                    if pending >= 20:
                        # Persist rejection and coalesce a busy reply. Never block later /pause.
                        busy = "Chat queue is full. New messages were rejected; try again later."
                        notified = c.execute(
                            "SELECT 1 FROM pao_chat.inbox WHERE reply=%s "
                            "AND state IN ('ready','sending')",
                            (busy,),
                        ).fetchone()
                        kind, state, reply = (
                            ("chat", "failed", None) if notified else ("control", "ready", busy)
                        )
                c.execute(
                    "INSERT INTO pao_chat.inbox(update_id,content,kind,state,reply) "
                    "VALUES (%s,%s,%s,%s,%s)",
                    (update_id, text, kind, state, reply),
                )
            c.execute(
                "UPDATE pao_chat.settings SET next_offset=GREATEST(next_offset,%s) WHERE id=1",
                (update_id + 1,),
            )
        return text is not None

    def claim(self) -> dict | None:
        # One owner conversation: never skip an earlier unresolved chat turn. Control receipt
        # uses independent transactions and remains available while delivery is blocked.
        with self.connect() as c:
            if c.execute("SELECT paused FROM pao_chat.settings WHERE id=1 FOR UPDATE").fetchone()[
                "paused"
            ]:
                return None
            return c.execute(
                "UPDATE pao_chat.inbox SET state='processing', "
                "model_attempts=model_attempts+1 WHERE update_id=(SELECT update_id "
                "FROM pao_chat.inbox WHERE kind IN ('chat','evidence') "
                "AND state IN ('queued','processing','ready','sending','uncertain') "
                "ORDER BY update_id FOR UPDATE LIMIT 1) AND state='queued' "
                "RETURNING update_id,content,model_attempts"
            ).fetchone()

    def history(self, update_id: int) -> list[dict]:
        # Fetch bounded prior complete turns plus the current input. Budgeting belongs to
        # the provider and never rewrites these persisted originals.
        with self.connect() as c:
            rows = c.execute(
                "SELECT content,reply,state FROM pao_chat.inbox WHERE kind IN ('chat','evidence') "
                "AND update_id<=%s AND (state='sent' OR update_id=%s) "
                "ORDER BY update_id DESC LIMIT %s",
                (update_id, update_id, self.history_turns + 1),
            ).fetchall()
        messages = []
        for row in reversed(rows):
            messages.append({"role": "user", "content": row["content"]})
            if row["state"] == "sent":
                messages.append({"role": "assistant", "content": row["reply"]})
        return messages

    def source_reference(self, update_id: int):
        """Prior delivered evidence only. Raw provenance stays private in existing storage."""
        with self.connect() as c:
            row = c.execute(
                "SELECT kind,reply FROM pao_chat.inbox WHERE update_id<%s AND kind IN ('chat','evidence') AND state='sent' ORDER BY update_id DESC LIMIT 1",
                (update_id,),
            ).fetchone()
        return row["reply"] if row and row["kind"] == "evidence" else None

    def finish(self, update_id: int, reply: str, *, attempt: int, evidence: bool = False) -> bool:
        # Recovery can requeue/reclaim the same update while an old model call is still alive.
        # The monotonic attempt is the completion fence; stale workers cannot overwrite it.
        if type(attempt) is not int or attempt < 1:
            raise ValueError("invalid_attempt")
        if type(evidence) is not bool:
            raise ValueError("invalid_evidence_origin")
        if not 0 < len(reply) <= 3500:
            raise ValueError("invalid_reply")
        with self.connect() as c:
            paused = c.execute(
                "SELECT paused FROM pao_chat.settings WHERE id=1 FOR UPDATE"
            ).fetchone()["paused"]
            changed = c.execute(
                "UPDATE pao_chat.inbox SET reply=%s,state=%s,kind=CASE WHEN %s THEN 'evidence' ELSE kind END WHERE update_id=%s "
                "AND state='processing' AND model_attempts=%s",
                (reply, "cancelled" if paused else "ready", evidence, update_id, attempt),
            )
            return changed.rowcount == 1

    def outgoing(self) -> dict | None:
        with self.connect() as c:
            paused = c.execute(
                "SELECT paused FROM pao_chat.settings WHERE id=1 FOR UPDATE"
            ).fetchone()["paused"]
            return c.execute(
                "UPDATE pao_chat.inbox SET state='sending',send_attempts=send_attempts+1 "
                "WHERE update_id=(SELECT update_id FROM pao_chat.inbox WHERE state='ready' "
                "AND next_attempt<=now() AND (kind='control' OR NOT %s) "
                "ORDER BY update_id FOR UPDATE SKIP LOCKED LIMIT 1) "
                "RETURNING update_id,reply,send_attempts,kind",
                (paused,),
            ).fetchone()

    def reject_delivery(self, update_id: int):
        """A deterministic guard refused before network I/O; no uncertain send or retry."""
        with self.connect() as c:
            c.execute(
                "UPDATE pao_chat.inbox SET state='failed' WHERE update_id=%s AND state='sending'",
                (update_id,),
            )

    def delivered(self, update_id: int, message_id: int | None):
        with self.connect() as c:
            c.execute(
                "UPDATE pao_chat.inbox SET state=%s,message_id=%s WHERE update_id=%s "
                "AND state='sending'",
                ("sent" if message_id is not None else "uncertain", message_id, update_id),
            )

    def rate_limited(self, update_id: int, seconds: int):
        if type(seconds) is not int or not 1 <= seconds <= 120:
            raise ValueError("invalid_retry_delay")
        with self.connect() as c:
            paused = c.execute(
                "SELECT paused FROM pao_chat.settings WHERE id=1 FOR UPDATE"
            ).fetchone()["paused"]
            c.execute(
                "UPDATE pao_chat.inbox SET state=CASE WHEN kind IN ('chat','evidence') AND %s THEN 'cancelled' "
                "WHEN send_attempts<3 THEN 'ready' "
                "ELSE 'failed' END,next_attempt=now()+(%s * interval '1 second') "
                "WHERE update_id=%s AND state='sending'",
                (paused, seconds, update_id),
            )
