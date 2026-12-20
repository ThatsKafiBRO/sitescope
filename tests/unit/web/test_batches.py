"""Several sites in one run: a table with a row per site, also as CSV."""

import asyncio
import csv
import io
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.core.models import AuditRequest, PageSnapshot
from sitescope.main import build_app
from sitescope.ports.browser import BrowserSession
from sitescope.ports.http import HttpText
from sitescope.ports.storage import User
from sitescope.web.api import BATCH_MAX_PAGES, AuditStatus, add_api
from sitescope.web.events import AuditEvents

SNAPSHOTS = Path(__file__).parents[2] / "fixtures" / "snapshots"
GOOD = "http://multipage.test"
BROKEN = "http://flawed.test"
TEAM = User(
    id="u1",
    email="ada@example.test",
    display_name="Ada",
    email_verified=True,
    access="privileged",
)
OTHER_TEAM = TEAM.model_copy(update={"id": "u2", "email": "eve@example.test"})
MEMBER = TEAM.model_copy(update={"id": "u3", "access": "standard"})
FORMULA = '=HYPERLINK("http://evil.test";"tıkla")'


def _signed_in(app: FastAPI, user: User | None) -> TestClient:
    """Every request comes from this account, as the session guard would mark it."""

    def guard(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = user
            await inner(scope, receive, send)

        return marked

    app.add_middleware(guard)
    return TestClient(app)


def _batch(urls: list[str]) -> dict[str, object]:
    return {"urls": urls, "categories": ["B", "D"], "viewport": "mobile"}


def _csv(client: TestClient, batch_id: str) -> list[dict[str, str]]:
    response = client.get(f"/api/batches/{batch_id}/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


class OneSiteDown(FakeBrowser):
    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        if url.startswith(BROKEN):
            raise ConnectionError("no document")
        return await super().snapshot(session, url)


def _sitemap(pages: int) -> HttpText:
    """The site's recorded pages first, then addresses that open nothing."""
    recorded = ["", "hakkimizda.html", "hizmetler.html", "iletisim.html"]
    names = recorded + [f"sayfa-{n}.html" for n in range(pages - len(recorded))]
    locations = "".join(f"<url><loc>{GOOD}/{name}</loc></url>" for name in names)
    return HttpText(
        final_url=f"{GOOD}/sitemap.xml",
        status=200,
        redirect_chain=[],
        headers={},
        text='<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{locations}</urlset>",
    )


def test_one_failed_site_still_leaves_a_table_and_a_csv() -> None:
    """Through the real application: form of the request -> line -> crawl -> table."""
    storage = MemoryStorage()
    asyncio.run(storage.save_user(TEAM))
    app = build_app(
        Settings(_env_file=None),
        browser=OneSiteDown(SNAPSHOTS),
        http=FakeHttp({f"{GOOD}/sitemap.xml": _sitemap(BATCH_MAX_PAGES + 4)}),
        storage=storage,
    )
    with _signed_in(app, TEAM) as client:
        started = client.post("/api/batches", json=_batch([GOOD, BROKEN]))
        assert started.status_code == 202, started.text
        batch_id = started.json()["id"]
        for row in started.json()["rows"]:
            client.get(f"/api/audits/{row['audit_id']}/events")  # ends with the audit

        good, broken = client.get(f"/api/batches/{batch_id}").json()["rows"]
        audited = client.get(f"/api/audits/{good['audit_id']}").json()["result"]
        table = _csv(client, batch_id)

    assert (good["host"], good["status"], good["error"]) == (
        "multipage.test",
        "done",
        None,
    )
    assert good["max_score"] > 0
    assert [c["category"] for c in good["categories"]] == ["B", "D"]
    # An account with access has no page limit of its own: this one is the batch's.
    assert len(audited["plan"]["pages"]) == BATCH_MAX_PAGES
    assert (broken["host"], broken["status"], broken["score"]) == (
        "flawed.test",
        "failed",
        None,
    )
    assert broken["error"] == "Başlangıç sayfası açılamadı."

    assert [row["site"] for row in table] == ["multipage.test", "flawed.test"]
    assert float(table[0]["puan"]) == good["score"]
    assert float(table[0]["B"]) == good["categories"][0]["score"]
    assert (table[1]["puan"], table[1]["hata"]) == ("", "Başlangıç sayfası açılamadı.")


class Failing:
    """An audit line whose every audit failed with the same explanation."""

    def __init__(self, error: str | None = None) -> None:
        self.error = error
        self.asked: list[tuple[str, int | None]] = []

    async def start(
        self,
        request: AuditRequest,
        user_id: str | None = None,
        max_pages: int | None = None,
        *,
        model: str = "auto",
    ) -> str:
        self.asked.append((request.url, max_pages))
        return f"audit-{len(self.asked)}"

    async def start_both(self, *args: object, **kwargs: object) -> list[str]:
        raise AssertionError("unreachable")

    def status(self, audit_id: str) -> AuditStatus | None:
        return AuditStatus(status="failed", error=self.error)


def _api(line: Failing) -> FastAPI:
    app = FastAPI()
    add_api(
        app,
        line,
        MemoryStorage(),
        AuditEvents(),
        account_level=lambda user: user.access if user else None,
    )
    return app


def test_cells_that_a_spreadsheet_would_run_are_escaped() -> None:
    client = _signed_in(_api(Failing(FORMULA)), TEAM)
    batch_id = client.post("/api/batches", json=_batch([GOOD])).json()["id"]

    [row] = _csv(client, batch_id)

    assert row["hata"] == "'" + FORMULA
    assert row["site"] == "multipage.test"  # an ordinary cell stays as it is


def test_every_site_of_a_batch_is_asked_for_at_most_ten_pages() -> None:
    line = Failing()
    client = _signed_in(_api(line), TEAM)

    client.post("/api/batches", json=_batch([GOOD, BROKEN]))

    assert line.asked == [(GOOD, 10), (BROKEN, 10)]


def test_a_failure_without_an_explanation_still_has_a_reason_in_its_row() -> None:
    client = _signed_in(_api(Failing()), TEAM)

    [row] = client.post("/api/batches", json=_batch([GOOD])).json()["rows"]

    assert (row["status"], bool(row["error"])) == ("failed", True)


def test_batches_are_for_accounts_with_access() -> None:
    line = Failing()

    visitor = _signed_in(_api(line), None).post("/api/batches", json=_batch([GOOD]))
    member = _signed_in(_api(line), MEMBER).post("/api/batches", json=_batch([GOOD]))

    assert (visitor.status_code, member.status_code) == (401, 403)
    assert line.asked == []


def test_a_batch_with_a_bad_address_starts_nothing() -> None:
    line = Failing()
    client = _signed_in(_api(line), TEAM)

    refused = client.post("/api/batches", json=_batch([GOOD, "not an address"]))
    empty = client.post("/api/batches", json=_batch([]))

    assert (refused.status_code, empty.status_code) == (422, 422)
    assert line.asked == []


def test_only_the_account_that_started_a_batch_reads_it() -> None:
    app = _api(Failing())
    user = [TEAM]

    def guard(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = user[0]
            await inner(scope, receive, send)

        return marked

    app.add_middleware(guard)
    client = TestClient(app)
    batch_id = client.post("/api/batches", json=_batch([GOOD])).json()["id"]

    user[0] = OTHER_TEAM
    table = client.get(f"/api/batches/{batch_id}")
    export = client.get(f"/api/batches/{batch_id}/export.csv")
    unknown = client.get("/api/batches/none")

    assert (table.status_code, export.status_code, unknown.status_code) == (
        404,
        404,
        404,
    )
