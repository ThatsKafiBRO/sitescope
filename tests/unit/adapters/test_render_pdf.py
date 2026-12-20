"""render_pdf: report HTML printed to PDF in a real Chromium, with the network shut."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.browser.playwright import PlaywrightBrowser

SNAPSHOTS_DIR = Path(__file__).parents[2] / "fixtures" / "snapshots"
# Every way a report could reach out: a picture, a style sheet, a hint, a script's
# request and a socket. The background colour is there for the print setting.
REPORT = """<!doctype html>
<html lang="tr"><head><title>Rapor</title>
<link rel="stylesheet" href="{site}/style.css">
<link rel="preconnect" href="{site}">
</head><body style="background: #123456"><h1>Rapor</h1>
<img src="{site}/logo.png" alt="">
<script>
  fetch("{site}/data").catch(() => {{}});
  new WebSocket("{socket}/live");
</script></body></html>"""


@pytest.fixture
async def browser() -> AsyncIterator[PlaywrightBrowser]:
    # Private hosts allowed: the address guard would let the local listener through,
    # so only the PDF context's own block keeps the report from reaching it.
    started = PlaywrightBrowser(timeout_seconds=10, allow_private_hosts=True)
    yield started
    await started.close()


@pytest.fixture
async def listener() -> AsyncIterator[tuple[int, list[str]]]:
    """A local port and what connected to it; any connection at all is counted."""
    connections: list[str] = []

    async def accepted(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        connections.append((await reader.read(200)).decode(errors="replace"))
        writer.close()

    server = await asyncio.start_server(accepted, "127.0.0.1", 0)
    yield server.sockets[0].getsockname()[1], connections
    server.close()


@pytest.mark.browser
async def test_html_comes_back_as_a_pdf(browser: PlaywrightBrowser) -> None:
    pdf = await browser.render_pdf("<!doctype html><h1>Rapor</h1><p>İçerik</p>")

    assert pdf.startswith(b"%PDF")
    assert b"%%EOF" in pdf[-1024:]


@pytest.mark.browser
async def test_the_report_cannot_reach_outside(
    browser: PlaywrightBrowser, listener: tuple[int, list[str]]
) -> None:
    port, connections = listener
    html = REPORT.format(
        site=f"http://127.0.0.1:{port}", socket=f"ws://127.0.0.1:{port}"
    )

    pdf = await browser.render_pdf(html)
    await asyncio.sleep(0.5)  # a request still on its way would arrive by now

    assert pdf.startswith(b"%PDF")
    assert connections == []


@pytest.mark.browser
async def test_audits_still_work_after_a_pdf(
    browser: PlaywrightBrowser, fixture_sites: dict[str, str]
) -> None:
    await browser.render_pdf("<!doctype html><h1>Rapor</h1>")

    session = await browser.open_context()
    page = await browser.snapshot(session, fixture_sites["multipage"] + "/")
    await browser.close_context(session)

    assert page.status == 200


async def test_fake_browser_answers_with_a_pdf_that_holds_the_html() -> None:
    pdf = await FakeBrowser(SNAPSHOTS_DIR).render_pdf("<h1>Rapor</h1>")

    assert pdf.startswith(b"%PDF")
    assert b"<h1>Rapor</h1>" in pdf
