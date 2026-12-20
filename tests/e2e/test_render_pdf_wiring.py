"""PDF rendering in the real application: it waits its turn in the audits' own line."""

import asyncio
from pathlib import Path

import httpx2
import pytest

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.core.models import PageSnapshot
from sitescope.main import build_app
from sitescope.ports.browser import BrowserSession

FIXTURES = Path(__file__).parents[1] / "fixtures"
REQUEST = {"url": "http://multipage.test", "categories": ["A"], "viewport": "mobile"}
WAIT_SECONDS = 10


class Gated(FakeBrowser):
    """The recorded sites; the first page waits until the test lets it go."""

    def __init__(self) -> None:
        super().__init__(FIXTURES / "snapshots")
        self.reached = asyncio.Event()
        self.release = asyncio.Event()
        self.rendered: list[str] = []

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        self.reached.set()
        await self.release.wait()
        return await super().snapshot(session, url)

    async def render_pdf(self, html: str) -> bytes:
        self.rendered.append(html)
        return await super().render_pdf(html)


class Broken(FakeBrowser):
    async def render_pdf(self, html: str) -> bytes:
        raise ConnectionError("the browser went away")


async def test_a_pdf_waits_for_the_running_audit_then_comes_back() -> None:
    browser = Gated()
    app = build_app(
        Settings(_env_file=None),
        browser=browser,
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    async with (
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
        asyncio.timeout(WAIT_SECONDS),
    ):
        assert (await client.post("/api/audits", json=REQUEST)).status_code == 202
        await browser.reached.wait()  # the audit holds the browser

        pdf = asyncio.create_task(app.state.render_pdf("<h1>Rapor</h1>"))
        await asyncio.sleep(0.05)
        assert browser.rendered == []  # in line behind the audit

        browser.release.set()
        assert (await pdf).startswith(b"%PDF")
        assert browser.rendered == ["<h1>Rapor</h1>"]


async def test_a_failed_pdf_tells_its_caller_and_the_line_goes_on() -> None:
    app = build_app(
        Settings(_env_file=None),
        browser=Broken(FIXTURES / "snapshots"),
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    async with asyncio.timeout(WAIT_SECONDS):
        for _ in range(2):  # the second shows the line was not stopped by the first
            with pytest.raises(ConnectionError):
                await app.state.render_pdf("<h1>Rapor</h1>")
