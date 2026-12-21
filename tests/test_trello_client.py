"""Synthetic-only transport fixtures. Never connect to Trello or private sources."""

import asyncio
import hashlib
import logging
import time

import httpx
import pytest

from pao.trello_client import (
    TrelloClient,
    TrelloCredentials,
    TrelloLimits,
    TrelloState,
)

DATA = b"synthetic invoice fixture"
DIGEST = hashlib.sha256(DATA).hexdigest()
CREDS = TrelloCredentials("syntheticKey", "syntheticToken")
BOARD = {"id": "boardA", "name": "Synthetic board", "closed": False}
CARD = {
    "id": "cardA",
    "name": "Synthetic card",
    "idBoard": "boardA",
    "idList": "listA",
    "closed": False,
}
URL = "https://api.trello.com/1/cards/cardA/attachments/attachmentA/download/fixture.txt"
ATTACHMENT = {
    "id": "attachmentA",
    "name": "fixture.txt",
    "isUpload": True,
    "bytes": len(DATA),
    "url": URL,
}


class FakeTrello:
    def __init__(self):
        self.requests = []
        self.card = dict(CARD)
        self.rows = []
        self.remote_bytes = DATA
        self.post_error = None
        self.auth = True
        self.redirect = None

    def __call__(self, request):
        self.requests.append(request)
        assert "key=" not in str(request.url) and "token=" not in str(request.url)
        path = request.url.path
        if not self.auth:
            return httpx.Response(401, text="secret server failure content")
        if request.method == "POST":
            if self.post_error:
                raise self.post_error
            self.rows = [dict(ATTACHMENT)]
            return httpx.Response(200, json=ATTACHMENT)
        if path == "/1/boards/boardA":
            return httpx.Response(200, json=BOARD)
        if path == "/1/boards/boardA/lists":
            return httpx.Response(200, json=[{"id": "listA", "name": "Synthetic list"}])
        if path == "/1/boards/boardA/cards":
            return httpx.Response(200, json=[self.card])
        if path == "/1/cards/cardA":
            return httpx.Response(200, json=self.card)
        if path == "/1/cards/cardA/attachments":
            return httpx.Response(200, json=self.rows)
        if path == "/1/cards/cardA/attachments/attachmentA":
            return httpx.Response(200, json=ATTACHMENT)
        if "/download/" in path:
            if self.redirect:
                return httpx.Response(302, headers={"Location": self.redirect})
            return httpx.Response(200, content=self.remote_bytes)
        if request.url.host == "cdn.example.test":
            assert "authorization" not in request.headers
            return httpx.Response(200, content=self.remote_bytes)
        raise AssertionError("unexpected synthetic request")

    @property
    def posts(self):
        return [r for r in self.requests if r.method == "POST"]


def client(fake, **kwargs):
    return TrelloClient(
        lambda: CREDS, frozenset({"boardA"}), transport=httpx.MockTransport(fake), **kwargs
    )


def test_missing_credentials_and_loader_exception_are_private():
    calls = []

    def loader():
        calls.append(1)

    adapter = TrelloClient(loader, frozenset({"boardA"}))
    assert adapter.probe().state == TrelloState.AUTH_REQUIRED
    assert adapter.catalog().state == TrelloState.AUTH_REQUIRED
    assert len(calls) == 2

    def failure():
        raise ValueError("synthetic secret loader detail")

    result = TrelloClient(failure, frozenset({"boardA"})).probe()
    assert result.reason == "credentials_unavailable"
    assert "secret" not in repr(result)
    assert "syntheticToken" not in repr(CREDS)


def test_website_download_metadata_uses_documented_api_route_not_browser_auth():
    fake = FakeTrello()
    fake.rows = [{**ATTACHMENT, "url": URL.replace("api.trello.com", "trello.com")}]
    result = client(fake).verify_upload("cardA", DATA, DIGEST)
    assert result.state == TrelloState.VERIFIED
    downloads = [r for r in fake.requests if "/download/" in r.url.path]
    assert len(downloads) == 1 and downloads[0].url.host == "api.trello.com"
    assert "authorization" in downloads[0].headers
    assert not any(r.url.host == "trello.com" for r in fake.requests)


def test_auth_failure_then_recovery_reload_credentials():
    fake = FakeTrello()
    fake.auth = False
    loads = []

    def loader():
        loads.append(1)
        return CREDS

    adapter = TrelloClient(loader, frozenset({"boardA"}), transport=httpx.MockTransport(fake))
    assert adapter.probe().state == TrelloState.AUTH_REQUIRED
    fake.auth = True
    assert adapter.probe().state == TrelloState.READY
    assert len(loads) == 2
    assert fake.requests[-1].headers["authorization"] == (
        'OAuth oauth_consumer_key="syntheticKey", oauth_token="syntheticToken"'
    )


def test_catalog_current_board_list_card_not_unrelated_boards():
    fake = FakeTrello()
    result = client(fake).catalog()
    assert result.state == TrelloState.READY
    assert result.boards[0].id == "boardA"
    assert result.cards[0].board_id == "boardA"
    assert result.cards[0].list_id == "listA"
    assert result.cards[0].list_name == "Synthetic list"
    assert not any("members" in r.url.path for r in fake.requests)


def test_attachments_current_listing():
    fake = FakeTrello()
    fake.rows = [dict(ATTACHMENT)]
    result = client(fake).list_attachments("cardA")
    assert result.state == TrelloState.READY
    assert result.attachments[0].id == "attachmentA"


@pytest.mark.parametrize("action", ["upload", "verify", "list"])
def test_actual_wrong_board_denied_before_attachments_or_post(action):
    fake = FakeTrello()
    fake.card["idBoard"] = "unapprovedBoard"
    adapter = client(fake)
    if action == "upload":
        result = adapter.upload("cardA", "fixture.txt", DATA, DIGEST)
    elif action == "verify":
        result = adapter.verify_upload("cardA", DATA, DIGEST)
    else:
        result = adapter.list_attachments("cardA")
    assert result.state == TrelloState.DENIED
    assert len(fake.requests) == 1
    assert not fake.posts


def test_duplicate_hash_uses_actual_readback_not_name_size():
    fake = FakeTrello()
    fake.rows = [dict(ATTACHMENT, name="unrelated-name", bytes=987)]
    result = client(fake).upload("cardA", "new-name.txt", DATA, DIGEST)
    assert result.state == TrelloState.VERIFIED
    assert result.sha256 == DIGEST and result.attachment_id == "attachmentA"
    assert not result.posted and not fake.posts
    assert any("/download/" in r.url.path for r in fake.requests)


def test_matching_filename_and_size_do_not_claim_matching_hash():
    fake = FakeTrello()
    fake.rows = [dict(ATTACHMENT)]
    fake.remote_bytes = b"wrong remote bytes"
    result = client(fake).verify_upload("cardA", DATA, DIGEST)
    assert result.state == TrelloState.ABSENT
    assert result.sha256 is None
    assert not fake.posts


def test_success_upload_independent_readback():
    fake = FakeTrello()
    result = client(fake).upload("cardA", "fixture.txt", DATA, DIGEST)
    assert result.state == TrelloState.VERIFIED and result.posted
    assert result.sha256 == DIGEST
    assert len(fake.posts) == 1
    assert DATA in fake.posts[0].content
    assert fake.requests[-2].url.path.endswith("/attachments/attachmentA")
    assert "/download/" in fake.requests[-1].url.path


def test_wrong_readback_after_post_is_uncertain():
    fake = FakeTrello()
    fake.remote_bytes = b"wrong remote bytes"
    result = client(fake).upload("cardA", "fixture.txt", DATA, DIGEST)
    assert result.state == TrelloState.UNCERTAIN and result.posted
    assert result.sha256 is None
    assert len(fake.posts) == 1


def test_uncertain_post_not_retried_and_explicit_read_only_reconciliation():
    fake = FakeTrello()
    fake.post_error = httpx.ReadTimeout("synthetic secret exception detail")
    adapter = client(fake)
    first = adapter.upload("cardA", "fixture.txt", DATA, DIGEST)
    assert first.state == TrelloState.UNCERTAIN and first.posted
    second = adapter.upload("cardA", "fixture.txt", DATA, DIGEST)
    assert second.state == TrelloState.UNCERTAIN and len(fake.posts) == 1
    assert "secret" not in repr(first)
    # Simulate server accepting the original request despite the lost response.
    fake.rows = [dict(ATTACHMENT)]
    result = adapter.verify_upload("cardA", DATA, DIGEST)
    assert result.state == TrelloState.VERIFIED
    assert len(fake.posts) == 1


def test_membership_rechecked_before_post():
    fake = FakeTrello()

    def handler(request):
        response = fake(request)
        if request.url.path.endswith("/attachments"):
            fake.card["idBoard"] = "unapprovedBoard"
        return response

    result = client(handler).upload("cardA", "fixture.txt", DATA, DIGEST)
    assert result.state == TrelloState.DENIED and not fake.posts


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.test/file",
        "http://cdn.example.test/file",
        "https://cdn.example.test.evil.test/file",
        "https://user@cdn.example.test/file",
        "https://cdn.example.test:444/file",
        "https://api.trello.com/1/members/me",
        "https://api.trello.com/1/cards/other/attachments/attachmentA/download/file",
    ],
)
def test_unsafe_download_destination_refused(url):
    fake = FakeTrello()
    fake.rows = [dict(ATTACHMENT, url=url)]
    result = client(fake, download_hosts=frozenset({"cdn.example.test"})).verify_upload(
        "cardA",
        DATA,
        DIGEST,
    )
    assert result.state == TrelloState.INCOMPLETE
    assert len(fake.requests) == 2 and not fake.posts


def test_signed_cdn_redirect_has_no_oauth_or_log_disclosure(caplog):
    fake = FakeTrello()
    fake.rows = [dict(ATTACHMENT)]
    fake.redirect = "https://cdn.example.test/file?signature=syntheticPrivateSignature"
    with caplog.at_level(logging.DEBUG):
        result = client(fake, download_hosts=frozenset({"cdn.example.test"})).verify_upload(
            "cardA",
            DATA,
            DIGEST,
        )
    assert result.state == TrelloState.VERIFIED
    cdn_requests = [request for request in fake.requests if request.url.host == "cdn.example.test"]
    assert cdn_requests and all("authorization" not in request.headers for request in cdn_requests)
    assert "syntheticPrivateSignature" not in caplog.text
    assert "syntheticToken" not in caplog.text
    assert "api.trello.com" not in caplog.text


def test_response_size_call_count_and_catalog_bounds():
    fake = FakeTrello()
    result = client(fake, limits=TrelloLimits(max_calls=1)).catalog()
    assert result.state == TrelloState.INCOMPLETE and len(fake.requests) == 1
    result = client(fake, limits=TrelloLimits(max_response_bytes=4)).probe()
    assert result.state == TrelloState.INCOMPLETE
    result = client(fake, limits=TrelloLimits(max_items=1)).catalog()
    assert result.state == TrelloState.INCOMPLETE


def test_actual_total_deadline_cancels_slow_response():
    async def slow(request):
        await asyncio.sleep(0.2)
        return httpx.Response(200, json=BOARD)

    start = time.monotonic()
    result = client(slow, limits=TrelloLimits(deadline_seconds=0.02)).probe()
    assert result.state == TrelloState.INCOMPLETE
    assert time.monotonic() - start < 0.15


def test_invalid_source_hash_no_post_and_invalid_id_no_request():
    fake = FakeTrello()
    adapter = client(fake)
    assert adapter.upload("cardA", "fixture.txt", DATA, "0" * 64).state == TrelloState.DENIED
    assert not fake.posts
    before = len(fake.requests)
    assert adapter.list_attachments("../../me").state == TrelloState.INCOMPLETE
    assert len(fake.requests) == before


def test_no_board_allowlist_and_invalid_bounds_fail_closed():
    with pytest.raises(ValueError):
        TrelloClient(lambda: CREDS, frozenset())
    with pytest.raises(ValueError):
        TrelloLimits(max_calls=0)
    with pytest.raises(ValueError):
        TrelloLimits(deadline_seconds=float("nan"))


@pytest.mark.parametrize(
    "second_bytes,expected",
    [(DATA, TrelloState.VERIFIED), (b"wrong second bytes", TrelloState.ABSENT)],
)
def test_exact_historical_identity_never_accepts_first_matching_attachment(second_bytes, expected):
    fake = FakeTrello()
    second = dict(ATTACHMENT, id="attachmentB", url=URL.replace("attachmentA", "attachmentB"))
    # A prior unrestricted hash search would return attachmentA first.
    fake.rows = [dict(ATTACHMENT), second]

    def handler(request):
        if request.url.path.endswith("/attachments/attachmentB"):
            fake.requests.append(request)
            return httpx.Response(200, json=second)
        if "/attachments/attachmentB/download/" in request.url.path:
            fake.requests.append(request)
            return httpx.Response(200, content=second_bytes)
        return fake(request)

    result = client(handler).verify_attachment("cardA", "attachmentB", DATA, DIGEST)
    assert result.state == expected and result.attachment_id == "attachmentB"
    assert result.sha256 == (DIGEST if expected == TrelloState.VERIFIED else None)
    assert not fake.posts
    assert all("attachmentA" not in request.url.path for request in fake.requests)
    assert all(not request.url.path.endswith("/attachments") for request in fake.requests)


def test_exact_attachment_metadata_wrong_identity_rejected_before_download():
    fake = FakeTrello()

    def handler(request):
        if request.url.path.endswith("/attachments/attachmentB"):
            fake.requests.append(request)
            return httpx.Response(200, json=ATTACHMENT)
        return fake(request)

    result = client(handler).verify_attachment("cardA", "attachmentB", DATA, DIGEST)
    assert result.state == TrelloState.INCOMPLETE and result.sha256 is None
    assert not any("/download/" in request.url.path for request in fake.requests)


def test_exact_verification_enforces_current_board_and_safe_attachment_id():
    fake = FakeTrello()
    assert client(fake).verify_attachment("cardA", "../bad", DATA, DIGEST).state == (
        TrelloState.INCOMPLETE
    )
    assert not fake.requests
    fake.card["idBoard"] = "unapprovedBoard"
    assert client(fake).verify_attachment("cardA", "attachmentA", DATA, DIGEST).state == (
        TrelloState.DENIED
    )
    assert len(fake.requests) == 1 and not fake.posts


def test_remote_duplicate_metadata_is_not_replaced_with_proposed_filename():
    fake = FakeTrello()
    fake.card["shortLink"] = "AbCd1234"
    fake.rows = [
        dict(
            ATTACHMENT,
            name="Historical invoice display title",
            fileName="historical-original.pdf",
            mimeType="application/pdf",
        )
    ]
    result = client(fake).upload("cardA", "new-proposed-name.pdf", DATA, DIGEST)
    assert result.state == TrelloState.VERIFIED and not result.posted
    assert result.attachment_name == "Historical invoice display title"
    assert result.attachment_filename == "historical-original.pdf"
    assert result.mime_type == "application/pdf"
    assert result.card_url == "https://trello.com/c/AbCd1234"
    assert not fake.posts


def test_new_upload_uses_exact_server_readback_metadata_not_post_reply_or_proposal():
    fake = FakeTrello()
    fake.card["shortLink"] = "Server12"
    actual = dict(
        ATTACHMENT,
        name="Server stored title",
        fileName="server-stored-original.bin",
        mimeType="application/octet-stream",
    )

    def handler(request):
        if request.method == "GET" and request.url.path.endswith("/attachments/attachmentA"):
            fake.requests.append(request)
            return httpx.Response(200, json=actual)
        return fake(request)

    result = client(handler).upload("cardA", "proposal.pdf", DATA, DIGEST)
    assert result.state == TrelloState.VERIFIED and result.posted
    assert result.attachment_name == "Server stored title"
    assert result.attachment_filename == "server-stored-original.bin"
    assert result.card_url == "https://trello.com/c/Server12"
    assert len(fake.posts) == 1


def test_exact_readback_filename_fallback_uses_only_validated_download_path_not_signature():
    fake = FakeTrello()
    fake.card["shortLink"] = "Short123"
    actual = dict(
        ATTACHMENT,
        name="Remote title",
        downloadURL=URL,
        url=URL.replace("fixture.txt", "stored%20original.pdf")
        + "?signature=syntheticPrivateSignature",
        mimeType="application/pdf;unsafe=query",
    )

    def handler(request):
        if request.url.path.endswith("/attachments/attachmentA"):
            fake.requests.append(request)
            return httpx.Response(200, json=actual)
        return fake(request)

    result = client(handler).verify_attachment("cardA", "attachmentA", DATA, DIGEST)
    assert result.state == TrelloState.VERIFIED
    assert result.attachment_filename == "stored original.pdf"
    assert result.card_url == "https://trello.com/c/Short123" and result.mime_type is None
    assert "syntheticPrivateSignature" not in repr(result)
    assert not any(
        request.url.query for request in fake.requests if "/download/" in request.url.path
    )


def test_catalog_web_card_url_is_derived_from_shortlink_not_remote_url():
    fake = FakeTrello()
    fake.card.update(shortLink="Card1234", url="https://evil.test/private?token=syntheticPrivate")
    result = client(fake).catalog()
    assert result.cards[0].card_url == "https://trello.com/c/Card1234"
    fake.card["shortLink"] = "Card1234?token=syntheticPrivate"
    result = client(fake).catalog()
    assert result.cards[0].card_url is None
    assert "syntheticPrivate" not in repr(result)
