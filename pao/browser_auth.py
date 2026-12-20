"""Normal saved-credential login using reviewed visible controls; no MFA/CAPTCHA bypass."""

from urllib.parse import urlsplit

from pydantic import Field, model_validator

from pao.export_gate import ExportContract


class LoginFlow(ExportContract):
    origin: str
    login_url: str
    auth_origin: str
    authenticated_test_id: str = Field(min_length=1, max_length=128)
    username_label: str = Field(min_length=1, max_length=128)
    password_label: str = Field(min_length=1, max_length=128)
    submit_name: str = Field(min_length=1, max_length=128)
    challenge_test_ids: tuple[str, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def trusted_routes(self):
        for value in (self.origin, self.auth_origin, self.login_url):
            p = urlsplit(value)
            local = p.hostname in {"localhost", "127.0.0.1", "::1"}
            if (
                not p.hostname
                or p.username
                or p.password
                or p.fragment
                or (p.scheme != "https" and not (local and p.scheme == "http"))
            ):
                raise ValueError("login_route_invalid")
        for value in (self.origin, self.auth_origin):
            p = urlsplit(value)
            if p.path not in {"", "/"} or p.query:
                raise ValueError("login_origin_invalid")
        if _origin(self.login_url) != self.auth_origin.rstrip("/"):
            raise ValueError("login_origin_mismatch")
        return self


def _origin(url):
    p = urlsplit(url)
    return p.scheme + "://" + p.netloc


def ensure_authenticated(page, flow, credential_loader):
    """One automatic sign-in attempt, called inside a bounded worker/browser supervisor.

    page belongs to a launch_persistent_context using the private credential handle's profile.
    The source/job/model cannot select flow or credentials. No state export or logging here.
    """
    flow = LoginFlow.model_validate_json(flow.model_dump_json())

    def challenge():
        return any(page.get_by_test_id(i).is_visible() for i in flow.challenge_test_ids)

    def authenticated():
        return (
            _origin(page.url) == flow.origin.rstrip("/")
            and page.get_by_test_id(flow.authenticated_test_id).is_visible()
        )

    attempted = False
    try:
        if authenticated():
            return {"code": "authenticated", "login_attempted": False}
        if challenge():
            return {"code": "authentication_required", "login_attempted": False}
        page.goto(flow.login_url, timeout=15000)
        if _origin(page.url) not in {flow.auth_origin.rstrip("/"), flow.origin.rstrip("/")}:
            return {"code": "authentication_required", "login_attempted": False}
        if authenticated():
            return {"code": "authenticated", "login_attempted": False}
        if challenge():
            return {"code": "authentication_required", "login_attempted": False}
        credential = credential_loader()
        if not credential.get("automatic_signin_allowed"):
            return {"code": "authentication_required", "login_attempted": False}
        if _origin(page.url) != flow.auth_origin.rstrip("/") or challenge():
            return {"code": "authentication_required", "login_attempted": False}
        attempted = True
        page.get_by_label(flow.username_label, exact=True).fill(
            credential["values"]["username"], timeout=10000
        )
        if _origin(page.url) != flow.auth_origin.rstrip("/") or challenge():
            return {"code": "authentication_required", "login_attempted": True}
        page.get_by_label(flow.password_label, exact=True).fill(
            credential["values"]["password"], timeout=10000
        )
        page.get_by_role("button", name=flow.submit_name, exact=True).click(timeout=10000)
        page.get_by_test_id(flow.authenticated_test_id).wait_for(state="visible", timeout=15000)
        return {
            "code": "authenticated"
            if authenticated() and not challenge()
            else "authentication_required",
            "login_attempted": True,
        }
    except Exception:  # noqa: BLE001 -- never emit account, page, locator or credential exception data
        return {"code": "authentication_required", "login_attempted": attempted}
