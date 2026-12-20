"""PlaywrightBrowser: one Chromium process, one isolated context per audit."""

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import Browser as Chromium
from playwright.async_api import BrowserContext, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError
from pydantic import ValidationError

from sitescope.adapters.http.client import Resolver, resolve_host
from sitescope.core.models import AxeViolation, PageSnapshot, PerfMetrics, Viewport
from sitescope.core.urlguard import check_address, normalize
from sitescope.ports.browser import BrowserSession

logger = logging.getLogger(__name__)

# Playwright device descriptors: viewport size, pixel ratio, touch and user agent.
_DEVICES: dict[Viewport, str] = {"mobile": "Pixel 7", "desktop": "Desktop Chrome"}
_SCROLL_PAUSE_MS = 100

# Runs before the page's own scripts. LCP is the last candidate seen. CLS is the plain sum
# of shifts and TBT counts every long task up to collection: approximations, shown as
# information; the scored timings come from the PerfLab port.
_PERF_OBSERVERS = """
(() => {
  const LONG_TASK_MS = 50;  // by definition, the part of a task beyond this blocks input
  const perf = (window.__sitescopePerf = { lcp_ms: null, cls: 0, tbt_ms: 0 });
  const watch = (type, record) =>
    new PerformanceObserver((list) => list.getEntries().forEach(record)).observe({
      type,
      buffered: true,
    });
  watch("largest-contentful-paint", (entry) => { perf.lcp_ms = entry.startTime; });
  watch("layout-shift", (entry) => { if (!entry.hadRecentInput) perf.cls += entry.value; });
  watch("longtask", (entry) => { perf.tbt_ms += Math.max(0, entry.duration - LONG_TASK_MS); });
})();
"""

# One screen at a time, so content that loads on scroll gets its turn; the page height is
# read again on every step because such content makes the page longer.
_SCROLL_TO_END = """
async (pauseMs) => {
  for (let y = 0; y < document.documentElement.scrollHeight; y += innerHeight) {
    scrollTo(0, y);
    await new Promise((resolve) => setTimeout(resolve, pauseMs));
  }
}
"""

# The pinned axe-core build; its version, source and digest are in vendor/README.md.
_AXE_SOURCE = (Path(__file__).parent / "vendor" / "axe.min.js").read_text(
    encoding="utf-8"
)

# One entry per failing element. A target has one selector per frame or shadow root on
# the way to the element; they are joined outermost first.
_RUN_AXE = """
async () => {
  const results = await axe.run(document, { resultTypes: ["violations"] });
  return results.violations.flatMap((violation) =>
    violation.nodes.map((node) => ({
      rule: violation.id,
      impact: node.impact ?? violation.impact,
      selector: node.target.flat().join(" "),
      snippet: node.html,
    }))
  );
}
"""


@dataclass
class PlaywrightSession:
    """The isolated context of one audit and the pages that hit the time limit in it."""

    context: BrowserContext
    partial_urls: list[str] = field(default_factory=list)


class PlaywrightBrowser:
    def __init__(
        self,
        timeout_seconds: float,
        *,
        allow_private_hosts: bool = False,
        resolve: Resolver = resolve_host,
    ) -> None:
        self._timeout = timeout_seconds
        self._allow_private_hosts = allow_private_hosts
        self._resolve = resolve
        self._starting = asyncio.Lock()
        self._playwright: Playwright | None = None
        self._chromium: Chromium | None = None

    async def open_context(self, viewport: Viewport = "mobile") -> PlaywrightSession:
        """Open the isolated context of one audit; the browser starts on first use."""
        async with self._starting:
            if self._playwright is None or self._chromium is None:
                self._playwright = await async_playwright().start()
                self._chromium = await self._playwright.chromium.launch()
        device = dict(self._playwright.devices[_DEVICES[viewport]])
        del device["default_browser_type"]
        device["user_agent"] += " SiteScope"
        # Nothing is granted, so permission requests are refused; downloads are cancelled.
        # Dialogs need no handler: Playwright dismisses them when nobody listens.
        context = await self._chromium.new_context(**device, accept_downloads=False)
        await context.add_init_script(_PERF_OBSERVERS)
        return PlaywrightSession(context)

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        """Open the page in a tab of its own and collect it.

        ValueError when the address guard refuses the address, ConnectionError when no
        document came. A page still loading at the time limit is collected as it is and
        its address is added to ``session.partial_urls``.
        """
        assert isinstance(session, PlaywrightSession)
        target = await self._checked(url)
        page = await session.context.new_page()
        try:
            return await self._collect(session, page, url, target)
        finally:
            await page.close()

    async def close_context(self, session: BrowserSession) -> None:
        assert isinstance(session, PlaywrightSession)
        await session.context.close()

    async def render_pdf(self, html: str) -> bytes:
        raise NotImplementedError("PDF rendering is not built yet")

    async def close(self) -> None:
        """Stop the browser process."""
        if self._chromium:
            await self._chromium.close()
        if self._playwright:
            await self._playwright.stop()
        self._playwright = self._chromium = None

    async def _checked(self, url: str) -> str:
        """The clean address to open; ValueError when the address guard refuses it."""
        # TODO: redirects and subrequests are not checked yet; request interception
        # will run the guard on every request the browser makes.
        target = normalize(url).start_url
        parts = urlsplit(target)
        host = parts.hostname or ""
        port = parts.port or (443 if parts.scheme == "https" else 80)
        try:
            ips = await self._resolve(host, port)
        except OSError as error:
            raise ConnectionError(f"{host} does not resolve") from error
        for ip in ips:
            reason = check_address(
                parts.scheme,
                host,
                port,
                ip,
                allow_private_hosts=self._allow_private_hosts,
            )
            if reason:
                logger.warning("address refused: host=%s reason=%s", host, reason)
                raise ValueError(f"address refused: {reason}")
        if not ips:
            raise ConnectionError(f"{host} does not resolve")
        return target

    async def _collect(
        self, session: PlaywrightSession, page: Page, url: str, target: str
    ) -> PageSnapshot:
        # Every page is measured like a first visit; the context alone would reuse
        # files shared with the pages opened before it.
        devtools = await session.context.new_cdp_session(page)
        await devtools.send("Network.enable")
        await devtools.send("Network.setCacheDisabled", {"cacheDisabled": True})
        response = None
        try:
            # One limit for the whole visit; Playwright's own per-call limits are off.
            async with asyncio.timeout(self._timeout):
                response = await page.goto(target, wait_until="commit", timeout=0)
                await page.wait_for_load_state("load", timeout=0)
                await page.evaluate(_SCROLL_TO_END, _SCROLL_PAUSE_MS)
                await page.wait_for_load_state("networkidle", timeout=0)
        except (TimeoutError, PlaywrightError) as error:
            if response is None:
                raise ConnectionError(f"no document came from {url}") from error
            session.partial_urls.append(url)
            logger.warning("page collected before it finished loading: url=%s", url)
        if response is None:
            raise ConnectionError(f"no document came from {url}")

        try:
            # A page that keeps its main thread busy must not hold the audit forever.
            async with asyncio.timeout(self._timeout):
                html = await page.content()
                headers = await response.all_headers()
                measured = await page.evaluate("window.__sitescopePerf")
        except (TimeoutError, PlaywrightError) as error:
            raise ConnectionError(f"the document of {url} cannot be read") from error

        chain: list[str] = []
        earlier = response.request.redirected_from
        while earlier:
            chain.insert(0, earlier.url)
            earlier = earlier.redirected_from
        try:
            perf = PerfMetrics.model_validate(measured)
        except ValidationError:  # the page replaced the measurements with its own value
            perf = None
        # After the document is read, so nothing axe does can show up in the HTML.
        violations: list[AxeViolation] | None = None
        try:
            async with asyncio.timeout(self._timeout):
                await page.evaluate(_AXE_SOURCE)
                found = await page.evaluate(_RUN_AXE)
            violations = [AxeViolation.model_validate(entry) for entry in found]
        except (TimeoutError, PlaywrightError, ValidationError) as error:
            # The page is kept; None tells the rules that accessibility was not checked.
            logger.warning(
                "axe did not finish: url=%s error=%s", url, type(error).__name__
            )
        return PageSnapshot(
            url=url,
            final_url=response.url,
            status=response.status,
            redirect_chain=chain,
            headers=headers,
            html=html,
            axe_violations=violations,
            perf=perf,
        )
