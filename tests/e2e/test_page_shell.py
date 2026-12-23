"""Every page of the real application is served under the content policy it sends:
no style attribute, no script written into the page, nothing from another address."""

import asyncio
import threading
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.core.models import PageSnapshot
from sitescope.core.rules import registry
from sitescope.main import build_app
from sitescope.ports.browser import BrowserSession
from sitescope.ports.storage import User

FIXTURES = Path(__file__).parents[1] / "fixtures"
REQUEST = {"url": "http://flawed.test", "categories": ["A", "B", "D"]}
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=False
)


class _Held(FakeBrowser):
    """The recorded sites; while hold is set a page waits to be let go."""

    def __init__(self) -> None:
        super().__init__(FIXTURES / "snapshots")
        self.hold = False
        self.reached = threading.Event()
        self.release = threading.Event()

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        if self.hold:
            self.reached.set()
            await asyncio.to_thread(self.release.wait, 10)
        return await super().snapshot(session, url)


def _client(
    browser: FakeBrowser | None = None,
    user: User | None = None,
    storage: MemoryStorage | None = None,
    allowlist: str = "",  # the addresses of the accounts with access
) -> TestClient:
    storage = storage or MemoryStorage()
    app = build_app(
        Settings(_env_file=None, allow_private_hosts=True, allowlist=allowlist),
        browser=browser or FakeBrowser(FIXTURES / "snapshots"),
        http=FakeHttp({}),
        storage=storage,
    )
    if user is not None:
        asyncio.run(storage.save_user(user))

        @app.middleware("http")
        async def signed_in(request: Request, call_next: Any) -> Any:
            request.state.user = user
            return await call_next(request)

    return TestClient(app, follow_redirects=False)


def _audit(client: TestClient) -> str:
    started = client.post("/api/audits", json={**REQUEST, "viewport": "mobile"})
    audit_id: str = started.json()["id"]
    client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
    return audit_id


def _clean(client: TestClient, path: str) -> HTMLParser:
    """The page at the path, after checking what the policy would refuse."""
    response = client.get(path)
    assert response.status_code == 200, path
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert "style=" not in response.text, path
    tree = HTMLParser(response.text)
    for script in tree.css("script"):
        # Either a file of the application or data that is read, never run.
        src = script.attributes.get("src") or ""
        if "/static/" in src:
            assert not script.text().strip(), path
        else:
            assert script.attributes.get("type") == "application/json", path
    for node in tree.css("[src], link[href]"):
        address = node.attributes.get("src") or node.attributes.get("href") or ""
        assert "/static/" in address, (path, address)
    assert len(tree.css("h1")) == 1, path
    return tree


def test_shell_and_result_page_follow_the_content_policy() -> None:
    with _client() as client:
        audit_id = _audit(client)
        tree = _clean(client, f"/a/{audit_id}")
        icon = tree.css_first('link[rel="icon"]')
        assert icon is not None
        served = client.get(str(icon.attributes["href"]))
        report = tree.css_first(f'a[href="/api/audits/{audit_id}/report.md"]')
        assert report is not None  # shown because the reports are wired
        markdown = client.get(str(report.attributes["href"]))

    assert served.headers["content-type"].startswith("image/svg+xml")
    assert markdown.status_code == 200
    assert tree.css_first('meta[name="description"]') is not None
    assert tree.css_first('header a[href="/"]') is not None
    # The band of a score is drawn with SVG attributes, never with a style.
    assert tree.css_first("svg rect[width$='%']") is not None


def test_home_page_follows_the_content_policy_and_counts_the_real_rules() -> None:
    registry.load_rules()
    rules = len({rule.id for rule in registry.select()})

    with _client() as client:
        tree = _clean(client, "/")

    text = " ".join(tree.css_first("main").text().split())
    assert f"{rules} kuralla puanlar" in text
    assert str(rules) in [span.text() for span in tree.css("main li > span")]
    # The scope cards are real check boxes inside their labels.
    assert len(tree.css('label input[name="categories"][type="checkbox"]')) == 5


def test_category_and_page_details_follow_the_content_policy() -> None:
    with _client() as client:
        audit_id = _audit(client)
        category = _clean(client, f"/a/{audit_id}/categories/B")
        page = _clean(client, f"/a/{audit_id}/pages/1")

    for tree in (category, page):
        # Rules open and close without a script; the trail leads back to the result.
        assert tree.css("main details > summary")
        assert tree.css_first(f'nav[aria-label="Yol izi"] a[href="/a/{audit_id}"]')
    # Every rule row of a category says its state in words, not by colour alone.
    rows = category.css("main details > summary")
    assert all(row.css_first(".badge") is not None for row in rows)
    # A finding says its severity in a badge; these two pages carry no script.
    assert page.css_first("main details li .badge") is not None
    assert not category.css("script") and not page.css("script")


def test_progress_page_follows_the_content_policy() -> None:
    browser = _Held()
    browser.hold = True
    with _client(browser) as client:
        started = client.post("/api/audits", json={**REQUEST, "viewport": "mobile"})
        audit_id = started.json()["id"]
        assert browser.reached.wait(10)
        tree = _clean(client, f"/a/{audit_id}")  # no result yet: the live progress
        browser.release.set()
        client.get(f"/api/audits/{audit_id}/events")

    panel = tree.css_first(f'section[data-audit-id="{audit_id}"]')
    assert panel is not None
    # What the script fills and marks: the steps the server names, a progress bar,
    # the status line, the result link and the row whose classes it copies.
    assert [s.attributes["data-step"] for s in panel.css("[data-step]")] == [
        "queued",
        "collect",
        "save",
        "done",
    ]
    assert panel.css_first("progress[data-bar]") is not None
    assert panel.css_first('[data-status][role="status"]') is not None
    assert panel.css_first(f'[data-result] a[href="/a/{audit_id}"]') is not None
    assert tree.css_first("template#satir") is not None


@pytest.mark.parametrize(
    "path",
    ["/login", "/register", "/auth/reset", "/auth/verify", "/account", "/privacy"],
)
def test_account_pages_follow_the_content_policy(path: str) -> None:
    with _client(user=MEMBER) as client:
        tree = _clean(client, path)

    # The signed-in header: the account, not the sign-in links.
    assert tree.css_first('header a[href="/account"]') is not None
    assert tree.css_first('header a[href="/login"]') is None
    for form in tree.css("form[data-api]"):
        # The place of the server's answer takes no room until the script fills it.
        answer = form.css_first('[data-status][role="alert"]')
        assert answer is not None and not answer.text().strip()
    if path == "/account":
        danger = tree.css_first('section[aria-labelledby="sil-baslik"]')
        assert danger is not None
        assert danger.css_first('form[data-method="DELETE"] button') is not None
        assert tree.css_first('form[data-api="/auth/verify/send"]') is not None


def test_trend_page_draws_only_when_a_view_has_two_audits() -> None:
    owner = MEMBER.model_copy(update={"email_verified": True})
    storage = MemoryStorage()
    with _client(user=owner, storage=storage) as client:
        audit_id = _audit(client)
        once = _clean(client, "/sites/flawed.test")
        result = asyncio.run(storage.get_audit(audit_id))
        assert result is not None
        asyncio.run(storage.save_audit("ikinci", owner.id, result))
        twice = _clean(client, "/sites/flawed.test")

    # One audit: the empty state with the next step, the scores still in a table.
    assert once.css_first("canvas") is None and not once.css("script")
    assert once.css_first('main a.btn[href="/"]') is not None
    assert once.css_first(f'main table a[href="/a/{audit_id}"]') is not None
    # Two audits: a chart in each card, over the table of the same scores.
    cards = twice.css("main section")
    assert cards
    for card in cards:
        assert card.css_first("canvas[data-chart]") is not None
        assert len(card.css("tbody tr")) == 2


def test_comparison_page_follows_the_content_policy() -> None:
    owner = MEMBER.model_copy(update={"email_verified": True})
    urls = ["http://multipage.test", "http://flawed.test"]
    with _client(user=owner, allowlist=owner.email) as client:
        asked = {"urls": urls, "categories": ["B", "D"], "viewport": "mobile"}
        started = client.post("/api/batches", json=asked)
        assert started.status_code == 202, started.text
        batch = started.json()
        for row in batch["rows"]:
            client.get(f"/api/audits/{row['audit_id']}/events")
        tree = _clean(client, f"/batches/{batch['id']}")

    rows = tree.css("main tbody tr")
    assert len(rows) == 2
    for row in rows:
        # The state is a badge whose text is the state itself; the score has its bar.
        assert row.css_first("td .badge") is not None
    assert tree.css_first("main tbody svg rect[width$='%']") is not None
    assert tree.css_first("main a[download]") is not None


def test_the_footer_shows_the_version_of_the_installed_package() -> None:
    with _client() as client:
        footer = HTMLParser(client.get("/").text).css_first("footer")

    assert footer is not None
    assert f"SiteScope v{version('sitescope')}" in footer.text()
    assert version("sitescope") == "1.0.0"
