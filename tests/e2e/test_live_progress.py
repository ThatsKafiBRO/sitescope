"""The live progress page: what the server gives it, and the page itself in a real Chromium."""

import asyncio
import itertools
import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

import sitescope.web
from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.app.rate_limit import SiteRateLimit
from sitescope.config import Settings
from sitescope.core.models import PageSnapshot
from sitescope.main import build_app
from sitescope.ports.browser import BrowserSession
from sitescope.ports.http import HttpText
from sitescope.web.pages import add_pages

FIXTURES = Path(__file__).parents[1] / "fixtures"
TEMPLATES = Jinja2Templates(directory=Path(sitescope.web.__file__).parent / "templates")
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
VIEWS = ("Mobil", "Masaüstü")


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
    """The recorded sites; one address can wait until the test lets it go."""

    def __init__(self) -> None:
        super().__init__(FIXTURES / "snapshots")
        self.held: str | None = None
        self.half_loaded: str | None = None
        self.reached = threading.Event()
        self.release = threading.Event()

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        if url == self.held:
            self.reached.set()
            await asyncio.to_thread(self.release.wait, WAIT_SECONDS)
        page = await super().snapshot(session, url)
        if url == self.half_loaded:
            return page.model_copy(update={"notes": ["partial_load"]})
        return page


class Relay:
    """A local port in front of the server; the test can cut every connection through it."""

    def __init__(self, target_port: int) -> None:
        self._target = ("127.0.0.1", target_port)
        self._listener = socket.create_server(("127.0.0.1", 0))
        self._open: list[socket.socket] = []
        self.port: int = self._listener.getsockname()[1]
        self.down = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._listener.accept()
            except OSError:  # closed
                return
            if self.down:
                client.close()
                continue
            upstream = socket.create_connection(self._target)
            self._open += [client, upstream]
            for source, sink in ((client, upstream), (upstream, client)):
                threading.Thread(
                    target=self._pipe, args=(source, sink), daemon=True
                ).start()

    @staticmethod
    def _pipe(source: socket.socket, sink: socket.socket) -> None:
        with suppress(OSError):
            while data := source.recv(65536):
                sink.sendall(data)
        Relay._drop(source, sink)

    @staticmethod
    def _drop(*sockets: socket.socket) -> None:
        for one in sockets:
            with suppress(OSError):
                one.shutdown(socket.SHUT_RDWR)
            one.close()

    def cut(self) -> None:
        self.down = True
        self._drop(*self._open)
        self._open.clear()

    def close(self) -> None:
        self.cut()
        self._listener.close()


@pytest.fixture
def browser() -> Gated:
    return Gated()


@pytest.fixture
def app(browser: Gated) -> FastAPI:
    """The API with the pages, and the progress page for the audits named in ``ids``."""
    storage = MemoryStorage()
    http = FakeHttp(
        {
            f"{BASE}/robots.txt": _site_file("robots.txt"),
            f"{BASE}/sitemap.xml": _site_file("sitemap.xml"),
        }
    )
    # The two views audit the same site one after the other; an hour passes on this
    # clock between them, so the one crawl per site in ten minutes does not stop one.
    hours = itertools.count()
    app = build_app(
        Settings(_env_file=None),
        browser=browser,
        http=http,
        storage=storage,
        site_limit=SiteRateLimit(
            storage,
            clock=lambda: (
                datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=next(hours))
            ),
        ),
    )
    add_pages(app, storage.get_audit)

    @app.get("/ilerleme", response_class=HTMLResponse)
    async def progress(request: Request, ids: str) -> HTMLResponse:
        audits = [
            {"id": audit_id, "title": title}
            for audit_id, title in zip(ids.split(","), VIEWS, strict=False)
        ]
        return TEMPLATES.TemplateResponse(request, "progress.html", {"audits": audits})

    return app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    # One event loop for the whole test, so the audit goes on between the requests.
    with TestClient(app) as running:
        yield running


@pytest.fixture
def served(app: FastAPI) -> Iterator[str]:
    """The application on a real local port, for a real browser."""
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=0,
            log_level="warning",
            timeout_graceful_shutdown=1,
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + WAIT_SECONDS
    while not server.started:
        assert time.monotonic() < deadline, "the server did not start"
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(WAIT_SECONDS)


def _events(text: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def test_the_progress_page_holds_one_panel_per_view_side_by_side(
    client: TestClient,
) -> None:
    html = client.get("/ilerleme?ids=abc,def").text

    assert 'data-audit-id="abc"' in html and 'data-audit-id="def"' in html
    assert html.index("Mobil") < html.index("Masaüstü")
    assert "md:grid-cols-2" in html
    assert "/static/progress.js" in html
    assert client.get("/static/progress.js").status_code == 200


def test_a_single_audit_gets_one_full_width_panel(client: TestClient) -> None:
    html = client.get("/ilerleme?ids=abc").text

    assert html.count("data-audit-id=") == 1
    assert "md:grid-cols-2" not in html


def test_the_stream_carries_everything_the_page_draws(client: TestClient) -> None:
    audit_id = client.post("/api/audits", json=REQUEST).json()["id"]

    events = _events(client.get(f"/api/audits/{audit_id}/events").text)

    pages = [data for name, data in events if name == "page"]
    assert [(page["number"], page["url"]) for page in pages] == list(
        enumerate(PAGES, start=1)
    )
    assert all({"skipped", "score", "max_score"} <= page.keys() for page in pages)
    rules = [data for name, data in events if name == "rule"]
    assert rules and all(
        {"rule_id", "status", "explanation"} <= r.keys() for r in rules
    )
    assert events[-1][0] == "done"
    # What a page that missed the stream reads instead.
    body = client.get(f"/api/audits/{audit_id}").json()
    assert body["status"] == "done" and body["result"]["plan"]["pages"] == PAGES


def test_a_page_collected_before_it_finished_loading_is_marked_on_the_result(
    client: TestClient, browser: Gated
) -> None:
    browser.half_loaded = PAGES[1]
    audit_id = client.post("/api/audits", json=REQUEST).json()["id"]
    client.get(f"/api/audits/{audit_id}/events")  # ends when the audit is done

    notes = client.get(f"/api/audits/{audit_id}").json()["result"]["page_notes"]
    page = client.get(f"/a/{audit_id}").text

    assert list(notes) == [PAGES[1]]
    assert "tam yüklenmedi" in notes[PAGES[1]][0]
    row = page[page.index(f">{PAGES[1]}<") :]
    assert notes[PAGES[1]][0] in row[: row.index("</tr>")]


@pytest.mark.browser
def test_the_page_catches_up_after_the_connection_drops(
    served: str, browser: Gated
) -> None:
    browser.held = PAGES[2]
    first, second = (
        httpx2.post(f"{served}/api/audits", json=REQUEST).json()["id"] for _ in VIEWS
    )
    assert browser.reached.wait(WAIT_SECONDS)

    relay = Relay(int(served.rsplit(":", 1)[1]))
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        context = chromium.new_context()
        page = context.new_page()
        page.goto(f"http://127.0.0.1:{relay.port}/ilerleme?ids={first},{second}")
        running = page.locator(f'[data-audit-id="{first}"]')
        waiting = page.locator(f'[data-audit-id="{second}"]')
        rows = running.locator("[data-pages] tr")

        # Two pages are scored, the third is still open; the other audit is in line.
        expect(rows).to_have_count(2)
        expect(rows.first).to_contain_text(PAGES[0])
        expect(rows.first).to_contain_text(" / ")
        expect(waiting.locator("[data-status]")).to_contain_text("1. sıra")

        relay.cut()
        expect(running.locator("[data-status]")).to_contain_text("Bağlantı koptu")
        # The lost connection is shown as a warning box, the running step is marked.
        expect(running.locator("[data-status]")).to_have_attribute("data-state", "lost")
        expect(running.locator("[data-bar]")).to_be_visible()
        browser.release.set()
        # Both audits end while the page cannot hear about it.
        for audit_id in (first, second):
            httpx2.get(f"{served}/api/audits/{audit_id}/events", timeout=WAIT_SECONDS)
        expect(rows).to_have_count(2)

        relay.down = False
        for panel, audit_id in ((running, first), (waiting, second)):
            expect(panel.locator("[data-status]")).to_contain_text("Denetim bitti")
            expect(panel.locator("[data-pages] tr")).to_have_count(len(PAGES))
            expect(panel.locator("[data-rules] tr")).not_to_have_count(0)
            expect(panel.locator('[data-pages] tr[data-state="scored"]')).to_have_count(
                len(PAGES)
            )
            expect(panel.locator("[aria-current=step]")).to_have_text("4. Bitti")
            expect(panel.locator("[data-bar]")).to_be_hidden()
            expect(panel.get_by_role("link", name="Sonucu aç")).to_have_attribute(
                "href", f"/a/{audit_id}"
            )
        chromium.close()
    relay.close()


@pytest.mark.browser
def test_a_rule_outcome_stays_on_one_line_on_a_narrow_screen(served: str) -> None:
    # A visitor has no AI, so the AI rules of the content category are not applicable.
    asked = {**REQUEST, "categories": ["E"]}
    audit_id = httpx2.post(f"{served}/api/audits", json=asked).json()["id"]
    httpx2.get(f"{served}/api/audits/{audit_id}/events", timeout=WAIT_SECONDS)

    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        page = chromium.new_context(viewport={"width": 320, "height": 640}).new_page()
        page.goto(f"{served}/ilerleme?ids={audit_id}")
        outcome = page.locator("[data-rules] tr > :nth-child(2)").filter(
            has_text="Uygulanamaz"
        )
        expect(outcome.first).to_be_visible()
        # The lines the word is drawn on: one box for each.
        lines = outcome.first.evaluate(
            """cell => {
                const range = document.createRange();
                range.selectNodeContents(cell);
                return new Set([...range.getClientRects()].map(box => box.top)).size;
            }"""
        )
        chromium.close()

    assert lines == 1
