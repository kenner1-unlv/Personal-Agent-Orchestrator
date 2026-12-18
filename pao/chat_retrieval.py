"""Read-only current email RAG evidence; no model, transport or execution authority.

Returned hit text is PRIVATE owner/model evidence, never operational log data.
Every selected passage is independently checked against its accepted immutable body.
"""

import hashlib
import json
import re
import time
from pathlib import Path
from types import MappingProxyType

from pao.cleanup_trial import TrialLimits, _Budget, _read_source
from pao.email_extract import _capture, _CaptureBudget, _scope, assert_current_snapshot
from pao.export_store import private_root
from pao.knowledge import Source
from pao.passage_store import STOPWORDS, VERSION
from pao.rag_views import source_fingerprint, view_identity
from pao.retrieval import _hit
from pao.schema import connect


class ChatRetrievalError(ValueError):
    """Fixed public-safe code; no question, evidence, path or credential values."""


class _OriginalBudget(_Budget):
    def __init__(self, limits, deadline):
        super().__init__(limits)
        self.deadline = deadline

    def check(self):
        super().check()
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise ChatRetrievalError("chat_retrieval_deadline")


def _expression(query, limit, *, maximum=8, email_addresses=False):
    if (
        not isinstance(query, str)
        or not query.strip()
        or "\x00" in query
        or type(limit) is not int
        or not 1 <= limit <= maximum
    ):
        raise ChatRetrievalError("chat_retrieval_query_invalid")
    try:
        if len(query.encode()) > 1024:
            raise ChatRetrievalError("chat_retrieval_query_invalid")
    except UnicodeError:
        raise ChatRetrievalError("chat_retrieval_query_invalid") from None
    pattern = r"[^\W_]+(?:[-./][^\W_]+)*"
    if email_addresses:
        from pao.email_metadata import ADDRESS

        pattern = "(?:" + ADDRESS + ")|(?:" + pattern + ")"
    tokens = list(
        dict.fromkeys(
            token for token in re.findall(pattern, query.casefold()) if token not in STOPWORDS
        )
    )
    if len(tokens) > 32:
        raise ChatRetrievalError("chat_retrieval_query_invalid")
    return " OR ".join('"' + token + '"' for token in tokens)


class RagReader:
    def __init__(self, dsn, scope_id, archive_root, *, cache_snapshot=False, metadata_store=None):
        if type(cache_snapshot) is not bool:
            raise ChatRetrievalError("chat_retrieval_cache_invalid")
        self._dsn = dsn
        self.scope_id = _scope(scope_id)
        self.archive_root = Path(archive_root)
        # Operator-only amortization of immutable accepted metadata. Normal chat
        # deliberately retains fresh full capture on every read. Never cache bodies.
        self._cache_snapshot = cache_snapshot
        self._cache_binding = (dsn, self.scope_id, self.archive_root)
        self._snapshot_cache = None
        self.metadata_store = metadata_store

    @property
    def metadata_enabled(self):
        return getattr(self, "metadata_store", None) is not None

    @property
    def extra_shutdown_seconds(self):
        # Ordinary lexical+metadata search can spend90s selecting and30s enriching.
        # HybridRagReader instead accounts for its shared90s query budget itself.
        return 120 if self.metadata_enabled else 0

    def _capture_metadata(self, deadline):
        options = {"deadline": deadline} if deadline is not None else {}
        if self._cache_snapshot:
            self._check_cache_binding()
            if self._snapshot_cache is not None:
                # A new accepted snapshot requires a NEW operator reader; never
                # silently rebind an already admitted build to changed membership.
                self.assert_current(self._snapshot_cache[0], **options)
                return self._snapshot_cache
        manifest, records = _capture(self._dsn, self.scope_id, max_records=50000, **options)
        bodies = MappingProxyType(
            {
                m.message_id: next(s for s in m.sources if s.filename == "body.txt")
                for m in manifest.messages
            }
        )
        expected = (
            MappingProxyType(
                {
                    m.message_id: (source_fingerprint(m.sources), records[m.message_id])
                    for m in manifest.messages
                }
            )
            if self._cache_snapshot
            else None
        )
        # Membership/components are certified in the SAME read-only selection
        # transaction before a first cache is admitted below.
        expected_sha = (
            hashlib.sha256(
                json.dumps(
                    sorted((message, values[0]) for message, values in expected.items()),
                    ensure_ascii=True,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode()
            ).hexdigest()
            if expected is not None
            else None
        )
        return (manifest.inventory_sha256, bodies, expected, None, expected_sha)

    def _check_cache_binding(self):
        if self._cache_snapshot and self._cache_binding != (
            self._dsn,
            self.scope_id,
            self.archive_root,
        ):
            raise ChatRetrievalError("chat_retrieval_cache_binding_changed")

    def _check_cached_members(self, connection, identity, metadata):
        snapshot, bodies, expected, cached_members, expected_sha = metadata
        header = connection.execute(
            "SELECT v.expected_count,v.expected_sha256,v.state,v.scope_id,v.snapshot_sha256 "
            "FROM pao_rag.views v WHERE v.view_id=%s",
            (identity,),
        ).fetchone()
        if header != (len(expected), expected_sha, "ready", self.scope_id, snapshot):
            raise ChatRetrievalError("chat_retrieval_index_incomplete")
        rows = connection.execute(
            "SELECT member.message_id,member.source_fp,member.record_sha,member.component_candidate_id,"
            "(r.message_id=member.message_id AND r.source_fp=member.source_fp AND c.state='ready' "
            "AND pm.source=r.body_source AND pm.body_sha256=r.body_source->>'sha256' "
            "AND pm.body_bytes=(r.body_source->>'size')::bigint),r.body_source "
            "FROM pao_rag.members member LEFT JOIN pao_rag.records r ON r.record_sha=member.record_sha "
            "LEFT JOIN pao_passages.candidates c ON c.candidate_id=member.component_candidate_id "
            "LEFT JOIN pao_passages.messages pm ON pm.candidate_id=member.component_candidate_id "
            "AND pm.message_id=member.message_id WHERE member.view_id=%s ORDER BY member.message_id",
            (identity,),
        ).fetchall()
        if len(rows) != len(expected) or any(
            row[4] is not True
            or row[0] not in bodies
            or row[5] != bodies[row[0]].model_dump(mode="json")
            for row in rows
        ):
            raise ChatRetrievalError("chat_retrieval_index_incomplete")
        members = {row[0]: (row[1], row[2], row[3]) for row in rows}
        if (
            len(members) != len(rows)
            or {message: values[:2] for message, values in members.items()} != dict(expected)
            or (cached_members is not None and members != dict(cached_members))
        ):
            raise ChatRetrievalError("chat_retrieval_index_incomplete")
        return (snapshot, bodies, expected, MappingProxyType(members), expected_sha)

    def assert_current(self, snapshot, *, deadline=None):
        try:
            if deadline is None:
                assert_current_snapshot(self._dsn, self.scope_id, snapshot)
            else:
                assert_current_snapshot(self._dsn, self.scope_id, snapshot, deadline=deadline)
            if self.metadata_enabled:
                self.metadata_store.assert_current(self.scope_id, snapshot, deadline=deadline)
        except Exception:  # noqa: BLE001 -- never expose private database errors
            raise ChatRetrievalError("chat_retrieval_snapshot_unavailable") from None

    def search(self, query, limit=8):
        expression = _expression(query, limit)
        try:
            if self.metadata_enabled:
                snapshot, candidates = self.candidate_search(query, limit=20)
                return snapshot, self.verify_hits(candidates[:limit], snapshot, max_hits=8)
            return self._search(expression, limit)
        except ChatRetrievalError:
            raise
        except Exception:  # noqa: BLE001 -- fixed boundary for private source/PG errors
            raise ChatRetrievalError("chat_retrieval_unavailable") from None

    def _search(self, expression, limit):
        return self._select(expression, limit, verify_originals=True)

    def candidate_search(self, query, limit=20, *, deadline=None):
        """Provisional scoped keyword ranks only; originals MUST be verified later.

        No archive path access or model call occurs here. Text/identity/source are
        checked against the captured accepted catalog, but not original file bytes.
        """
        expression = _expression(query, limit, maximum=20)
        try:
            deadline = (
                deadline
                if deadline is not None or not self.metadata_enabled
                else time.monotonic() + 90
            )
            snapshot, hits = self._select(
                expression, limit, verify_originals=False, deadline=deadline
            )
            if self.metadata_enabled:
                from pao.hybrid_math import metadata_rank_fusion

                messages = self.metadata_store.search(
                    self.scope_id,
                    snapshot,
                    _expression(query, limit, maximum=20, email_addresses=True),
                    deadline=deadline,
                    limit=20,
                )
                metadata_hits = self._message_candidates(messages, expression, snapshot, deadline)
                hits = metadata_rank_fusion(
                    [_hit(item) for item in hits], metadata_hits, limit=limit
                )
            return snapshot, hits
        except ChatRetrievalError:
            raise
        except Exception:  # noqa: BLE001 -- no private PG/source diagnostics
            raise ChatRetrievalError("chat_retrieval_unavailable") from None

    def _message_candidates(self, messages, expression, snapshot, deadline):
        # One provisional passage per parent, preferring body lexical relevance. No body/vector
        # identity changes; independent selected-index/original proof still follows fusion.
        if len(messages) > 20 or any(not re.fullmatch(r"[a-f0-9]{64}", mid) for mid in messages):
            raise ChatRetrievalError("chat_metadata_query_invalid")
        with connect(self._dsn) as raw:
            raw.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            c = _CaptureBudget(raw, deadline, max_seconds=15)
            rows = (
                c.execute(
                    "WITH q AS (SELECT websearch_to_tsquery('simple'::regconfig,%s) query) SELECT DISTINCT ON (p.message_id) p.passage_id,p.message_id,p.start_offset,p.end_offset,p.body,m.body_sha256,m.source FROM pao_rag.members member JOIN pao_passages.passages p ON p.candidate_id=member.component_candidate_id AND p.message_id=member.message_id JOIN pao_passages.messages m ON m.candidate_id=p.candidate_id AND m.message_id=p.message_id,q WHERE member.view_id=%s AND p.message_id=ANY(%s) ORDER BY p.message_id,ts_rank_cd(p.search,q.query) DESC,p.start_offset LIMIT 20",
                    (expression, view_identity(self.scope_id, snapshot), messages),
                ).fetchall()
                if messages
                else []
            )
        indexed = {
            mid: _hit(
                {
                    "passage_id": pid,
                    "message_id": mid,
                    "start": start,
                    "end": end,
                    "text": body,
                    "body_sha256": sha,
                    "source": source,
                }
            )
            for pid, mid, start, end, body, sha, source in rows
        }
        # Messages without body passages remain unanswerable by this body-evidence slice.
        return [indexed[mid] for mid in messages if mid in indexed]

    def metadata_for_hits(self, hits, snapshot):
        if not self.metadata_enabled:
            return {}
        if not isinstance(hits, (tuple, list)) or len(hits) > 8:
            raise ChatRetrievalError("chat_metadata_selection_invalid")
        from pao.email_metadata import read_metadata

        deadline = time.monotonic() + 30
        manifest, records = self.metadata_store.ready(self.scope_id, snapshot, deadline=deadline)
        messages = {m.message_id: m for m in manifest.messages}
        budget = _OriginalBudget(
            TrialLimits(
                max_messages=8, max_files=8, max_input_bytes=512 * 1024, deadline_seconds=30
            ),
            deadline,
        )
        selected = {}
        for hit in hits:
            mid = _hit(hit)["message_id"]
            if mid not in messages or mid not in records:
                raise ChatRetrievalError("chat_metadata_parent_invalid")
            if mid not in selected:
                actual = read_metadata(private_root(self.archive_root), messages[mid], budget)
                if actual != records[mid]:
                    raise ChatRetrievalError("chat_metadata_original_mismatch")
                selected[mid] = actual.model_dump(mode="json")
        self.assert_current(snapshot, deadline=deadline)
        return selected

    def resolve_sources(self, refs):
        """Resolve recorded exact references, not a new relevance search or model assertion."""
        from pao.conversational_evidence import SourceReference

        if (
            not isinstance(refs, (tuple, list))
            or not 1 <= len(refs) <= 4
            or any(not isinstance(r, SourceReference) for r in refs)
        ):
            raise ChatRetrievalError("source_reference_invalid")
        deadline = time.monotonic() + 90
        if self.metadata_enabled:
            manifest, _ = self.metadata_store.ready(
                self.scope_id, self._capture_metadata(deadline)[0], deadline=deadline
            )
        else:
            manifest, _ = _capture(self._dsn, self.scope_id, max_records=50000, deadline=deadline)
        snapshot = manifest.inventory_sha256
        hits = []
        with connect(self._dsn) as raw:
            raw.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            c = _CaptureBudget(raw, deadline, max_seconds=15)
            for ref in refs:
                rows = c.execute(
                    "SELECT p.passage_id,p.message_id,p.start_offset,p.end_offset,p.body,m.body_sha256,m.source FROM pao_rag.members member JOIN pao_passages.passages p ON p.candidate_id=member.component_candidate_id AND p.message_id=member.message_id JOIN pao_passages.messages m ON m.candidate_id=p.candidate_id AND m.message_id=p.message_id WHERE member.view_id=%s AND p.message_id=%s AND m.body_sha256=%s AND p.start_offset=%s AND p.end_offset=%s LIMIT 2",
                    (
                        view_identity(self.scope_id, snapshot),
                        ref.message_id,
                        ref.body_sha256,
                        ref.start,
                        ref.end,
                    ),
                ).fetchall()
                if len(rows) != 1:
                    raise ChatRetrievalError("source_reference_not_current")
                pid, mid, start, end, text, sha, source = rows[0]
                hits.append(
                    _hit(
                        {
                            "passage_id": pid,
                            "message_id": mid,
                            "start": start,
                            "end": end,
                            "text": text,
                            "body_sha256": sha,
                            "source": source,
                        }
                    )
                )
        hits = self.verify_hits(hits, snapshot, max_hits=4, deadline=deadline)
        metadata = self.metadata_for_hits(hits, snapshot)
        for ref in refs:
            if ref.metadata_sha256 is not None and (
                ref.message_id not in metadata
                or metadata[ref.message_id]["source"]["sha256"] != ref.metadata_sha256
            ):
                raise ChatRetrievalError("source_reference_metadata_changed")
        self.assert_current(snapshot, deadline=deadline)
        return snapshot, hits, metadata

    def verify_hits(self, hits, snapshot, *, max_hits=16, deadline=None):
        """Verify only CURRENT indexed selections, then independently hash originals.

        Self-consistent caller-provided passage IDs are not authority. Every exact
        core must also exist in this scope's ready view at the accepted snapshot.
        Ranking metadata is intentionally excluded from the normalized result.
        """
        if (
            type(max_hits) is not int
            or not 1 <= max_hits <= 16
            or not isinstance(hits, (tuple, list))
            or len(hits) > max_hits
            or not isinstance(snapshot, str)
            or not re.fullmatch(r"[a-f0-9]{64}", snapshot)
        ):
            raise ChatRetrievalError("chat_retrieval_verification_invalid")
        try:
            requested = [_hit(item) for item in hits]
            if len({item["passage_id"] for item in requested}) != len(requested):
                raise ChatRetrievalError("chat_retrieval_verification_invalid")
            _, selected = self._select(
                "",
                max_hits,
                verify_originals=True,
                requested=requested,
                expected_snapshot=snapshot,
                max_files=16,
                deadline=deadline,
            )
            return [_hit(item) for item in selected]
        except ChatRetrievalError:
            raise
        except Exception:  # noqa: BLE001 -- no private files/PG/errors in caller output
            raise ChatRetrievalError("chat_retrieval_unavailable") from None

    def _select(
        self,
        expression,
        limit,
        *,
        verify_originals,
        requested=None,
        expected_snapshot=None,
        max_files=8,
        deadline=None,
    ):
        self._check_cache_binding()
        budget = _OriginalBudget(
            TrialLimits(
                max_messages=max_files,
                max_files=max_files,
                deadline_seconds=15,
                max_input_bytes=32 * 1024 * 1024,
            ),
            deadline,
        )
        if deadline is not None:
            deadline = min(deadline, budget.started + budget.limits.deadline_seconds)
            budget.deadline = deadline
        budget.check()
        # Preserve ordinary search's archive-root validation even for no results.
        # Provisional ranks and index-membership checks need no filesystem access.
        archive = (
            private_root(self.archive_root) if verify_originals and requested is None else None
        )
        metadata = self._capture_metadata(deadline)
        budget.check()
        snapshot, bodies = metadata[:2]
        if expected_snapshot is not None and expected_snapshot != snapshot:
            raise ChatRetrievalError("chat_retrieval_snapshot_unavailable")
        identity = view_identity(self.scope_id, snapshot)
        self.assert_current(snapshot, **({"deadline": deadline} if deadline is not None else {}))
        with connect(self._dsn) as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            if deadline is not None:
                c = _CaptureBudget(c, deadline, max_seconds=10)
            c.execute("SET LOCAL statement_timeout='10s'")
            c.execute("SET LOCAL lock_timeout='3s'")
            current = c.execute(
                "SELECT f.snapshot_sha256,s.ready_view_id FROM pao_intake.folders f JOIN pao_rag.scopes s ON s.scope_id=f.grant_id WHERE f.grant_id=%s",
                (self.scope_id,),
            ).fetchone()
            if current != (snapshot, identity):
                raise ChatRetrievalError("chat_retrieval_snapshot_unavailable")
            if self._cache_snapshot:
                metadata = self._check_cached_members(c, identity, metadata)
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
            if requested is not None:
                rows = (
                    c.execute(
                        "SELECT member.component_candidate_id,p.passage_id,p.message_id,p.start_offset,p.end_offset,p.body,m.body_sha256,m.source,p.version "
                        "FROM pao_rag.members member JOIN pao_passages.passages p ON p.candidate_id=member.component_candidate_id AND p.message_id=member.message_id "
                        "JOIN pao_passages.messages m ON m.candidate_id=p.candidate_id AND m.message_id=p.message_id "
                        "WHERE member.view_id=%s AND p.passage_id=ANY(%s) LIMIT %s",
                        (identity, [item["passage_id"] for item in requested], limit + 1),
                    ).fetchall()
                    if requested
                    else []
                )
            else:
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
        hits = []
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
            hits.append(item | {"candidate_id": candidate, "view_id": identity, "version": version})
        if requested is not None:
            indexed = {item["passage_id"]: item for item in hits}
            if (
                len(indexed) != len(hits)
                or len(hits) != len(requested)
                or any(
                    item["passage_id"] not in indexed or _hit(indexed[item["passage_id"]]) != item
                    for item in requested
                )
            ):
                raise ChatRetrievalError("chat_retrieval_not_indexed")
            hits = [indexed[item["passage_id"]] for item in requested]
        if verify_originals and hits:
            archive, verified = (
                archive if archive is not None else private_root(self.archive_root),
                {},
            )
            for item in hits:
                pointer = Source.model_validate_json(json.dumps(item["source"]))
                key = pointer.model_dump_json()
                if key not in verified:
                    raw = _read_source(archive, pointer, budget, keep=True, maximum=4 * 1024 * 1024)
                    verified[key] = raw.decode("utf-8")
                original = verified[key]
                if (
                    item["end"] > len(original)
                    or original[item["start"] : item["end"]] != item["text"]
                ):
                    raise ChatRetrievalError("chat_retrieval_passage_mismatch")
        budget.check()
        self.assert_current(snapshot, **({"deadline": deadline} if deadline is not None else {}))
        if self._cache_snapshot and self._snapshot_cache is None:
            self._snapshot_cache = metadata
        return snapshot, hits
