"""Durable verified-success recording into existing legacy stores, never remote upload.

The JSON ledger is the commit point. If SQLite mirroring fails, replay the same
verified evidence to repair it. This module never creates a missing ledger/index,
never overwrites conflicting history and never reconstructs an old record.
Legacy counters/cards are preserved, not recomputed: their semantics are unverified.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pao.chat_config import SOURCE_ROOT
from pao.corpus import no_link
from pao.trello_client import TrelloResult, TrelloState


@dataclass(frozen=True)
class VerifiedSuccess:
    sha256: str
    card_id: str
    attachment_id: str
    name: str
    source_path: str
    source_message_ids: tuple[str, ...]
    supplier: str
    reference: str
    card_url: str
    attachment_url: str
    mime_type: str
    size: int
    verified_utc: str
    file_name: str | None = None


@dataclass(frozen=True)
class CommitResult:
    state: str
    reason: str
    ledger_durable: bool = False
    index_mirrored: bool = False


class _Held(Exception):
    pass


def _raw_identity(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9]{1,64}", value):
        raise _Held("legacy_identity_invalid")
    return value


def _legacy_identity(card: object, attachment: object) -> tuple[str, str, str | None]:
    """Validate exact historical identities, returning API IDs plus an optional workspace.

    ARIs are identity metadata, never authority. The caller must still verify the exact
    card/attachment through the current board-scoped remote transport. Originals are
    never rewritten, and a malformed identifier is never treated as an absent record.
    """
    card_match = (
        re.fullmatch(
            r"ari:cloud:trello::card/workspace/([0-9a-f]{24})/([0-9a-f]{24})",
            card,
        )
        if isinstance(card, str)
        else None
    )
    if card_match:
        workspace, card_id = card_match.groups()
    else:
        workspace, card_id = None, _raw_identity(card)
    attachment_match = (
        re.fullmatch(
            r"ari:cloud:trello::attachment/card/workspace/([0-9a-f]{24})/([0-9a-f]{24})/([0-9a-f]{24})",
            attachment,
        )
        if isinstance(attachment, str)
        else None
    )
    if attachment_match:
        attachment_workspace, parent_card, attachment_id = attachment_match.groups()
        if parent_card != card_id or (workspace is not None and workspace != attachment_workspace):
            raise _Held("legacy_identity_parent_mismatch")
        workspace = attachment_workspace
    else:
        attachment_id = _raw_identity(attachment)
    return card_id, attachment_id, workspace


def _guard(path: Path) -> None:
    if not path.is_absolute() or path.resolve() != path:
        raise _Held("noncanonical_store_path")
    if SOURCE_ROOT in path.parents or any(
        (parent / "PROJECT_SCOPE.md").is_file() and (parent / "pao").is_dir()
        for parent in path.parents
    ):
        raise _Held("store_in_pao_source")
    for ancestor in path.parents:
        no_link(ancestor)
    info = no_link(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise _Held("store_not_regular")
    if os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise _Held("store_permissions_invalid")


@contextmanager
def _lock(path: Path):
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    if os.path.lexists(path):
        _guard(path)
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise _Held("lock_not_regular")
        if os.name == "nt":
            import msvcrt

            # Byte-range locks survive file replacement and release on process death.
            if info.st_size == 0:
                os.write(fd, b"0")
                os.fsync(fd)
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except OSError:
                raise _Held("store_writer_busy") from None
        else:
            import fcntl

            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise _Held("store_writer_busy") from None
        yield
    finally:
        os.close(fd)


def _fsync_parent(path: Path) -> None:
    if os.name != "nt":
        fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _read_ledger(path: Path) -> tuple[bytes, dict]:
    _guard(path)
    if path.stat().st_size > 16 * 1024**2:
        raise _Held("ledger_size_exceeded")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        raw = stream.read(16 * 1024**2 + 1)
    if len(raw) > 16 * 1024**2:
        raise _Held("ledger_size_exceeded")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise _Held("duplicate_ledger_key")
            result[key] = value
        return result

    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("bySha256"), dict)
        or not isinstance(data.get("observedRemoteAttachments"), dict)
    ):
        raise _Held("ledger_schema_unsupported")
    return raw, data


def _atomic_ledger(path: Path, original: bytes, data: dict) -> None:
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(raw) > 16 * 1024**2:
        raise _Held("ledger_size_exceeded")
    fd, temporary = tempfile.mkstemp(prefix=".pao-verified-", suffix=".tmp", dir=path.parent)
    temp_path = Path(temporary)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        _guard(path)
        # Other cooperating writers use our sidecar lock. Detect uncoordinated changes too.
        if path.read_bytes() != original:
            raise _Held("ledger_changed_during_commit")
        os.replace(temp_path, path)
        _fsync_parent(path)
    finally:
        temp_path.unlink(missing_ok=True)


_COLUMNS = (
    "sha256",
    "supplier",
    "reference",
    "status",
    "card_url",
    "attachment_id",
    "attachment_url",
    "source_path",
    "uploaded_sha256",
    "representation",
)


def _validate(evidence: VerifiedSuccess, proof: TrelloResult) -> None:
    if (
        not isinstance(evidence, VerifiedSuccess)
        or not isinstance(proof, TrelloResult)
        or proof.state != TrelloState.VERIFIED
        or proof.sha256 != evidence.sha256
        or proof.attachment_id != evidence.attachment_id
        or not re.fullmatch(r"[a-f0-9]{64}", evidence.sha256)
    ):
        raise _Held("current_remote_hash_proof_required")
    if any(
        not re.fullmatch(r"[a-zA-Z0-9]{1,64}", value)
        for value in (evidence.card_id, evidence.attachment_id)
    ):
        raise _Held("invalid_remote_identity")
    if (
        type(evidence.size) is not int
        or evidence.size < 0
        or not isinstance(evidence.source_message_ids, tuple)
        or not evidence.source_message_ids
        or len(evidence.source_message_ids) > 1000
    ):
        raise _Held("original_reference_required")
    values = (
        evidence.name,
        evidence.source_path,
        evidence.supplier,
        evidence.reference,
        evidence.card_url,
        evidence.attachment_url,
        evidence.mime_type,
        *evidence.source_message_ids,
        *((evidence.file_name,) if evidence.file_name is not None else ()),
    )
    if any(
        not isinstance(v, str) or not v or len(v) > 4096 or any(ord(c) < 32 for c in v)
        for v in values
    ):
        raise _Held("invalid_evidence_metadata")
    if (
        (proof.attachment_name is not None and proof.attachment_name != evidence.name)
        or (
            proof.attachment_filename is not None
            and proof.attachment_filename != (evidence.file_name or evidence.name)
        )
        or (proof.card_url is not None and proof.card_url != evidence.card_url)
        or (proof.mime_type is not None and proof.mime_type != evidence.mime_type)
    ):
        raise _Held("current_remote_metadata_mismatch")
    moment = datetime.fromisoformat(evidence.verified_utc)
    if moment.utcoffset() is None or moment.utcoffset().total_seconds() != 0:
        raise _Held("utc_verification_time_required")


class VerifiedCommit:
    """Trusted deterministic caller supplies current transport proof and original refs.

    The existing operational Git workspace is permitted; PAO source/build roots are
    refused. Both stores must exist before construction/use. Advisory locking requires
    every automation writer of this ledger to use this same sidecar lock protocol.
    """

    def __init__(self, ledger_path: Path, index_path: Path):
        self.ledger_path = Path(ledger_path)
        self.index_path = Path(index_path)

    def record(self, evidence: VerifiedSuccess, proof: TrelloResult) -> CommitResult:
        durable = False
        connection = None
        try:
            _validate(evidence, proof)
            _guard(self.ledger_path)
            _guard(self.index_path)
            with _lock(self.ledger_path.with_name(self.ledger_path.name + ".pao-verified.lock")):
                original, ledger = _read_ledger(self.ledger_path)
                connection = sqlite3.connect(
                    self.index_path.as_uri() + "?mode=rw", uri=True, timeout=1, isolation_level=None
                )
                deadline = time.monotonic() + 5
                connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
                connection.execute("PRAGMA synchronous=FULL")
                connection.execute("BEGIN IMMEDIATE")
                fields = {row[1] for row in connection.execute("PRAGMA table_info(trello_files)")}
                if not set(_COLUMNS) <= fields:
                    raise _Held("existing_index_schema_unsupported")
                values = (
                    evidence.sha256,
                    evidence.supplier,
                    evidence.reference,
                    "uploaded_verified",
                    evidence.card_url,
                    evidence.attachment_id,
                    evidence.attachment_url,
                    evidence.source_path,
                    evidence.sha256,
                    "original",
                )
                columns = ",".join(_COLUMNS)
                existing_rows = connection.execute(
                    f"SELECT {columns} FROM trello_files WHERE sha256=?",
                    (evidence.sha256,),
                ).fetchmany(2)
                if len(existing_rows) > 1 or (existing_rows and existing_rows[0] != values):
                    raise _Held("existing_index_record_conflict")
                record = {
                    "sha256": evidence.sha256,
                    "supplier": evidence.supplier,
                    "reference": evidence.reference,
                    "status": "uploaded_verified",
                    "cardId": evidence.card_id,
                    "cardUrl": evidence.card_url,
                    "attachmentId": evidence.attachment_id,
                    "attachmentUrl": evidence.attachment_url,
                    "name": evidence.name,
                    "sourcePath": evidence.source_path,
                    "sourceMessageIds": list(evidence.source_message_ids),
                }
                observed = {
                    "id": evidence.attachment_id,
                    "name": evidence.name,
                    "fileName": evidence.file_name or evidence.name,
                    "url": evidence.attachment_url,
                    "mimeType": evidence.mime_type,
                    "bytes": evidence.size,
                    "isUpload": True,
                }
                old = ledger["bySha256"].get(evidence.sha256)
                old_remote = ledger["observedRemoteAttachments"].get(evidence.attachment_id)
                for previous, expected in ((old, record), (old_remote, observed)):
                    if previous is not None and (
                        not isinstance(previous, dict)
                        or any(previous.get(key) != value for key, value in expected.items())
                    ):
                        raise _Held("existing_ledger_record_conflict")
                changed = old is None or old_remote is None
                if changed:
                    if old is None:
                        ledger["bySha256"][evidence.sha256] = record
                    if old_remote is None:
                        ledger["observedRemoteAttachments"][evidence.attachment_id] = observed
                    ledger["updatedUtc"] = evidence.verified_utc
                    _atomic_ledger(self.ledger_path, original, ledger)
                durable = True
                if not existing_rows:
                    placeholders = ",".join("?" for _ in _COLUMNS)
                    connection.execute(
                        f"INSERT INTO trello_files({columns}) VALUES({placeholders})", values
                    )
                connection.execute("COMMIT")
                return CommitResult(
                    "recorded" if changed else "replayed",
                    "verified_success_recorded",
                    ledger_durable=True,
                    index_mirrored=True,
                )
        except _Held as exc:
            return CommitResult("index_pending" if durable else "held", str(exc), durable)
        except Exception:  # noqa: BLE001 - private store paths/data/errors must never escape.
            return CommitResult(
                "index_pending" if durable else "held", "verified_commit_unavailable", durable
            )
        finally:
            if connection is not None:
                connection.close()

    def existing_card(self, sha: str) -> str | None:
        """Compatibility routing hint; exact verification must use existing_identity."""
        identity = self.existing_identity(sha)
        return None if identity is None else identity[0]

    def existing_identity(self, sha: str) -> tuple[str, str] | None:
        """Historical exact identity hint; failure is never indistinguishable from absence."""
        try:
            if not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha):
                raise ValueError("legacy_lookup_unavailable")
            _, ledger = _read_ledger(self.ledger_path)
            if sha not in ledger["bySha256"]:
                return None
            old = ledger["bySha256"][sha]
            if not isinstance(old, dict) or old.get("sha256") != sha:
                raise ValueError("legacy_lookup_unavailable")
            card, attachment, _ = _legacy_identity(old.get("cardId"), old.get("attachmentId"))
            return card, attachment
        except Exception:  # noqa: BLE001 - private legacy data must not escape.
            raise ValueError("legacy_lookup_unavailable") from None

    def reconcile_existing(self, sha: str, card: str, proof: TrelloResult) -> CommitResult:
        """Repair a missing mirror using unchanged historical metadata plus current SHA proof.

        No source bytes, remote calls or ledger mutation occur. Missing representation
        remains SQL NULL; uploaded_sha256 comes from actual remote-byte verification.
        """
        connection = None
        durable = False
        try:
            if (
                not isinstance(sha, str)
                or not re.fullmatch(r"[a-f0-9]{64}", sha)
                or not isinstance(proof, TrelloResult)
                or proof.state != TrelloState.VERIFIED
                or proof.sha256 != sha
            ):
                raise _Held("current_remote_hash_proof_required")
            _guard(self.ledger_path)
            _guard(self.index_path)
            with _lock(self.ledger_path.with_name(self.ledger_path.name + ".pao-verified.lock")):
                _, ledger = _read_ledger(self.ledger_path)
                old = ledger["bySha256"].get(sha)
                if not isinstance(old, dict) or old.get("sha256") != sha:
                    raise _Held("existing_ledger_identity_conflict")
                historical_card, historical_attachment, historical_workspace = _legacy_identity(
                    old.get("cardId"),
                    old.get("attachmentId"),
                )
                if historical_card != _raw_identity(card) or historical_attachment != _raw_identity(
                    proof.attachment_id
                ):
                    raise _Held("existing_ledger_identity_conflict")
                keys = ("supplier", "reference", "status", "cardUrl", "attachmentUrl", "sourcePath")
                if any(
                    not isinstance(old.get(key), str)
                    or not old[key]
                    or len(old[key]) > 4096
                    or any(ord(c) < 32 for c in old[key])
                    for key in keys
                ):
                    raise _Held("legacy_metadata_missing_or_invalid")
                refs = old.get("sourceMessageIds")
                if (
                    not isinstance(refs, list)
                    or not refs
                    or len(refs) > 1000
                    or any(
                        not isinstance(ref, str)
                        or not ref
                        or len(ref) > 4096
                        or any(ord(c) < 32 for c in ref)
                        for ref in refs
                    )
                ):
                    raise _Held("original_reference_required")
                representation = old.get("representation")
                if representation is not None and (
                    not isinstance(representation, str)
                    or not representation
                    or len(representation) > 128
                ):
                    raise _Held("legacy_metadata_missing_or_invalid")
                connection = sqlite3.connect(
                    self.index_path.as_uri() + "?mode=rw", uri=True, timeout=1, isolation_level=None
                )
                deadline = time.monotonic() + 5
                connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
                connection.execute("PRAGMA synchronous=FULL")
                connection.execute("BEGIN IMMEDIATE")
                fields = {row[1] for row in connection.execute("PRAGMA table_info(trello_files)")}
                if not set(_COLUMNS) <= fields:
                    raise _Held("existing_index_schema_unsupported")
                values = (
                    sha,
                    old["supplier"],
                    old["reference"],
                    old["status"],
                    old["cardUrl"],
                    old["attachmentId"],
                    old["attachmentUrl"],
                    old["sourcePath"],
                    proof.sha256,
                    representation,
                )
                columns = ",".join(_COLUMNS)
                existing = connection.execute(
                    f"SELECT {columns} FROM trello_files WHERE sha256=?",
                    (sha,),
                ).fetchmany(2)
                if len(existing) > 1:
                    raise _Held("existing_index_record_conflict")
                if existing:
                    row = dict(zip(_COLUMNS, existing[0], strict=True))
                    try:
                        index_card, index_attachment, index_workspace = _legacy_identity(
                            old["cardId"],
                            row["attachment_id"],
                        )
                    except _Held:
                        raise _Held("existing_index_identity_conflict") from None
                    if (
                        row["sha256"] != sha
                        or index_card != historical_card
                        or index_attachment != historical_attachment
                        or (
                            historical_workspace is not None
                            and index_workspace is not None
                            and historical_workspace != index_workspace
                        )
                        or row["card_url"] != old["cardUrl"]
                        or row["uploaded_sha256"] not in (None, "", sha)
                    ):
                        raise _Held("existing_index_identity_conflict")
                durable = True
                if not existing:
                    placeholders = ",".join("?" for _ in _COLUMNS)
                    connection.execute(
                        f"INSERT INTO trello_files({columns}) VALUES({placeholders})", values
                    )
                connection.execute("COMMIT")
                return CommitResult("replayed", "existing_verified_mirror_reconciled", True, True)
        except _Held as exc:
            return CommitResult("index_pending" if durable else "held", str(exc), durable)
        except Exception:  # noqa: BLE001 - redact private store errors and content.
            return CommitResult(
                "index_pending" if durable else "held", "verified_commit_unavailable", durable
            )
        finally:
            if connection is not None:
                connection.close()
