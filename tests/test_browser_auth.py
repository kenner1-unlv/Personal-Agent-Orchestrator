import pytest
from pydantic import ValidationError

from pao.browser_auth import LoginFlow, ensure_authenticated


class Locator:
    def __init__(self, page, name):
        self.page, self.name = page, name

    def is_visible(self):
        return self.name in self.page.visible

    def fill(self, value, timeout):
        self.page.fills += 1

    def click(self, timeout):
        self.page.clicks += 1
        if not self.page.fail:
            self.page.url = "https://app.example.invalid"
            self.page.visible = {"ready"}

    def wait_for(self, **kwargs):
        if not self.is_visible():
            raise TimeoutError("synthetic private page detail")


class Page:
    def __init__(self, ready=False, challenge=False, fail=False):
        self.url = "https://app.example.invalid"
        self.visible = {"ready"} if ready else ({"mfa"} if challenge else set())
        self.fills = 0
        self.clicks = 0
        self.fail = fail

    def get_by_test_id(self, name):
        return Locator(self, name)

    def get_by_label(self, name, **kwargs):
        return Locator(self, name)

    def get_by_role(self, role, *, name, exact):
        return Locator(self, name)

    def goto(self, url, timeout):
        self.url = url


def flow():
    return LoginFlow(
        origin="https://app.example.invalid",
        auth_origin="https://login.example.invalid",
        login_url="https://login.example.invalid/login",
        authenticated_test_id="ready",
        username_label="Username",
        password_label="Password",
        submit_name="Sign in",
        challenge_test_ids=("mfa",),
    )


def credentials():
    return {
        "automatic_signin_allowed": True,
        "values": {"username": "synthetic", "password": "synthetic-secret"},
    }


def test_persisted_login_is_reused_without_loading_password():
    p = Page(ready=True)
    assert ensure_authenticated(p, flow(), lambda: (_ for _ in ()).throw(AssertionError())) == {
        "code": "authenticated",
        "login_attempted": False,
    }
    assert p.fills == 0 and p.clicks == 0


def test_expired_login_uses_saved_credentials_automatically():
    p = Page()
    assert ensure_authenticated(p, flow(), credentials) == {
        "code": "authenticated",
        "login_attempted": True,
    }
    assert p.fills == 2 and p.clicks == 1


def test_mfa_and_invalid_credentials_stop_without_retry_or_secret_output():
    p = Page(challenge=True)
    assert ensure_authenticated(p, flow(), credentials) == {
        "code": "authentication_required",
        "login_attempted": False,
    }
    assert p.clicks == 0
    p = Page(fail=True)
    assert ensure_authenticated(p, flow(), credentials) == {
        "code": "authentication_required",
        "login_attempted": True,
    }
    assert p.clicks == 1


def test_unapproved_redirect_stops_before_credential_loading():
    p = Page()
    p.goto = lambda *args, **kwargs: setattr(p, "url", "https://other.example.invalid/login")
    assert ensure_authenticated(p, flow(), lambda: pytest.fail("no secret access")) == {
        "code": "authentication_required",
        "login_attempted": False,
    }


def test_login_origin_is_canonical_and_scheme_bound():
    raw = flow().model_dump()
    for changed in [
        {"origin": "https://app.example.invalid/extra"},
        {"auth_origin": "https://login.example.invalid/?query=value"},
        {"auth_origin": "http://localhost", "login_url": "https://localhost/login"},
    ]:
        with pytest.raises(ValidationError):
            LoginFlow.model_validate({**raw, **changed})
