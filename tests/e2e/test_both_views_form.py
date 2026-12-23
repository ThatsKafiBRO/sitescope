"""The home page form in the real application: "İkisi birden" starts the two linked
audits the endpoint starts, and a refused start is a readable form page."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from selectolax.lexbor import LexborHTMLParser
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.core.models import AuditResult
from sitescope.main import build_app
from sitescope.ports.storage import User

FIXTURES = Path(__file__).parents[1] / "fixtures"
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)
FORM = {
    "url": "http://good.test",
    "categories": ["B", "D"],
    "viewport": "mobile",
    "pages": "1",
    "model": "auto",
}


def _app(user: User | None) -> tuple[FastAPI, MemoryStorage]:
    storage = MemoryStorage()
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(FIXTURES / "snapshots"),
        http=FakeHttp({}),
        storage=storage,
    )
    if user is None:
        return app, storage
    asyncio.run(storage.save_user(user))

    def signed_in(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = user
            await inner(scope, receive, send)

        return marked

    app.add_middleware(signed_in)
    return app, storage


def test_both_views_from_the_form_start_two_linked_audits_side_by_side() -> None:
    app, storage = _app(MEMBER)
    with TestClient(app, follow_redirects=False) as client:
        sent = client.post("/", data={**FORM, "viewport": "both"})

        assert sent.status_code == 303, sent.text
        progress = client.get(sent.headers["location"])
        tree = LexborHTMLParser(progress.text)
        panels = tree.css("section[data-audit-id]")
        ids = [panel.attributes["data-audit-id"] or "" for panel in panels]
        titles = [panel.css_first("h2").text() for panel in panels]
        results = []
        for audit_id in ids:
            client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
            body = client.get(f"/api/audits/{audit_id}").json()
            assert body["status"] == "done", body
            results.append(AuditResult.model_validate(body["result"]))
        # Finished, the same address still shows the two views together.
        after = LexborHTMLParser(client.get(sent.headers["location"]).text)

    assert len(ids) == 2 and titles == ["Mobil", "Masaüstü"]
    assert [r.request.viewport for r in results] == ["mobile", "desktop"]
    group = {r.request.group_id for r in results}
    assert len(group) == 1 and None not in group
    # The page count of the form reached both audits; the site has two pages.
    assert [len(r.plan.pages) for r in results] == [1, 1]
    # Both are the member's own, and the pair counted as one site of the quota.
    assert set(asyncio.run(storage.audits_of(MEMBER.id))) == set(ids)
    since = datetime.now(UTC) - timedelta(hours=1)
    assert len(asyncio.run(storage.sites_since(MEMBER.id, since))) == 1
    assert len(after.css("section[data-audit-id]")) == 2


def test_a_linked_address_with_an_unknown_audit_is_not_found() -> None:
    app, _ = _app(MEMBER)
    with TestClient(app, follow_redirects=False) as client:
        sent = client.post("/", data=FORM)
        known = sent.headers["location"]

        assert client.get(f"{known}?linked=yok").status_code == 404


def test_a_spent_quota_is_shown_on_the_form_page() -> None:
    app, _ = _app(None)
    with TestClient(app, follow_redirects=False) as client:
        for _ in range(3):  # a visitor's audits of one hour
            assert client.post("/", data=FORM).status_code == 303
        refused = client.post("/", data=FORM)

    assert refused.status_code == 429
    assert refused.headers["content-type"].startswith("text/html")
    tree = LexborHTMLParser(refused.text)
    alert = tree.css_first('[role="alert"]')
    assert "saatte en fazla 3 denetim" in alert.text()
    # The form comes back filled in, ready to be sent again.
    assert tree.css_first("#url").attributes["value"] == FORM["url"]


def test_an_unverified_address_is_shown_on_the_form_page() -> None:
    unverified = MEMBER.model_copy(update={"email_verified": False})
    app, _ = _app(unverified)
    with TestClient(app, follow_redirects=False) as client:
        refused = client.post("/", data=FORM)

    assert refused.status_code == 403
    assert refused.headers["content-type"].startswith("text/html")
    alert = LexborHTMLParser(refused.text).css_first('[role="alert"]')
    assert "e-posta adresinizi doğrulayın" in alert.text()
