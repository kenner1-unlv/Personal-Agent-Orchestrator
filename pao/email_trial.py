"""One owner-authorized, source-cited email excerpt through the existing bot transport.

No polling, model inference, service modification or ongoing retrieval authority. Credentials
are consumed only in this deterministic application boundary, never returned in diagnostics.
"""

import argparse
import hashlib
import json
import os
import stat
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from pao.chat_config import ChatConfig, in_source_tree, private_text
from pao.chat_identity import Owner
from pao.chat_transport import BoundaryError, RetryLater, TelegramTransport
from pao.export_store import private_root, sync_directory


class EmailTrialError(ValueError):
    """Fixed code only; never private data, credentials, paths or raw errors."""


class OneShotGrant(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    version: Literal[1] = 1
    grant_id: UUID
    enabled: bool = False
    expires_at: datetime
    scope_id: UUID
    sender_query: str = Field(min_length=1, max_length=256)
    reader_database_url_file: str
    cache_root: str
    archive_root: str
    bootstrap_trial_root: str | None = None
    chat_settings_file: str
    chat_settings_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    owner_file: str
    owner_binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


def _private_bytes(path):
    path = Path(path).expanduser()
    if not path.is_absolute() or path.is_symlink() or in_source_tree(path):
        raise EmailTrialError("email_trial_private_file_invalid")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_size > 16384
            or info.st_nlink != 1
            or os.name != "nt"
            and (info.st_uid != os.getuid() or info.st_mode & 0o077)
        ):
            raise EmailTrialError("email_trial_private_file_invalid")
        raw = handle.read(16385)
    if len(raw) > 16384:
        raise EmailTrialError("email_trial_private_file_invalid")
    return raw


def _expiry(grant):
    if not grant.enabled:
        raise EmailTrialError("email_trial_disabled")
    now = datetime.now(UTC)
    if grant.expires_at.tzinfo is None or grant.expires_at <= now:
        raise EmailTrialError("email_trial_expired")
    if (grant.expires_at - now).total_seconds() > 3600:
        raise EmailTrialError("email_trial_expiry_limit")


def _bindings(grant):
    settings = _private_bytes(grant.chat_settings_file)
    owner_raw = _private_bytes(grant.owner_file)
    if (
        hashlib.sha256(settings).hexdigest() != grant.chat_settings_sha256
        or hashlib.sha256(owner_raw).hexdigest() != grant.owner_binding_sha256
    ):
        raise EmailTrialError("email_trial_binding_changed")
    data = tomllib.loads(settings.decode("utf-8"))
    if (
        Path(data["owner_file"]).expanduser().resolve()
        != Path(grant.owner_file).expanduser().resolve()
    ):
        raise EmailTrialError("email_trial_binding_changed")
    owner = json.loads(owner_raw)
    if set(owner) != {"user_id", "chat_id", "next_offset"}:
        raise EmailTrialError("email_trial_binding_changed")
    return Owner(owner["user_id"], owner["chat_id"])


def _claim_directory(grant):
    # Moving/copying a grant file cannot create another attempt for the same paired owner/UUID.
    parent = private_root(Path(grant.owner_file).expanduser().parent)
    root = parent / "email-trial-claims"
    if root.is_symlink():
        raise EmailTrialError("email_trial_claim_root_invalid")
    root.mkdir(mode=0o700, exist_ok=True)
    root = private_root(root)
    # The claim file fsync cannot persist a newly created directory's parent entry.
    # Persist it before any claim or send, including when another invocation created it.
    sync_directory(parent)
    return root


def _state(path, data, *, exclusive=False):
    raw = json.dumps(data, sort_keys=True).encode()
    if exclusive:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
    else:
        staged = path.parent / (".state-" + uuid4().hex)
        descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staged, path)
    sync_directory(path.parent)


def run_trial(
    grant_path, *, selector=None, current_check=None, config_factory=None, transport_factory=None
):
    claim = None
    state = {}
    transport = None
    send_started = False
    acknowledged = False
    selection_status = None
    verified = False
    try:
        raw = _private_bytes(grant_path)
        grant = OneShotGrant.model_validate_json(raw)
        grant_sha = hashlib.sha256(raw).hexdigest()
        _expiry(grant)
        expected_owner = _bindings(grant)
        claim = _claim_directory(grant) / (str(grant.grant_id) + ".json")
        state = {
            "version": 1,
            "grant_id": str(grant.grant_id),
            "grant_sha256": grant_sha,
            "state": "claimed",
            "started_at": datetime.now(UTC).isoformat(),
        }
        try:
            _state(claim, state, exclusive=True)
        except FileExistsError:
            return {"code": "email_trial_used", "delivery_confirmed": False}

        if selector is None or current_check is None:
            from pao.email_extract import assert_current_snapshot, select_latest_email

            selector = select_latest_email if selector is None else selector
            if current_check is None:

                def current_check(dsn, scope, snapshot):
                    assert_current_snapshot(dsn, scope, snapshot)
                    return True

        dsn = private_text(Path(grant.reader_database_url_file))
        selected = selector(
            dsn,
            grant.scope_id,
            Path(grant.cache_root),
            Path(grant.archive_root),
            bootstrap={"trial_root": grant.bootstrap_trial_root}
            if grant.bootstrap_trial_root
            else None,
            sender_query=grant.sender_query,
            deadline_seconds=90,
        )
        selection_status = selected.status
        verified = selected.citation_verified is True
        if selection_status not in {"selected", "missing", "ambiguous_sender", "ambiguous_latest"}:
            raise EmailTrialError("email_trial_selection_invalid")
        if selection_status == "selected" and not verified:
            raise EmailTrialError("email_trial_citation_invalid")
        if not isinstance(selected.message_text, str) or not 0 < len(selected.message_text) <= 3500:
            raise EmailTrialError("email_trial_output_invalid")
        if current_check(dsn, grant.scope_id, selected.snapshot_sha256) is not True:
            raise EmailTrialError("email_trial_stale")
        _expiry(grant)
        if hashlib.sha256(_private_bytes(grant_path)).hexdigest() != grant_sha:
            raise EmailTrialError("email_trial_binding_changed")
        if _bindings(grant) != expected_owner:
            raise EmailTrialError("email_trial_binding_changed")
        config = (config_factory or ChatConfig)(Path(grant.chat_settings_file))
        owner, _ = config.owner()
        if (
            owner != expected_owner
            or Path(config.owner_file).expanduser().resolve()
            != Path(grant.owner_file).expanduser().resolve()
        ):
            raise EmailTrialError("email_trial_binding_changed")
        transport = (transport_factory or TelegramTransport)(config.token)
        # Last fresh checks before durable send-started. Never blindly replay any attempt.
        _expiry(grant)
        if (
            _bindings(grant) != owner
            or current_check(dsn, grant.scope_id, selected.snapshot_sha256) is not True
        ):
            raise EmailTrialError("email_trial_stale")
        if hashlib.sha256(_private_bytes(grant_path)).hexdigest() != grant_sha:
            raise EmailTrialError("email_trial_binding_changed")
        _expiry(grant)
        state.update(
            state="send_started", selection_status=selection_status, citation_verified=verified
        )
        _state(claim, state)
        send_started = True
        receipt = transport.send(owner.chat_id, selected.message_text)
        if type(receipt) is not int or receipt <= 0:
            raise BoundaryError("invalid_send_receipt")
        acknowledged = True
        state.update(state="sent", message_id=receipt)
        _state(claim, state)
        return {
            "code": "email_trial_sent",
            "delivery_confirmed": True,
            "selection_status": selection_status,
            "citation_verified": verified,
        }
    except RetryLater:
        code, final = "email_trial_rejected", "rejected"
    except BoundaryError:
        code, final = "email_trial_uncertain", "uncertain"
    except EmailTrialError as error:
        code, final = str(error), "failed"
    except Exception:  # noqa: BLE001 -- private data/config/token/transport errors never enter output
        code = "email_trial_uncertain" if send_started else "email_trial_failed"
        final = "uncertain" if send_started else "failed"
    finally:
        if transport:
            try:
                transport.close()
            except Exception:  # noqa: BLE001, S110 -- never emit private close diagnostics
                pass
    if claim and state:
        try:
            state.update(state=final)
            _state(claim, state)
        except Exception:  # noqa: BLE001, S110 -- the durable existing claim still blocks replay
            pass
    return {
        "code": code,
        "delivery_confirmed": acknowledged,
        "selection_status": selection_status,
        "citation_verified": verified,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grant", required=True, type=Path)
    args = parser.parse_args()
    result = run_trial(args.grant)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["code"] == "email_trial_sent" else 2


if __name__ == "__main__":
    raise SystemExit(main())
