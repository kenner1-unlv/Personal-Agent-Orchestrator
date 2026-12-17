"""One owner-invoked, source-cited latest-email extraction. No transport/model or writes.

Selection.message_text is PRIVATE owner-transport data, never coding-agent/log output.
Only safe_summary() is suitable for operational diagnostics. All database work is read-only.
"""

import hashlib
import json
import math
import re
import stat
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import getaddresses
from pathlib import Path
from typing import Literal
from uuid import UUID

from pao.cleanup_snapshot import make_manifest
from pao.cleanup_trial import TrialLimits, _Budget, _read_source
from pao.corpus import no_link
from pao.evidence_cleanup import CanonicalEmail
from pao.export_store import private_root
from pao.intake_store import verify_intake_schema
from pao.knowledge import Source
from pao.passage_store import verify_passage_schema
from pao.rag_process import read_record
from pao.rag_views import source_fingerprint, verify_rag_schema, view_identity
from pao.schema import connect

SMTP = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}"
)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})")


class EmailExtractError(ValueError):
    """Fixed public-safe code, never sender/query/subject/body or credential/path values."""


@dataclass(frozen=True)
class Selection:
    status: Literal["selected", "missing", "ambiguous_sender", "ambiguous_latest"]
    message_text: str = field(repr=False)
    snapshot_sha256: str
    citation_verified: bool = False
    truncated: bool = False

    def safe_summary(self):
        return {
            "status": self.status,
            "citation_verified": self.citation_verified,
            "truncated": self.truncated,
        }


def _json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _identity(raw):
    if not isinstance(raw, str) or len(raw) > 2048 or any(char in raw for char in "\r\n\x00"):
        return None
    addresses = getaddresses([raw])
    if len(addresses) != 1 or not SMTP.fullmatch(addresses[0][1]):
        return None
    return addresses[0][1].casefold()


def _query(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or any(char in value for char in "\x00\r\n*?[]{}()^$|\\")
    ):
        raise EmailExtractError("email_sender_query_invalid")
    try:
        if len(value.encode()) > 256:
            raise EmailExtractError("email_sender_query_invalid")
    except UnicodeError:
        raise EmailExtractError("email_sender_query_invalid") from None
    value = value.strip()
    if "@" in value:
        if not SMTP.fullmatch(value):
            raise EmailExtractError("email_sender_query_invalid")
        return value.casefold(), None
    words = tuple(re.findall(r"[^\W_]+", value.casefold()))
    if not words:
        raise EmailExtractError("email_sender_query_invalid")
    return None, words


def _matches(raw, address, words):
    if not isinstance(raw, str):
        raise EmailExtractError("email_sender_metadata_invalid")
    if address is not None:
        # A malformed/multi-address envelope containing the requested identity must
        # become ambiguous, not disappear and permit an older apparently unique hit.
        identity = _identity(raw)
        if identity is not None:
            return identity == address
        return address in {match.casefold() for match in SMTP.findall(raw)}
    available = set(re.findall(r"[^\W_]+", raw.casefold()))
    return all(word in available for word in words)


def _received(value):
    if not isinstance(value, str) or not DATE.fullmatch(value):
        raise EmailExtractError("email_received_time_invalid")
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is None:
            raise ValueError("timezone")
        return parsed.astimezone(UTC)
    except ValueError:
        raise EmailExtractError("email_received_time_invalid") from None


def _scope(value):
    try:
        return value if isinstance(value, UUID) else UUID(value)
    except (ValueError, TypeError, AttributeError):
        raise EmailExtractError("email_scope_invalid") from None


class _CaptureBudget:
    """Optional shared caller deadline, including schema/catalog queries in capture."""

    def __init__(self, connection, deadline, *, max_seconds=15):
        self.connection, self.deadline, self.max_seconds = connection, deadline, max_seconds

    def check(self):
        try:
            remaining = self.deadline - time.monotonic()
            if (
                type(self.deadline) not in (int, float)
                or not math.isfinite(remaining)
                or remaining <= 0
            ):
                raise ValueError("deadline")
            return remaining
        except (ValueError, TypeError, OverflowError):
            raise EmailExtractError("email_capture_deadline") from None

    def execute(self, statement, parameters=None):
        remaining = self.check()
        self.connection.execute(
            "SELECT set_config('statement_timeout',%s,true)",
            (str(max(1, int(min(self.max_seconds, remaining) * 1000))),),
        )
        self.check()
        result = self.connection.execute(statement, parameters)
        self.check()
        return result


def _capture(dsn, scope_id, *, max_records, deadline=None):
    """One consistent source/view read; SELECT-only roles need no row-lock/UPDATE grants."""
    with connect(dsn) as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if deadline is not None:
            c = _CaptureBudget(c, deadline)
        c.execute("SET LOCAL statement_timeout='15s'")
        c.execute("SET LOCAL lock_timeout='5s'")
        verify_intake_schema(c)
        verify_rag_schema(c)
        verify_passage_schema(c)
        accepted = c.execute(
            "SELECT f.snapshot_sha256,s.inventory,s.sources FROM pao_intake.folders f JOIN pao_intake.snapshots s "
            "ON s.grant_id=f.grant_id AND s.sha256=f.snapshot_sha256 WHERE f.grant_id=%s",
            (scope_id,),
        ).fetchone()
        if not accepted:
            raise EmailExtractError("email_scope_unavailable")
        manifest = make_manifest(*accepted)
        if len(manifest.messages) > max_records:
            raise EmailExtractError("email_record_limit")
        expected = {m.message_id: source_fingerprint(m.sources) for m in manifest.messages}
        row = c.execute(
            "SELECT v.view_id,v.scope_id,v.snapshot_sha256,v.expected_count,v.expected_sha256,v.state "
            "FROM pao_rag.scopes s JOIN pao_rag.views v ON v.view_id=s.ready_view_id WHERE s.scope_id=%s",
            (scope_id,),
        ).fetchone()
        expected_sha = hashlib.sha256(_json(sorted(expected.items())).encode()).hexdigest()
        if row != (
            view_identity(scope_id, accepted[0]),
            scope_id,
            accepted[0],
            len(expected),
            expected_sha,
            "ready",
        ):
            raise EmailExtractError("email_rag_not_current")
        rows = c.execute(
            "SELECT m.message_id,m.source_fp,m.record_sha,m.component_candidate_id,r.message_id,r.source_fp,r.body_source,"
            "p.state,pm.body_sha256,pm.body_bytes,pm.source "
            "FROM pao_rag.members m LEFT JOIN pao_rag.records r ON r.record_sha=m.record_sha "
            "LEFT JOIN pao_passages.candidates p ON p.candidate_id=m.component_candidate_id "
            "LEFT JOIN pao_passages.messages pm ON pm.candidate_id=m.component_candidate_id AND pm.message_id=m.message_id "
            "WHERE m.view_id=%s ORDER BY m.message_id",
            (row[0],),
        ).fetchall()
        if len(rows) != len(expected) or {r[0]: r[1] for r in rows} != expected:
            raise EmailExtractError("email_rag_incomplete")
        messages = {m.message_id: m for m in manifest.messages}
        records = {}
        for (
            message,
            fp,
            record_sha,
            component,
            record_msg,
            record_fp,
            body,
            state,
            body_sha,
            size,
            component_source,
        ) in rows:
            if deadline is not None:
                c.check()
            actual = next(
                source.model_dump(mode="json")
                for source in messages[message].sources
                if source.filename == "body.txt"
            )
            if (
                (record_msg, record_fp, body) != (message, fp, actual)
                or state != "ready"
                or component_source != actual
                or (body_sha, size) != (actual["sha256"], actual["size"])
                or not isinstance(record_sha, str)
                or not re.fullmatch(r"[a-f0-9]{64}", record_sha)
                or component is None
            ):
                raise EmailExtractError("email_rag_incomplete")
            records[message] = record_sha
    return manifest, records


def assert_current_snapshot(dsn, scope_id, snapshot_sha256, *, deadline=None):
    scope_id = _scope(scope_id)
    if not isinstance(snapshot_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", snapshot_sha256):
        raise EmailExtractError("email_snapshot_invalid")
    with connect(dsn) as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if deadline is not None:
            c = _CaptureBudget(c, deadline, max_seconds=10)
        c.execute("SET LOCAL statement_timeout='10s'")
        row = c.execute(
            "SELECT f.snapshot_sha256,v.snapshot_sha256,v.scope_id,v.state FROM pao_intake.folders f "
            "JOIN pao_rag.scopes s ON s.scope_id=f.grant_id JOIN pao_rag.views v ON v.view_id=s.ready_view_id "
            "WHERE f.grant_id=%s",
            (scope_id,),
        ).fetchone()
    if row != (snapshot_sha256, snapshot_sha256, scope_id, "ready"):
        raise EmailExtractError("email_snapshot_stale")


def _charge_record(cache_root, message, record_sha, bootstrap, budget):
    paths = [cache_root / "records" / (record_sha + ".json")]
    if bootstrap is not None:
        trial = private_root(Path(bootstrap["trial_root"]))
        paths.append(private_root(trial / "messages") / (message + ".json"))
    charged = 0
    for path in paths:
        if path.exists() or path.is_symlink():
            info = no_link(path)
            if not stat.S_ISREG(info.st_mode) or info.st_size > 32 * 1024 * 1024:
                raise EmailExtractError("email_record_invalid")
            charged += info.st_size
    if budget.input_bytes + charged > budget.limits.max_input_bytes:
        raise EmailExtractError("email_input_limit")
    budget.input_bytes += charged
    budget.check()
    value = read_record(cache_root, message, record_sha, bootstrap=bootstrap)
    budget.check()
    return value


def _record(value, message, expected_fp):
    if not isinstance(value, dict) or value.get("message_id") != message.message_id:
        raise EmailExtractError("email_record_invalid")
    try:
        sources = tuple(Source.model_validate_json(json.dumps(s)) for s in value["sources"])
        canonical = CanonicalEmail.model_validate_json(json.dumps(value["canonical"]))
        marker = value["completion_metadata"]
    except (ValueError, TypeError, KeyError):
        raise EmailExtractError("email_record_invalid") from None
    actual = next(s for s in message.sources if s.filename == "body.txt")
    raw = canonical.original_text.encode()
    if (
        source_fingerprint(sources) != expected_fp
        or canonical.source_id != message.message_id
        or (canonical.original_sha256, len(raw)) != (actual.sha256, actual.size)
        or hashlib.sha256(raw).hexdigest() != actual.sha256
        or not isinstance(marker, dict)
        or type(marker.get("schemaVersion")) is not int
        or marker["schemaVersion"] != 1
        or marker.get("id") != message.message_id
    ):
        raise EmailExtractError("email_record_source_mismatch")
    return canonical, marker


def _units(text):
    return len(text.encode("utf-16-le")) // 2


def _clip(text, maximum):
    value = text[:maximum]
    while _units(value) > maximum:
        value = value[:-1]
    return value


def _format(identity, received, marker, body, message_id, container_sha):
    subject = marker.get("subject", "")
    if not isinstance(subject, str):
        raise EmailExtractError("email_subject_invalid")
    shown = _clip(subject, 600)
    heading = (
        "Latest matching email\nFrom: "
        + identity
        + "\nReceived (UTC): "
        + received.isoformat()
        + "\nSubject: "
        + shown
        + (" [subject truncated]" if shown != subject else "")
        + "\n\n"
    )
    citation = (
        "\n\nSource message_id: " + message_id + "\nOriginal message.msg SHA256: " + container_sha
    )
    allowance = min(1800, 3500 - _units(heading + citation) - 80)
    if allowance < 0:
        raise EmailExtractError("email_transport_limit")
    excerpt = _clip(body, allowance)
    truncated = excerpt != body
    label = "Excerpt (truncated):\n" if truncated else "Email body:\n"
    text = heading + label + excerpt + citation
    if len(text) > 3500 or _units(text) > 3500:
        raise EmailExtractError("email_transport_limit")
    return text, truncated


def select_latest_email(
    dsn,
    scope_id,
    cache_root,
    archive_root,
    *,
    bootstrap=None,
    sender_query: str,
    deadline_seconds=90,
    max_records=50000,
    max_input_bytes=512 * 1024 * 1024,
) -> Selection:
    if (
        type(deadline_seconds) is not int
        or not 1 <= deadline_seconds <= 90
        or type(max_records) is not int
        or not 1 <= max_records <= 50000
        or type(max_input_bytes) is not int
        or not 1 <= max_input_bytes <= 512 * 1024 * 1024
    ):
        raise EmailExtractError("email_limits_invalid")
    address, words = _query(sender_query)
    scope_id = _scope(scope_id)
    cache = private_root(Path(cache_root))
    archive = private_root(Path(archive_root))
    budget = _Budget(
        TrialLimits(
            max_messages=max_records,
            deadline_seconds=deadline_seconds,
            max_input_bytes=max_input_bytes,
        )
    )
    manifest, records = _capture(dsn, scope_id, max_records=max_records)
    budget.check()
    identities = set()
    unresolved = False
    best = None
    tied = False
    for message in manifest.messages:
        budget.check()
        value = _charge_record(
            cache, message.message_id, records[message.message_id], bootstrap, budget
        )
        canonical, marker = _record(value, message, source_fingerprint(message.sources))
        by_name = {s.filename: s for s in message.sources}
        actual_marker = _read_source(
            archive, by_name["complete.json"], budget, keep=True, maximum=65536
        )
        if json.loads(actual_marker.decode("utf-8-sig")) != marker:
            raise EmailExtractError("email_marker_mismatch")
        raw_sender = marker.get("sender", "")
        if not _matches(raw_sender, address, words):
            continue
        identity = _identity(raw_sender)
        if identity is None:
            unresolved = True
            continue
        identities.add(identity)
        received = _received(marker.get("receivedUtc"))
        if best is None or received > best[0]:
            best = (received, message, canonical, marker, identity)
            tied = False
        elif received == best[0] and message.message_id != best[1].message_id:
            tied = True
    budget.check()
    assert_current_snapshot(dsn, scope_id, manifest.inventory_sha256)
    if unresolved or len(identities) > 1:
        return Selection(
            "ambiguous_sender",
            "The sender name matches multiple or unresolved email identities. Please specify the exact email address.",
            manifest.inventory_sha256,
        )
    if best is None:
        return Selection(
            "missing",
            "No matching sender was found in the current accepted email snapshot.",
            manifest.inventory_sha256,
        )
    if tied:
        return Selection(
            "ambiguous_latest",
            "Multiple matching emails share the latest received timestamp. Please narrow the request.",
            manifest.inventory_sha256,
        )
    received, message, canonical, marker, identity = best
    by_name = {s.filename: s for s in message.sources}
    final_marker = _read_source(archive, by_name["complete.json"], budget, keep=True, maximum=65536)
    body = _read_source(archive, by_name["body.txt"], budget, keep=True, maximum=4 * 1024 * 1024)
    _read_source(archive, by_name["message.msg"], budget, keep=False)
    if (
        json.loads(final_marker.decode("utf-8-sig")) != marker
        or body != canonical.original_text.encode()
    ):
        raise EmailExtractError("email_selected_source_changed")
    text, truncated = _format(
        identity,
        received,
        marker,
        canonical.original_text,
        message.message_id,
        by_name["message.msg"].sha256,
    )
    budget.check()
    assert_current_snapshot(dsn, scope_id, manifest.inventory_sha256)
    return Selection("selected", text, manifest.inventory_sha256, True, truncated)
