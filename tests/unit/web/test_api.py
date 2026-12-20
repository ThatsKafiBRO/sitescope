"""The audit API over the recorded multipage site: start, progress events, result, delete."""

import asyncio
import json
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.core.models import PageSnapshot, Viewport
from sitescope.core.rules.base import Need
from sitescope.main import build_app
from sitescope.ports.browser import BrowserSession
from sitescope.ports.http import HttpText
from sitescope.ports.storage import User

FIXTURES = Path(__file__).parents[2] / "fixtures"
BASE = "http://multipage.test"
PAGES = [
    f"{BASE}/",
    f"{BASE}/hakkimizda.html",
    f"{BASE}/hizmetler.html",
    f"{BASE}/iletisim.html",
    f"{BASE}/gizlilik.html",
]
REQUEST = {"url": BASE, "categories": ["A", "B", "D"], "viewport": "mobile"}
WAIT_SECONDS = 10


def _site_file(name: str) -> HttpText:
    text = (FIXTURES / "sites" / "multipage" / name).read_text(encoding="utf-8")
    return HttpText(
        final_url=f"{BASE}/{name}",
        status=200,
        redirect_chain=[],
        headers={},
        text=text.replace("{{BASE_URL}}", BASE),
    )


class Gated(FakeBrowser):
    """The recorded sites; one address can fail and one can wait for the test."""

    def __init__(self) -> None:
        super().__init__(FIXTURES / "snapshots")
        self.failing: str | None = None
        self.held: str | None = None
        self.reached = threading.Event()
        self.release = threading.Event()
        self.viewports: list[Viewport] = []

    async def open_context(
        self, viewport: Viewport = "mobile", collect: frozenset[Need] | None = None
    ) -> BrowserSession:
        self.viewports.append(viewport)
        return await super().open_context(viewport, collect)

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        if url == self.failing:
            raise ConnectionError("no document")
        if url == self.held:
            self.reached.set()
            await asyncio.to_thread(self.release.wait, WAIT_SECONDS)
        return await super().snapshot(session, url)


@pytest.fixture
def browser() -> Gated:
    return Gated()


@pytest.fixture
def storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def app(browser: Gated, storage: MemoryStorage) -> FastAPI:
    http = FakeHttp(
        {
            f"{BASE}/robots.txt": _site_file("robots.txt"),
            f"{BASE}/sitemap.xml": _site_file("sitemap.xml"),
        }
    )
    return build_app(
        Settings(_env_file=None), browser=browser, http=http, storage=storage
    )


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    # One event loop for the whole test, so the audit goes on between the requests.
    with TestClient(app) as running:
        yield running


def _start(client: TestClient) -> str:
    response = client.post("/api/audits", json=REQUEST)
    assert response.status_code == 202
    audit_id: str = response.json()["id"]
    return audit_id


def _events(client: TestClient, audit_id: str) -> list[tuple[str, dict[str, Any]]]:
    """Every event of the audit; the stream closes after done or error."""
    text = client.get(f"/api/audits/{audit_id}/events").text
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def test_health_answers_without_touching_anything(client: TestClient) -> None:
    response = client.get("/health")

    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_a_started_audit_gets_an_unguessable_id_and_waits_in_line(
    client: TestClient,
) -> None:
    body = client.post("/api/audits", json=REQUEST).json()

    assert uuid.UUID(body["id"]).version == 4
    assert body["status"] in ("queued", "running")
    assert body["result"] is None
    assert body["id"] != _start(client)


def test_events_arrive_in_the_order_of_the_audit(client: TestClient) -> None:
    events = _events(client, _start(client))

    names = [name for name, _ in events]
    assert names[:2] == ["step", "step"]
    assert [data["step"] for _, data in events[:2]] == ["queued", "collect"]
    pages = [data for name, data in events if name == "page"]
    assert [(page["number"], page["url"]) for page in pages] == list(
        enumerate(PAGES, start=1)
    )
    assert all(page["skipped"] is None and page["max_score"] > 0 for page in pages)
    assert names[2:7] == ["page"] * 5
    rules = [data for name, data in events if name == "rule"]
    assert rules and all(names[i] == "rule" for i in range(7, 7 + len(rules)))
    assert {"rule_id", "status", "ratio", "explanation"} <= rules[0].keys()
    assert names[7 + len(rules) :] == ["step", "done"]
    assert events[-2][1] == {"step": "save"}
    assert events[-1][1]["max_score"] > 0


def test_page_results_flow_while_the_later_pages_are_still_being_collected(
    client: TestClient, browser: Gated
) -> None:
    browser.held = PAGES[2]
    audit_id = _start(client)
    assert browser.reached.wait(WAIT_SECONDS)

    # The third page is still open: a client that saw nothing yet asks for the news.
    seen = client.app.state.events.log(audit_id)  # type: ignore[attr-defined]
    status = client.get(f"/api/audits/{audit_id}").json()
    browser.release.set()

    assert [name for name, _ in seen] == ["step", "step", "page", "page"]
    assert [data["url"] for name, data in seen if name == "page"] == PAGES[:2]
    assert (status["status"], status["position"], status["result"]) == (
        "running",
        0,
        None,
    )
    assert _events(client, audit_id)[-1][0] == "done"


def test_the_finished_audit_is_stored_and_returned(
    client: TestClient, storage: MemoryStorage
) -> None:
    audit_id = _start(client)
    done = _events(client, audit_id)[-1][1]

    body = client.get(f"/api/audits/{audit_id}").json()

    assert (body["id"], body["status"], body["error"]) == (audit_id, "done", None)
    assert body["result"]["plan"]["pages"] == PAGES
    assert body["result"]["request"] == {**REQUEST, "group_id": None}
    assert body["result"]["scorecard"]["score"] == done["score"]
    assert [c["category"] for c in body["result"]["scorecard"]["categories"]] == [
        "A",
        "B",
        "D",
    ]
    stored = asyncio.run(storage.get_audit(audit_id))
    assert stored is not None and stored.plan.pages == PAGES


def test_one_page_is_returned_with_its_own_findings(client: TestClient) -> None:
    audit_id = _start(client)
    _events(client, audit_id)
    result = client.get(f"/api/audits/{audit_id}").json()["result"]

    page = client.get(f"/api/audits/{audit_id}/pages/2").json()

    assert page["url"] == PAGES[1]
    assert (page["score"], page["max_score"]) == next(
        (p["score"], p["max_score"])
        for p in result["scorecard"]["pages"]
        if p["url"] == PAGES[1]
    )
    assert page["findings"] == [
        f for f in result["findings"] if f["page_url"] == PAGES[1]
    ]
    for outside in (0, 6):
        response = client.get(f"/api/audits/{audit_id}/pages/{outside}")
        assert response.status_code == 404


def test_a_sub_page_that_does_not_open_is_reported_as_skipped(
    client: TestClient, browser: Gated
) -> None:
    browser.failing = PAGES[2]
    audit_id = _start(client)

    pages = [data for name, data in _events(client, audit_id) if name == "page"]

    assert [bool(page["skipped"]) for page in pages] == [
        False,
        False,
        True,
        False,
        False,
    ]
    # Planned but never audited: there is nothing to show for it.
    assert client.get(f"/api/audits/{audit_id}/pages/3").status_code == 404


def test_a_failed_audit_ends_with_an_error_event_and_keeps_its_explanation(
    client: TestClient, browser: Gated
) -> None:
    browser.failing = PAGES[0]
    audit_id = _start(client)

    name, data = _events(client, audit_id)[-1]
    body = client.get(f"/api/audits/{audit_id}").json()

    assert (name, data) == ("error", {"message": "Başlangıç sayfası açılamadı."})
    assert (body["status"], body["error"], body["result"]) == (
        "failed",
        "Başlangıç sayfası açılamadı.",
        None,
    )


def test_an_unexpected_failure_does_not_show_its_message(
    client: TestClient, storage: MemoryStorage, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*args: object) -> None:
        raise RuntimeError("text quoted from the page")

    monkeypatch.setattr(storage, "save_audit", broken)
    audit_id = _start(client)

    name, data = _events(client, audit_id)[-1]

    assert name == "error"
    assert "quoted" not in data["message"]
    assert client.get(f"/api/audits/{audit_id}").json()["status"] == "failed"


@pytest.mark.parametrize(
    "url", ["ftp://multipage.test/", "http://user@multipage.test/", "not an address"]
)
def test_an_address_that_is_not_plain_http_is_refused(
    client: TestClient, url: str
) -> None:
    response = client.post("/api/audits", json={**REQUEST, "url": url})

    assert response.status_code == 422


def test_an_unknown_audit_is_not_found(client: TestClient) -> None:
    for path in ("/api/audits/nope", "/api/audits/nope/pages/1"):
        assert client.get(path).status_code == 404
    assert client.delete("/api/audits/nope").status_code == 404


def test_a_deleted_audit_leaves_nothing_behind(client: TestClient) -> None:
    audit_id = _start(client)
    _events(client, audit_id)

    assert client.delete(f"/api/audits/{audit_id}").status_code == 204

    assert client.get(f"/api/audits/{audit_id}").status_code == 404
    assert client.get(f"/api/audits/{audit_id}/events").status_code == 404
    assert client.delete(f"/api/audits/{audit_id}").status_code == 404


def test_an_audit_that_is_still_running_cannot_be_deleted(
    client: TestClient, browser: Gated
) -> None:
    browser.held = PAGES[1]
    audit_id = _start(client)
    assert browser.reached.wait(WAIT_SECONDS)

    response = client.delete(f"/api/audits/{audit_id}")
    browser.release.set()

    assert response.status_code == 409
    assert _events(client, audit_id)[-1][0] == "done"


def test_a_desktop_audit_opens_the_pages_in_the_desktop_view(
    client: TestClient, browser: Gated
) -> None:
    response = client.post("/api/audits", json={**REQUEST, "viewport": "desktop"})
    _events(client, response.json()["id"])

    assert browser.viewports == ["desktop"]


def test_both_views_start_two_linked_audits_for_a_member(
    app: FastAPI, browser: Gated
) -> None:
    member = User(
        id="u1", email="ada@example.test", display_name="Ada", email_verified=True
    )

    @app.middleware("http")
    async def signed_in(request: Request, call_next: Any) -> Response:
        request.state.user = member
        answer: Response = await call_next(request)
        return answer

    with TestClient(app) as client:
        response = client.post("/api/audits", json={**REQUEST, "viewport": "both"})
        body = response.json()
        ids = [body["id"], *body["linked"]]
        for audit_id in ids:
            _events(client, audit_id)  # ends when the audit does
        audits = [client.get(f"/api/audits/{audit_id}").json() for audit_id in ids]

    assert response.status_code == 202
    assert len(set(ids)) == 2
    # The second one is not refused as a new crawl of the same site.
    assert [audit["status"] for audit in audits] == ["done", "done"]
    requests = [audit["result"]["request"] for audit in audits]
    assert [request["viewport"] for request in requests] == ["mobile", "desktop"]
    assert requests[0]["group_id"] is not None
    assert requests[0]["group_id"] == requests[1]["group_id"]
    assert browser.viewports == ["mobile", "desktop"]


def test_both_views_are_refused_to_a_visitor(client: TestClient) -> None:
    response = client.post("/api/audits", json={**REQUEST, "viewport": "both"})

    assert response.status_code == 401
    assert "giriş" in response.json()["detail"]
