"""FakeBrowser: answers from recorded snapshot files, for tests without a browser."""

from pathlib import Path

from sitescope.adapters.browser.challenge import NOT_ALLOWED, is_bot_challenge
from sitescope.core.models import PageSnapshot, Viewport
from sitescope.core.rules.base import Need
from sitescope.ports.browser import BrowserSession


class FakeBrowser:
    def __init__(self, directory: Path) -> None:
        """Load every ``*.json`` snapshot under the directory, keyed by its page address."""
        recorded = (
            PageSnapshot.model_validate_json(file.read_text(encoding="utf-8"))
            for file in sorted(directory.rglob("*.json"))
        )
        self._pages = {page.url: page for page in recorded}

    async def open_context(
        self, viewport: Viewport = "mobile", collect: frozenset[Need] | None = None
    ) -> BrowserSession:
        """Recorded snapshots are the same whatever is asked for; both are unused."""
        return object()

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        """The recorded snapshot of the address; ConnectionError when there is none.

        PermissionError when the recorded page is a bot protection page, as in a browser.
        """
        if url not in self._pages:
            raise ConnectionError(f"no recorded snapshot for {url}")
        page = self._pages[url]
        if is_bot_challenge(page.status, page.headers, page.html):
            raise PermissionError(NOT_ALLOWED)
        return page

    async def close_context(self, session: BrowserSession) -> None:
        return None

    async def render_pdf(self, html: str) -> bytes:
        """Not a real document: the PDF marker, then the HTML as it was given."""
        return b"%PDF-fake\n" + html.encode()
