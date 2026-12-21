"""Bounded official Trello transport. No runtime persistence or inferred authorization.

Callers must durably record upload intent *before* calling upload, and reconcile any
uncertain intent with verify_upload only; never replay POST after process restart.
Credentials are loaded afresh per operation from a trusted private local callback.
HTTP error bodies, headers, URLs and exception text are never returned or logged.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import StrEnum
from threading import Lock
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import httpx

_private_request: ContextVar[bool] = ContextVar("trello_private_request", default=False)
MAX_CATALOG_CARDS = 256


class _PrivateHTTPFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not _private_request.get()


_private_http_filter = _PrivateHTTPFilter()


def _protect_http_logs() -> None:
    # httpx logs complete request URLs at INFO; presigned download URLs are secrets.
    # Context-local filtering leaves unrelated requests and application logs untouched.
    for name in (
        "httpx",
        "httpcore.connection",
        "httpcore.http11",
        "httpcore.http2",
        "httpcore.proxy",
        "httpcore.socks",
    ):
        logger = logging.getLogger(name)
        if _private_http_filter not in logger.filters:
            logger.addFilter(_private_http_filter)


class TrelloState(StrEnum):
    READY = "ready"
    AUTH_REQUIRED = "auth_required"
    INCOMPLETE = "incomplete"
    DENIED = "denied"
    UNCERTAIN = "uncertain"
    ABSENT = "absent"
    VERIFIED = "verified"


@dataclass(frozen=True)
class TrelloCredentials:
    key: str = field(repr=False)
    token: str = field(repr=False)


@dataclass(frozen=True)
class TrelloItem:
    id: str
    name: str
    board_id: str = ""
    size: int | None = None
    list_id: str = ""
    list_name: str = ""
    card_url: str | None = None


@dataclass(frozen=True)
class TrelloResult:
    state: TrelloState
    reason: str
    boards: tuple[TrelloItem, ...] = ()
    cards: tuple[TrelloItem, ...] = ()
    attachments: tuple[TrelloItem, ...] = ()
    attachment_id: str | None = None
    sha256: str | None = None
    posted: bool = False
    attachment_name: str | None = None
    attachment_filename: str | None = None
    card_url: str | None = None
    mime_type: str | None = None


@dataclass(frozen=True)
class TrelloLimits:
    deadline_seconds: float = 30
    request_seconds: float = 10
    max_calls: int = 64
    max_items: int = 500
    max_response_bytes: int = 2 * 1024 * 1024
    max_attachment_bytes: int = 10 * 1024 * 1024
    max_total_bytes: int = 30 * 1024 * 1024

    def __post_init__(self) -> None:
        if any(
            not math.isfinite(v) or v <= 0 for v in (self.deadline_seconds, self.request_seconds)
        ):
            raise ValueError("invalid transport time bounds")
        if any(
            type(v) is not int or v <= 0
            for v in (
                self.max_calls,
                self.max_items,
                self.max_response_bytes,
                self.max_attachment_bytes,
                self.max_total_bytes,
            )
        ):
            raise ValueError("invalid transport size bounds")


class _Stop(Exception):
    def __init__(self, state: TrelloState, reason: str):
        self.state, self.reason = state, reason


def _id(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9]{1,64}", value):
        raise _Stop(TrelloState.INCOMPLETE, "invalid_remote_metadata")
    return value


def _item(value: object, *, board: str = "") -> TrelloItem:
    if not isinstance(value, dict):
        raise _Stop(TrelloState.INCOMPLETE, "invalid_remote_metadata")
    name = value.get("name", "")
    if not isinstance(name, str) or len(name) > 1024:
        raise _Stop(TrelloState.INCOMPLETE, "invalid_remote_metadata")
    return TrelloItem(_id(value.get("id")), name, board)


def _card_url(short_link: object) -> str | None:
    if isinstance(short_link, str) and re.fullmatch(r"[a-zA-Z0-9]{8}", short_link):
        return "https://trello.com/c/" + short_link
    return None


def _label(value: object, *, flat: bool = False) -> str | None:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= (255 if flat else 1024)
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
        or "://" in value
        or "?" in value
    ):
        return None
    if flat and (value in {".", ".."} or "/" in value or "\\" in value):
        return None
    return value


def _verified_metadata(row: dict[str, Any], card: TrelloItem) -> dict[str, str | None]:
    filename = _label(row.get("fileName"), flat=True)
    if filename is None:
        prefix = f"/1/cards/{card.id}/attachments/{_id(row.get('id'))}/download/"
        # Extract only a flat basename; never return a signed URL or query value.
        for key in ("url", "downloadURL"):
            value = row.get(key)
            if not isinstance(value, str) or len(value) > 8192:
                continue
            try:
                parsed = urlsplit(value)
                if (
                    parsed.scheme != "https"
                    or parsed.hostname not in {"api.trello.com", "trello.com"}
                    or parsed.username
                    or parsed.password
                    or parsed.port not in (None, 443)
                    or not parsed.path.startswith(prefix)
                ):
                    continue
                filename = _label(unquote(parsed.path[len(prefix) :]), flat=True)
            except ValueError:
                continue
            if filename is not None:
                break
    mime = row.get("mimeType")
    if not isinstance(mime, str) or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9.+_-]{0,126}/[a-zA-Z0-9][a-zA-Z0-9.+_-]{0,126}",
        mime,
    ):
        mime = None
    return {
        "attachment_name": _label(row.get("name")),
        "attachment_filename": filename,
        "card_url": card.card_url,
        "mime_type": mime,
    }


@dataclass
class _Operation:
    headers: dict[str, str] = field(repr=False)
    calls: int = 0
    total_bytes: int = 0
    post_started: bool = False


class TrelloClient:
    """Only reads configured boards/cards, or uploads hash-bound bytes to those cards.

    allowed_board_ids and download_hosts come from trusted private configuration, not
    document/model output. download_hosts are exact CDN hostnames; no wildcards.
    API requests only target https://api.trello.com/1. Redirects are followed manually
    only for downloads and never carry Authorization to a CDN. No HTTP retry occurs.
    """

    def __init__(
        self,
        credential_loader: Callable[[], TrelloCredentials | None],
        allowed_board_ids: frozenset[str],
        *,
        download_hosts: frozenset[str] = frozenset(),
        limits: TrelloLimits = TrelloLimits(),
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not allowed_board_ids or any(
            not isinstance(v, str) or not re.fullmatch(r"[a-zA-Z0-9]{1,64}", v)
            for v in allowed_board_ids
        ):
            raise ValueError("explicit board allowlist required")
        if len(allowed_board_ids) > limits.max_items:
            raise ValueError("board allowlist exceeds bound")
        if any(
            not re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", h)
            or "." not in h
            or h in {"api.trello.com", "trello.com"}
            for h in download_hosts
        ):
            raise ValueError("invalid exact CDN hostname")
        self._loader = credential_loader
        self._boards = frozenset(allowed_board_ids)
        self._hosts = frozenset(download_hosts)
        self._limits = limits
        self._transport = transport
        # Defensive same-process fence; callers provide the authoritative durable fence.
        self._attempted: set[tuple[str, str]] = set()
        self._operation_lock = Lock()

    def probe(self) -> TrelloResult:
        return self._run("probe")

    def catalog(self) -> TrelloResult:
        """Current allowed boards and their current cards; never enumerate other boards."""
        return self._run("catalog")

    def list_attachments(self, card_id: str) -> TrelloResult:
        return self._run("list", card_id=card_id)

    def verify_upload(self, card_id: str, source_bytes: bytes, source_sha256: str) -> TrelloResult:
        """Read-only content reconciliation; absent is not permission to retry an intent."""
        return self._run("verify", card_id=card_id, data=source_bytes, digest=source_sha256)

    def verify_attachment(
        self,
        card_id: str,
        attachment_id: str,
        source_bytes: bytes,
        source_sha256: str,
    ) -> TrelloResult:
        """Verify one exact historical attachment identity, never another same-hash file."""
        return self._run(
            "verify_exact",
            card_id=card_id,
            expected_attachment_id=attachment_id,
            data=source_bytes,
            digest=source_sha256,
        )

    def upload(
        self,
        card_id: str,
        filename: str,
        source_bytes: bytes,
        source_sha256: str,
    ) -> TrelloResult:
        """Deduplicate by actual remote bytes, POST once, independently read back bytes."""
        return self._run(
            "upload",
            card_id=card_id,
            filename=filename,
            data=source_bytes,
            digest=source_sha256,
        )

    def _run(self, action: str, **kwargs: Any) -> TrelloResult:
        if not self._operation_lock.acquire(blocking=False):
            return TrelloResult(TrelloState.INCOMPLETE, "concurrent_operation_refused")
        try:
            return self._run_once(action, **kwargs)
        finally:
            self._operation_lock.release()

    def _run_once(self, action: str, **kwargs: Any) -> TrelloResult:
        # Sync entry points deliberately refuse nested loops instead of spawning hidden workers.
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            return TrelloResult(TrelloState.INCOMPLETE, "active_event_loop")
        try:
            credentials = self._loader()
            if not isinstance(credentials, TrelloCredentials):
                return TrelloResult(TrelloState.AUTH_REQUIRED, "credentials_unavailable")
            if any(
                not isinstance(v, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,512}", v)
                for v in (credentials.key, credentials.token)
            ):
                return TrelloResult(TrelloState.AUTH_REQUIRED, "credentials_unavailable")
        except Exception:  # noqa: BLE001 - private credential-provider failures must be redacted.
            return TrelloResult(TrelloState.AUTH_REQUIRED, "credentials_unavailable")
        operation = _Operation(
            {
                "Authorization": (
                    f'OAuth oauth_consumer_key="{credentials.key}", oauth_token="{credentials.token}"'
                )
            }
        )
        return asyncio.run(self._execute(operation, action, **kwargs))

    async def _execute(self, op: _Operation, action: str, **kwargs: Any) -> TrelloResult:
        _protect_http_logs()
        privacy_token = _private_request.set(True)
        try:
            async with asyncio.timeout(self._limits.deadline_seconds):
                async with httpx.AsyncClient(
                    transport=self._transport,
                    follow_redirects=False,
                    trust_env=False,
                    timeout=self._limits.request_seconds,
                ) as client:
                    return await self._perform(client, op, action, **kwargs)
        except _Stop as exc:
            state = TrelloState.UNCERTAIN if op.post_started else exc.state
            return TrelloResult(state, exc.reason, posted=op.post_started)
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - redact transport internals.
            state = TrelloState.UNCERTAIN if op.post_started else TrelloState.INCOMPLETE
            return TrelloResult(state, "transport_unavailable", posted=op.post_started)
        finally:
            _private_request.reset(privacy_token)

    async def _read(
        self,
        client: httpx.AsyncClient,
        op: _Operation,
        method: str,
        url: str,
        *,
        authenticated: bool = True,
        cap: int | None = None,
        **kwargs: Any,
    ) -> tuple[int, bytes, str | None]:
        if op.calls >= self._limits.max_calls:
            raise _Stop(TrelloState.INCOMPLETE, "call_budget_exhausted")
        op.calls += 1
        if method == "POST":
            op.post_started = True
        async with client.stream(
            method,
            url,
            headers=op.headers if authenticated else {},
            **kwargs,
        ) as response:
            if response.status_code in (401, 403):
                raise _Stop(TrelloState.AUTH_REQUIRED, "authorization_unavailable")
            if response.status_code in (301, 302, 303, 307, 308):
                return response.status_code, b"", response.headers.get("location")
            if not 200 <= response.status_code < 300:
                raise _Stop(TrelloState.INCOMPLETE, "remote_unavailable")
            data = bytearray()
            limit = cap if cap is not None else self._limits.max_response_bytes
            async for chunk in response.aiter_bytes():
                op.total_bytes += len(chunk)
                if len(data) + len(chunk) > limit or op.total_bytes > self._limits.max_total_bytes:
                    raise _Stop(TrelloState.INCOMPLETE, "byte_budget_exhausted")
                data.extend(chunk)
            return response.status_code, bytes(data), None

    async def _json(
        self,
        client: httpx.AsyncClient,
        op: _Operation,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> Any:
        status, data, _ = await self._read(
            client,
            op,
            method,
            "https://api.trello.com/1" + path,
            **kwargs,
        )
        if status != 200:
            raise _Stop(TrelloState.INCOMPLETE, "unexpected_api_status")
        try:
            return json.loads(data)
        except (ValueError, UnicodeError):
            raise _Stop(TrelloState.INCOMPLETE, "invalid_remote_metadata") from None

    def _rows(self, data: Any) -> list[dict[str, Any]]:
        if not isinstance(data, list) or len(data) >= self._limits.max_items:
            raise _Stop(TrelloState.INCOMPLETE, "catalog_bound_reached")
        if any(not isinstance(row, dict) for row in data):
            raise _Stop(TrelloState.INCOMPLETE, "invalid_remote_metadata")
        return data

    async def _card(self, client: httpx.AsyncClient, op: _Operation, card_id: str) -> TrelloItem:
        _id(card_id)
        card = await self._json(
            client,
            op,
            "GET",
            f"/cards/{card_id}",
            params={"fields": "idBoard,name,closed,shortLink"},
        )
        item = _item(card)
        board = card.get("idBoard")
        if item.id != card_id or board not in self._boards or card.get("closed") is not False:
            raise _Stop(TrelloState.DENIED, "card_not_in_allowed_open_board")
        return TrelloItem(item.id, item.name, board, card_url=_card_url(card.get("shortLink")))

    async def _attachments(
        self,
        client: httpx.AsyncClient,
        op: _Operation,
        card_id: str,
    ) -> list[dict[str, Any]]:
        return self._rows(
            await self._json(
                client,
                op,
                "GET",
                f"/cards/{card_id}/attachments",
                params={"fields": "id,name,fileName,bytes,isUpload,url,mimeType"},
            )
        )

    async def _download(
        self,
        client: httpx.AsyncClient,
        op: _Operation,
        card_id: str,
        row: dict[str, Any],
    ) -> bytes:
        attachment_id = _id(row.get("id"))
        url = row.get("downloadURL") or row.get("url")
        prefix = f"/1/cards/{card_id}/attachments/{attachment_id}/download/"
        for _ in range(3):
            if not isinstance(url, str) or len(url) > 8192:
                raise _Stop(TrelloState.INCOMPLETE, "unsafe_download_destination")
            parsed = urlsplit(url)
            if (
                parsed.scheme != "https"
                or parsed.username
                or parsed.password
                or parsed.port not in (None, 443)
                or parsed.fragment
            ):
                raise _Stop(TrelloState.INCOMPLETE, "unsafe_download_destination")
            authenticated = parsed.hostname == "api.trello.com"
            if parsed.hostname == "trello.com":
                # Metadata may use the website URL. The documented programmatic route
                # is the SAME exact card/attachment path on api.trello.com. Never send
                # OAuth to a website/CDN or rely on copied browser cookies.
                if not parsed.path.startswith(prefix) or parsed.query:
                    raise _Stop(TrelloState.INCOMPLETE, "unsafe_download_destination")
                filename = unquote(parsed.path[len(prefix) :])
                if (
                    not filename
                    or filename in {".", ".."}
                    or any(c in "/\\" or ord(c) < 32 for c in filename)
                ):
                    raise _Stop(TrelloState.INCOMPLETE, "unsafe_download_destination")
                url = "https://api.trello.com" + prefix + quote(filename, safe="")
                parsed = urlsplit(url)
                authenticated = True
            if authenticated:
                if not parsed.path.startswith(prefix) or parsed.query:
                    raise _Stop(TrelloState.INCOMPLETE, "unsafe_download_destination")
            elif parsed.hostname not in self._hosts:
                raise _Stop(TrelloState.INCOMPLETE, "unsafe_download_destination")
            status, data, redirect = await self._read(
                client,
                op,
                "GET",
                url,
                authenticated=authenticated,
                cap=self._limits.max_attachment_bytes,
            )
            if status == 200:
                return data
            if redirect is None:
                break
            url = redirect
        raise _Stop(TrelloState.INCOMPLETE, "download_redirect_bound")

    async def _find(
        self,
        client: httpx.AsyncClient,
        op: _Operation,
        card_id: str,
        digest: str,
    ) -> dict[str, Any] | None:
        for row in await self._attachments(client, op, card_id):
            _item(row)
            if row.get("isUpload") is not True:
                continue
            data = await self._download(client, op, card_id, row)
            if hashlib.sha256(data).hexdigest() == digest:
                return row
        return None

    async def _perform(
        self,
        client: httpx.AsyncClient,
        op: _Operation,
        action: str,
        *,
        card_id: str = "",
        data: bytes = b"",
        digest: str = "",
        filename: str = "",
        expected_attachment_id: str = "",
    ) -> TrelloResult:
        if action in ("probe", "catalog"):
            boards, cards = [], []
            for board_id in sorted(self._boards):
                row = await self._json(
                    client, op, "GET", f"/boards/{board_id}", params={"fields": "name,closed"}
                )
                board = _item(row)
                if board.id != board_id or row.get("closed") is not False:
                    raise _Stop(TrelloState.DENIED, "allowed_board_unavailable")
                boards.append(board)
                if action == "catalog":
                    lists = self._rows(
                        await self._json(
                            client,
                            op,
                            "GET",
                            f"/boards/{board_id}/lists",
                            params={"fields": "name", "filter": "open"},
                        )
                    )
                    list_names = {_item(row).id: _item(row).name for row in lists}
                    rows = self._rows(
                        await self._json(
                            client,
                            op,
                            "GET",
                            f"/boards/{board_id}/cards",
                            params={
                                "fields": "name,idBoard,idList,closed,shortLink",
                                "filter": "open",
                                "limit": self._limits.max_items,
                            },
                        )
                    )
                    for card in rows:
                        if card.get("idBoard") != board_id or card.get("closed") is not False:
                            raise _Stop(TrelloState.DENIED, "invalid_card_board")
                        item = _item(card, board=board_id)
                        list_id = _id(card.get("idList"))
                        if list_id not in list_names:
                            raise _Stop(TrelloState.INCOMPLETE, "card_list_unavailable")
                        cards.append(
                            TrelloItem(
                                item.id,
                                item.name,
                                board_id,
                                list_id=list_id,
                                list_name=list_names[list_id],
                                card_url=_card_url(card.get("shortLink")),
                            )
                        )
                    if len(cards) >= self._limits.max_items:
                        raise _Stop(TrelloState.INCOMPLETE, "catalog_bound_reached")
            return TrelloResult(
                TrelloState.READY,
                "current_remote_catalog",
                boards=tuple(boards),
                cards=tuple(cards),
            )
        if action == "verify_exact":
            _id(expected_attachment_id)
        card = await self._card(client, op, card_id)
        if action == "list":
            items = []
            for row in await self._attachments(client, op, card_id):
                item = _item(row)
                items.append(item)
            return TrelloResult(
                TrelloState.READY, "current_remote_attachments", attachments=tuple(items)
            )
        if (
            type(data) is not bytes
            or len(data) > self._limits.max_attachment_bytes
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or hashlib.sha256(data).hexdigest() != digest
        ):
            raise _Stop(TrelloState.DENIED, "source_hash_binding_failed")
        if action == "verify_exact":
            remote = await self._json(
                client,
                op,
                "GET",
                f"/cards/{card_id}/attachments/{expected_attachment_id}",
            )
            if _item(remote).id != expected_attachment_id or remote.get("isUpload") is not True:
                raise _Stop(TrelloState.INCOMPLETE, "exact_attachment_identity_mismatch")
            actual = await self._download(client, op, card_id, remote)
            card = await self._card(client, op, card_id)
            if hashlib.sha256(actual).hexdigest() != digest:
                return TrelloResult(
                    TrelloState.ABSENT,
                    "exact_attachment_hash_mismatch",
                    attachment_id=expected_attachment_id,
                )
            return TrelloResult(
                TrelloState.VERIFIED,
                "exact_attachment_content_verified",
                attachment_id=expected_attachment_id,
                sha256=digest,
                **_verified_metadata(remote, card),
            )
        existing = await self._find(client, op, card_id, digest)
        if existing:
            card = await self._card(client, op, card_id)
            return TrelloResult(
                TrelloState.VERIFIED,
                "remote_content_verified",
                attachment_id=_id(existing["id"]),
                sha256=digest,
                **_verified_metadata(existing, card),
            )
        if action == "verify":
            return TrelloResult(TrelloState.ABSENT, "no_current_content_match")
        if (
            not filename
            or len(filename) > 180
            or filename in (".", "..")
            or any(c in filename for c in "/\\\r\n")
            or any(ord(c) < 32 for c in filename)
        ):
            raise _Stop(TrelloState.DENIED, "invalid_filename")
        key = (card_id, digest)
        if key in self._attempted:
            return TrelloResult(TrelloState.UNCERTAIN, "prior_intent_requires_reconciliation")
        if len(self._attempted) >= self._limits.max_items:
            return TrelloResult(TrelloState.INCOMPLETE, "intent_memory_bound_reached")
        # Re-check current membership directly before the only permitted mutation.
        await self._card(client, op, card_id)
        self._attempted.add(key)
        row = await self._json(
            client,
            op,
            "POST",
            f"/cards/{card_id}/attachments",
            files={"file": (filename, data, "application/octet-stream")},
            data={"name": filename},
        )
        attachment_id = _item(row).id
        # Do not trust POST metadata: get the current attachment and hash actual bytes.
        card = await self._card(client, op, card_id)
        remote = await self._json(
            client,
            op,
            "GET",
            f"/cards/{card_id}/attachments/{quote(attachment_id, safe='')}",
        )
        if _item(remote).id != attachment_id or remote.get("isUpload") is not True:
            raise _Stop(TrelloState.UNCERTAIN, "upload_readback_unverified")
        actual = await self._download(client, op, card_id, remote)
        if hashlib.sha256(actual).hexdigest() != digest:
            raise _Stop(TrelloState.UNCERTAIN, "upload_readback_hash_mismatch")
        return TrelloResult(
            TrelloState.VERIFIED,
            "uploaded_content_verified",
            attachment_id=attachment_id,
            sha256=digest,
            posted=True,
            **_verified_metadata(remote, card),
        )
