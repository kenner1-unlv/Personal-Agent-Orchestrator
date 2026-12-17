"""Read-only current email RAG evidence; no model, transport or execution authority.

Returned hit text is PRIVATE owner/model evidence, never operational log data.
Every selected passage is independently checked against its accepted immutable body.
"""

import json
import re
from pathlib import Path

from pao.cleanup_trial import TrialLimits, _Budget, _read_source
from pao.email_extract import _capture, _scope, assert_current_snapshot
from pao.export_store import private_root
from pao.knowledge import Source
from pao.passage_store import STOPWORDS, VERSION
from pao.rag_views import view_identity
from pao.retrieval import _hit
from pao.schema import connect


class ChatRetrievalError(ValueError):
    """Fixed public-safe code; no question, evidence, path or credential values."""


def _expression(query, limit):
    if (
        not isinstance(query, str)
        or not query.strip()
        or "\x00" in query
        or type(limit) is not int
        or not 1 <= limit <= 8
    ):
        raise ChatRetrievalError("chat_retrieval_query_invalid")
    try:
        if len(query.encode()) > 1024:
            raise ChatRetrievalError("chat_retrieval_query_invalid")
    except UnicodeError:
        raise ChatRetrievalError("chat_retrieval_query_invalid") from None
    tokens = list(
        dict.fromkeys(
            token
            for token in re.findall(r"[^\W_]+(?:[-./][^\W_]+)*", query.casefold())
            if token not in STOPWORDS
        )
    )
    if len(tokens) > 32:
        raise ChatRetrievalError("chat_retrieval_query_invalid")
    return " OR ".join('"' + token + '"' for token in tokens)


class RagReader:
    def __init__(self, dsn, scope_id, archive_root):
        self._dsn = dsn
        self.scope_id = _scope(scope_id)
        self.archive_root = Path(archive_root)

    def assert_current(self, snapshot):
        try:
            assert_current_snapshot(self._dsn, self.scope_id, snapshot)
        except Exception:  # noqa: BLE001 -- never expose private database errors
            raise ChatRetrievalError("chat_retrieval_snapshot_unavailable") from None

    def search(self, query, limit=8):
        expression = _expression(query, limit)
        try:
            return self._search(expression, limit)
        except ChatRetrievalError:
            raise
        except Exception:  # noqa: BLE001 -- fixed boundary for private source/PG errors
            raise ChatRetrievalError("chat_retrieval_unavailable") from None

    def _search(self, expression, limit):
        budget = _Budget(
            TrialLimits(
                max_messages=8, max_files=8, deadline_seconds=15, max_input_bytes=32 * 1024 * 1024
            )
        )
        archive = private_root(self.archive_root)
        manifest, _records = _capture(self._dsn, self.scope_id, max_records=50000)
        budget.check()
        snapshot = manifest.inventory_sha256
        identity = view_identity(self.scope_id, snapshot)
        bodies = {
            m.message_id: next(s for s in m.sources if s.filename == "body.txt")
            for m in manifest.messages
        }
        self.assert_current(snapshot)
        with connect(self._dsn) as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            c.execute("SET LOCAL statement_timeout='10s'")
            c.execute("SET LOCAL lock_timeout='3s'")
            current = c.execute(
                "SELECT f.snapshot_sha256,s.ready_view_id FROM pao_intake.folders f JOIN pao_rag.scopes s ON s.scope_id=f.grant_id WHERE f.grant_id=%s",
                (self.scope_id,),
            ).fetchone()
            if current != (snapshot, identity):
                raise ChatRetrievalError("chat_retrieval_snapshot_unavailable")
            # A deleted passage must not turn a corrupt ready component into an
            # ordinary no-result answer. These aggregates do not copy body/vector data.
            corrupt = c.execute(
                "SELECT count(*) FROM pao_passages.candidates c WHERE c.candidate_id IN "
                "(SELECT component_candidate_id FROM pao_rag.members WHERE view_id=%s) AND "
                "(c.state<>'ready' OR c.expected_count<>(SELECT count(*) FROM pao_passages.messages m WHERE m.candidate_id=c.candidate_id) OR "
                "(SELECT count(*) FROM pao_passages.passages p WHERE p.candidate_id=c.candidate_id)<>"
                "(SELECT coalesce(sum(m.passage_count),0) FROM pao_passages.messages m WHERE m.candidate_id=c.candidate_id))",
                (identity,),
            ).fetchone()[0]
            if corrupt:
                raise ChatRetrievalError("chat_retrieval_index_incomplete")
            rows = (
                c.execute(
                    "WITH q AS(SELECT websearch_to_tsquery('simple'::regconfig,%s) query) "
                    "SELECT member.component_candidate_id,p.passage_id,p.message_id,p.start_offset,p.end_offset,p.body,m.body_sha256,m.source,p.version "
                    "FROM pao_rag.members member JOIN pao_passages.passages p ON p.candidate_id=member.component_candidate_id AND p.message_id=member.message_id "
                    "JOIN pao_passages.messages m ON m.candidate_id=p.candidate_id AND m.message_id=p.message_id,q "
                    "WHERE member.view_id=%s AND p.search @@ q.query "
                    "ORDER BY ts_rank_cd(p.search,q.query) DESC,p.message_id,p.start_offset LIMIT %s",
                    (expression, identity, limit),
                ).fetchall()
                if expression
                else []
            )
        budget.check()
        hits, verified = [], {}
        for candidate, stored, message, start, end, text, sha, source, version in rows:
            if version != VERSION:
                raise ChatRetrievalError("chat_retrieval_hit_invalid")
            item = _hit(
                {
                    "passage_id": stored,
                    "message_id": message,
                    "start": start,
                    "end": end,
                    "text": text,
                    "body_sha256": sha,
                    "source": source,
                }
            )
            pointer = Source.model_validate_json(json.dumps(item["source"]))
            if message not in bodies or pointer != bodies[message]:
                raise ChatRetrievalError("chat_retrieval_source_mismatch")
            if message not in verified:
                raw = _read_source(archive, pointer, budget, keep=True, maximum=4 * 1024 * 1024)
                verified[message] = raw.decode("utf-8")
            original = verified[message]
            if end > len(original) or original[start:end] != text:
                raise ChatRetrievalError("chat_retrieval_passage_mismatch")
            hits.append(item | {"candidate_id": candidate, "view_id": identity, "version": version})
        budget.check()
        self.assert_current(snapshot)
        return snapshot, hits
