"""The register, sign-in, verify, reset, account and privacy pages."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode

from sitescope.core.models import AuditResult
from sitescope.ports.storage import User
from sitescope.web.api import STORED_DATA
from sitescope.web.pages import AccountPages, add_pages

MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)
FORM_PAGES = ("/register", "/login", "/auth/verify", "/auth/reset", "/account")


@dataclass(frozen=True)
class _Left:
    day: int
    week: int


async def _no_result(audit_id: str) -> AuditResult | None:
    return None


def _client(
    user: User | None = None,
    left: _Left | None = _Left(day=1, week=3),
    providers: tuple[str, ...] = (),
) -> TestClient:
    async def sites_left(asked: User) -> _Left | None:
        assert asked == user
        return left

    app = FastAPI()

    @app.middleware("http")
    async def signed_in(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.user = user  # what the request guard of the accounts does
        return await call_next(request)

    add_pages(
        app,
        _no_result,
        account=AccountPages(sites_left=sites_left, providers=providers),
    )
    return TestClient(app, follow_redirects=False)


def _tree(client: TestClient, path: str) -> HTMLParser:
    response = client.get(path)
    assert response.status_code == 200
    return HTMLParser(response.text)


def _form(tree: HTMLParser, api: str) -> LexborNode:
    form = tree.css_first(f'form[data-api="{api}"]')
    assert form is not None, api
    return form


def _text(tree: HTMLParser) -> str:
    return " ".join(tree.css_first("main").text().split())


def test_account_page_shows_the_sites_left_today_and_this_week() -> None:
    text = _text(_tree(_client(MEMBER, _Left(day=1, week=3)), "/account"))

    assert "ada@example.test" in text
    assert "Bugün denetleyebileceğiniz yeni site: 1" in text
    assert "Bu hafta denetleyebileceğiniz yeni site: 3" in text


def test_account_with_access_is_told_it_has_no_site_limit() -> None:
    text = _text(_tree(_client(MEMBER, None), "/account"))

    assert "Site sınırı yok" in text
    assert "yeni site:" not in text


def test_visitor_is_sent_from_the_account_page_to_sign_in() -> None:
    response = _client().get("/account")

    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_unverified_account_can_ask_for_the_verification_mail_again() -> None:
    unverified = MEMBER.model_copy(update={"email_verified": False})

    tree = _tree(_client(unverified), "/account")

    assert "doğrulanmadı" in _text(tree)
    _form(tree, "/auth/verify/send")
    assert (
        _tree(_client(MEMBER), "/account").css_first(
            'form[data-api="/auth/verify/send"]'
        )
        is None
    )


def test_account_is_deleted_only_after_a_required_confirmation() -> None:
    form = _form(_tree(_client(MEMBER), "/account"), "/api/account")

    assert form.attributes["data-method"] == "DELETE"
    confirm = form.css_first('input[type="checkbox"]')
    assert confirm is not None and "required" in confirm.attributes


def test_forms_send_the_fields_the_account_endpoints_read() -> None:
    client = _client(MEMBER)

    def names(path: str, api: str) -> set[str | None]:
        form = _form(_tree(client, path), api)
        return {field.attributes.get("name") for field in form.css("input[name]")}

    assert names("/register", "/auth/register") == {"email", "display_name", "password"}
    assert names("/login", "/auth/login") == {"email", "password"}
    assert names("/auth/reset", "/auth/reset") == {"email"}
    # The token of the mailed link is added by the script, from after the "#".
    assert names("/auth/reset", "/auth/reset/confirm") == {"password"}
    assert names("/auth/verify", "/auth/verify") == set()
    for api in ("/auth/reset/confirm", "/auth/verify"):
        path = "/auth/reset" if "reset" in api else "/auth/verify"
        assert "data-token" in _form(_tree(client, path), api).attributes


@pytest.mark.parametrize("path", FORM_PAGES)
def test_every_form_control_has_a_label_and_every_form_a_place_for_its_answer(
    path: str,
) -> None:
    tree = _tree(_client(MEMBER), path)

    forms = tree.css("form")
    assert forms
    assert tree.css_first("noscript") is not None  # the forms need the script
    assert len(tree.css("h1")) == 1
    for form in forms:
        # Announced by screen readers when the answer of the server is written in.
        assert form.css_first('[data-status][role="alert"]') is not None
        assert form.css_first('button[type="submit"]') is not None
        for control in form.css("input"):
            label = tree.css_first(f'label[for="{control.attributes["id"]}"]')
            assert label is not None and label.text().strip()
    ids = [node.attributes["id"] for node in tree.css("[id]")]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("path", FORM_PAGES)
def test_address_and_password_fields_say_what_the_browser_may_fill_in(
    path: str,
) -> None:
    tree = _tree(_client(MEMBER), path)

    for field in tree.css('input[type="email"], input[type="password"]'):
        assert "required" in field.attributes
        assert field.attributes["autocomplete"] in {
            "email",
            "current-password",
            "new-password",
        }
    assert tree.css('input[name="password"][type="text"]') == []


def test_sign_in_page_links_to_register_reset_and_the_wired_providers() -> None:
    def links(providers: tuple[str, ...]) -> set[str | None]:
        tree = _tree(_client(providers=providers), "/login")
        return {a.attributes.get("href") for a in tree.css("main a")}

    assert {"/register", "/auth/reset"} <= links(())
    assert not {"/auth/github", "/auth/google"} & links(())
    assert {"/auth/github", "/auth/google"} <= links(("github", "google"))


def test_privacy_page_lists_what_is_kept_and_says_page_text_is_not() -> None:
    text = _text(_tree(_client(), "/privacy"))

    for kept in STORED_DATA:
        assert kept in text
    assert "Sayfa metni saklanmaz" in text
    assert "Şifrenizin kendisi saklanmaz" in text


def test_header_offers_sign_in_to_visitors_and_the_account_to_members() -> None:
    def links(user: User | None) -> set[str | None]:
        tree = _tree(_client(user), "/privacy")
        return {a.attributes.get("href") for a in tree.css("header a, footer a")}

    assert {"/login", "/register", "/privacy"} <= links(None)
    assert "/account" not in links(None)
    assert {"/account", "/privacy"} <= links(MEMBER)
    assert "/login" not in links(MEMBER)


def test_without_accounts_only_the_privacy_page_is_added() -> None:
    app = FastAPI()
    add_pages(app, _no_result)
    client = TestClient(app)

    assert client.get("/privacy").status_code == 200
    assert 'href="/login"' not in client.get("/privacy").text
    for path in FORM_PAGES:
        assert client.get(path).status_code in (404, 405)


def test_pages_send_the_security_headers_and_carry_no_inline_script() -> None:
    client = _client(MEMBER)

    headers = client.get("/privacy").headers
    policy = headers["content-security-policy"]
    assert "default-src 'self'" in policy and "frame-ancestors 'none'" in policy
    assert "unsafe-inline" not in policy
    assert headers["x-frame-options"] == "DENY"
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "same-origin"
    for path in FORM_PAGES:  # the policy would stop a script written into the page
        scripts = _tree(client, path).css("script")
        assert [s.attributes.get("src") for s in scripts] == ["/static/account.js"]
        assert not scripts[0].text().strip()
    assert client.get("/static/account.js").status_code == 200
