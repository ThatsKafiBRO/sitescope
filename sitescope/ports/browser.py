"""Browser port: opens a page in a real browser and returns its snapshot."""

from typing import Protocol, runtime_checkable

from sitescope.core.models import PageSnapshot, Viewport
from sitescope.core.rules.base import Need

# Opaque handle of one isolated context; only the adapter that made it looks inside.
type BrowserSession = object


@runtime_checkable
class Browser(Protocol):
    async def open_context(
        self, viewport: Viewport = "mobile", collect: frozenset[Need] | None = None
    ) -> BrowserSession:
        """Open the isolated context of one audit, with the screen of the viewport.

        ``collect`` names what the audit's rules read; None stands for everything.
        An adapter may leave out work nothing reads: without ``Need.AXE`` the
        accessibility scan is not put on the pages.
        """
        ...

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot: ...

    async def close_context(self, session: BrowserSession) -> None: ...

    async def render_pdf(self, html: str) -> bytes:
        """Render report HTML to PDF; never navigates to an address."""
        ...
