"""PlaywrightBrowser: one Chromium process, one isolated context per audit."""

import asyncio
import logging
from dataclasses import dataclass, field
from functools import partial
from ipaddress import ip_address
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from playwright.async_api import Browser as Chromium
from playwright.async_api import (
    BrowserContext,
    CDPSession,
    ConsoleMessage,
    Page,
    Playwright,
    Request,
    WebSocketRoute,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError
from pydantic import ValidationError

from sitescope.adapters.browser.challenge import NOT_ALLOWED, is_bot_challenge
from sitescope.adapters.browser.consent import (
    DISMISS_ARGS,
    DISMISS_CONSENT,
    NOT_DISMISSED,
)
from sitescope.adapters.browser.retry import NetworkError, retried
from sitescope.adapters.http.client import Resolver, resolve_host
from sitescope.core.models import (
    AxeViolation,
    CollectionNote,
    Cookie,
    FocusCheck,
    PageSnapshot,
    PerfMetrics,
    Resource,
    ShownImage,
    TapTarget,
    Viewport,
)
from sitescope.core.rules.base import Need
from sitescope.core.urlguard import Reason, check_address, normalize
from sitescope.ports.browser import BrowserSession

logger = logging.getLogger(__name__)

# Playwright device descriptors: viewport size, pixel ratio, touch and user agent.
_DEVICES: dict[Viewport, str] = {"mobile": "Pixel 7", "desktop": "Desktop Chrome"}
_SCROLL_PAUSE_MS = 100
_DEFAULT_PORTS = {"http": 80, "https": 443}
# How Chromium names a request the guard cancelled; nothing else here cancels with it.
_BLOCKED = "net::ERR_BLOCKED_BY_CLIENT"
_PIPE_BYTES = 65536
# Characters of the document as the browser holds it; never more than its bytes.
_HTML_LENGTH = "document.documentElement?.outerHTML.length ?? 0"
# What a resource keeps of its response headers: caching, compression and its format.
_RESOURCE_HEADERS = (
    "cache-control",
    "expires",
    "etag",
    "last-modified",
    "content-encoding",
    "content-type",
)
_CONSOLE_LEVELS = ("warning", "error")
_CONSOLE_LIMIT = 50
# Console messages the audit itself causes: a request the guard cancelled (listed under
# its own name) and Playwright's notice that it refused a service worker.
_OWN_NOISE = (_BLOCKED, "blocked by Playwright")
# SOCKS5 (RFC 1928): the connect command, address kinds, and the two replies used here.
_SOCKS_CONNECT, _SOCKS_IPV4, _SOCKS_NAME = 1, 1, 3
_SOCKS_GRANTED = b"\x05\x00\x00\x01" + bytes(6)
_SOCKS_NOT_ALLOWED = b"\x05\x02\x00\x01" + bytes(6)
# Peer connections send packets to addresses of the page's choosing, past the relay.
_NO_PEER_CONNECTIONS = (
    "delete window.RTCPeerConnection; delete window.webkitRTCPeerConnection;"
)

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

# A selector that finds the element again: from its nearest ancestor with an id, or
# from the root, one step per level.
_SELECTOR_OF = """
const selectorOf = (element) => {
  const steps = [];
  for (let node = element; node && node.nodeType === 1; node = node.parentElement) {
    if (node.id) {
      steps.unshift("#" + CSS.escape(node.id));
      break;
    }
    const twins = [...(node.parentElement?.children ?? [])].filter(
      (other) => other.localName === node.localName
    );
    const nth = twins.length > 1 ? `:nth-of-type(${twins.indexOf(node) + 1})` : "";
    steps.unshift(node.localName + nth);
  }
  return steps.join(" > ");
};
"""

# How far the page is wider than the screen, and the size of what a finger has to hit:
# links, buttons and form fields. Left out: what is not shown (also when clipped to a
# pixel, as text for screen readers is) and a link inside a sentence, whose size the
# line of text decides.
_LAYOUT = (
    """
(limit) => {
"""
    + _SELECTOR_OF
    + """
  const inText = (element) =>
    element.localName === "a" &&
    getComputedStyle(element).display === "inline" &&
    [...element.parentNode.childNodes].some(
      (node) => node.nodeType === 3 && node.textContent.trim()
    );
  const targets = [];
  for (const element of document.querySelectorAll(
    "a[href], button, input, select, textarea"
  )) {
    if (targets.length >= limit) break;
    const box = element.getBoundingClientRect();
    const shown =
      box.width > 1 &&
      box.height > 1 &&
      element.checkVisibility({ visibilityProperty: true, opacityProperty: true });
    if (shown && !inText(element)) {
      targets.push({
        selector: selectorOf(element),
        width: box.width,
        height: box.height,
      });
    }
  }
  // Not innerWidth: on a phone that grows with a page that is too wide.
  const root = document.documentElement;
  return {
    overflow_px: Math.max(0, root.scrollWidth - root.clientWidth),
    tap_targets: targets,
  };
}
"""
)
# shortcut: a page with more targets is judged by its first ones; raise the limit if
# real pages reach it.
_TARGET_LIMIT = 500

# The img elements that show a file from the network, as they are laid out. Lazy ones
# have loaded by now: the page was scrolled to its end. An image is below the first
# screen when its top edge is under the screen's height on the unscrolled page.
_IMAGES = """
(limit) => {
  const screen = document.documentElement.clientHeight;
  return [...document.images]
    .filter((image) => image.currentSrc && !image.currentSrc.startsWith("data:"))
    .slice(0, limit)
    .map((image) => {
      const box = image.getBoundingClientRect();
      const shown = box.width > 0 && image.checkVisibility();
      return {
        url: image.currentSrc,
        natural_width: image.naturalWidth,
        shown_width: shown ? box.width : 0,
        below_first_screen: shown && box.top + scrollY >= screen,
        lazy: image.loading === "lazy",
      };
    });
}
"""
# shortcut: as with the targets, a page with more images is judged by its first ones.
_IMAGE_LIMIT = 500

# From the architecture document: the Tab key walks the first ten focusable elements,
# as the last step of collection and for two seconds at most.
_FOCUS_STEPS = 10
_FOCUS_SECONDS = 2
# The element the Tab key just reached: does it look different with the focus than
# without? What counts is the outline, the shadow, the border and the background; a
# side that is not drawn compares as "none" whatever colour it would have. A style
# that fades in would still look unfocused at the moment it is read, so the element's
# transitions are finished first; nothing is added to the page for it, which a content
# security policy would refuse. null when the focus is on no element of the page.
_FOCUS_CHECK = (
    """
() => {
"""
    + _SELECTOR_OF
    + """
  const element = document.activeElement;
  if (!element || element === document.body || element === document.documentElement) {
    return null;
  }
  const drawn = (style, width, color) =>
    style === "none" || parseFloat(width) === 0 ? "none" : `${style} ${width} ${color}`;
  const look = () => {
    getComputedStyle(element).outlineStyle;  // starts what the change of focus fades
    for (const running of element.getAnimations()) {
      if (running instanceof CSSTransition) running.finish();
    }
    const s = getComputedStyle(element);
    return [
      drawn(s.outlineStyle, s.outlineWidth, s.outlineColor),
      s.boxShadow,
      ...["Top", "Right", "Bottom", "Left"].map((side) =>
        drawn(s[`border${side}Style`], s[`border${side}Width`], s[`border${side}Color`])
      ),
      s.backgroundColor,
      s.backgroundImage,
    ].join("|");
  };
  const focused = look();
  element.blur();
  const plain = look();
  // Back, so the next Tab goes on from here.
  element.focus({ preventScroll: true });
  return { selector: selectorOf(element), indicator: focused !== plain };
}
"""
)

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
    # False when no rule of the audit reads the accessibility scan or the focus walk.
    accessibility: bool = True
    partial_urls: list[str] = field(default_factory=list)
    # Requests and sockets the guard cancelled while the current page was collected.
    blocked: list[str] = field(default_factory=list)


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(_PIPE_BYTES):
            writer.write(data)
            await writer.drain()
    finally:
        writer.close()


def _over_size_limit(url: str) -> str:
    return f"the document of {url} is over the size limit"


async def _resources(finished: list[Request]) -> list[Resource]:
    """What each answered request brought: kind, bytes on the wire, kept headers."""
    resources: list[Resource] = []
    for request in finished:
        response = await request.response()
        # Inline data never crossed the network; a redirect hop brought no resource.
        if (
            request.url.startswith("data:")
            or response is None
            or 300 <= response.status < 400
        ):
            continue
        sizes = await request.sizes()
        headers = await response.all_headers()
        resources.append(
            Resource(
                url=request.url,
                type=request.resource_type,
                size_bytes=sizes["responseHeadersSize"] + sizes["responseBodySize"],
                headers={
                    name: headers[name] for name in _RESOURCE_HEADERS if name in headers
                },
            )
        )
    return resources


class PlaywrightBrowser:
    def __init__(
        self,
        timeout_seconds: float,
        *,
        allow_private_hosts: bool = False,
        resolve: Resolver = resolve_host,
        max_html_bytes: int | None = None,
    ) -> None:
        self._timeout = timeout_seconds
        self._max_html_bytes = max_html_bytes
        self._allow_private_hosts = allow_private_hosts
        self._resolve = resolve
        self._starting = asyncio.Lock()
        self._playwright: Playwright | None = None
        self._relay_server: asyncio.Server | None = None
        self._chromium: Chromium | None = None

    async def open_context(
        self, viewport: Viewport = "mobile", collect: frozenset[Need] | None = None
    ) -> PlaywrightSession:
        """Open the isolated context of one audit; the browser starts on first use.

        Without ``Need.AXE`` in ``collect`` axe is not put on the pages and the focus
        walk is not made: the accessibility rules are their only readers.
        """
        chromium = await self._running()
        assert self._playwright
        device = dict(self._playwright.devices[_DEVICES[viewport]])
        del device["default_browser_type"]
        device["user_agent"] += " SiteScope"
        # Nothing is granted, so permission requests are refused; downloads are cancelled.
        # Dialogs need no handler: Playwright dismisses them when nobody listens.
        # A service worker would outlive the page and make requests of its own.
        context = await chromium.new_context(
            **device, accept_downloads=False, service_workers="block"
        )
        await context.add_init_script(_PERF_OBSERVERS)
        await context.add_init_script(_NO_PEER_CONNECTIONS)
        session = PlaywrightSession(
            context, accessibility=collect is None or Need.AXE in collect
        )

        def record(request: Request) -> None:
            if _BLOCKED in (request.failure or ""):
                session.blocked.append(request.url)

        async def refuse(socket: WebSocketRoute) -> None:
            session.blocked.append(socket.url)
            await socket.close()

        # On the context, so tabs the page opens are covered as well.
        context.on("requestfailed", record)
        # Sockets are off for pages. Playwright cannot close one opened inside a web
        # worker; that one still goes through the relay, so only to a checked address.
        await context.route_web_socket("**", refuse)
        return session

    async def _running(self) -> Chromium:
        """The one browser process, started on first use."""
        async with self._starting:
            if self._playwright is None or self._chromium is None:
                try:
                    await self._start()
                except BaseException:
                    # A browser left running without its guard would be used unguarded.
                    await self.close()
                    raise
        assert self._chromium
        return self._chromium

    async def _start(self) -> None:
        self._playwright = await async_playwright().start()
        # Two layers. Every connection Chromium makes goes through the relay, which
        # connects only to an address the guard accepts: this also covers what request
        # interception never sees (prefetch, worker sockets) and a name whose answer
        # changes after the check. Interception cancels a refused request before it is
        # sent and gives it a name to record; it runs at browser level because
        # Playwright's own routing skips redirect hops.
        self._relay_server = await asyncio.start_server(self._relay, "127.0.0.1", 0)
        port = self._relay_server.sockets[0].getsockname()[1]
        self._chromium = await self._playwright.chromium.launch(
            # "<-loopback>": local addresses go through the relay too.
            proxy={"server": f"socks5://127.0.0.1:{port}", "bypass": "<-loopback>"}
        )
        devtools = await self._chromium.new_browser_cdp_session()
        devtools.on("Fetch.requestPaused", partial(self._guard, devtools))
        await devtools.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        """Open the page in a tab of its own and collect it.

        ValueError when the address guard refuses the address, ConnectionError when no
        document came or it is over the size limit, PermissionError when the site answers with a bot protection page
        (its message is the explanation to show). A page still loading at the time limit is collected as it is and
        its address is added to ``session.partial_urls``. A visit that breaks on the
        network is made once more; one that runs out of time is not.
        """
        assert isinstance(session, PlaywrightSession)
        target = await self._checked(url)

        async def visit() -> PageSnapshot:
            session.blocked.clear()
            page = await session.context.new_page()
            try:
                return await self._collect(session, page, url, target)
            finally:
                await page.close()

        return await retried(visit)

    async def close_context(self, session: BrowserSession) -> None:
        assert isinstance(session, PlaywrightSession)
        await session.context.close()

    async def render_pdf(self, html: str) -> bytes:
        """Print the HTML to an A4 PDF, backgrounds included.

        The HTML is handed to a page of a context of its own: no address is opened.
        TimeoutError when the page does not settle within the page time limit.
        """
        chromium = await self._running()
        # The report may quote markup from audited pages, so nothing in it is fetched:
        # the context is offline, and every request and socket is cancelled as well.
        context = await chromium.new_context(
            offline=True, accept_downloads=False, service_workers="block"
        )
        try:
            await context.add_init_script(_NO_PEER_CONNECTIONS)
            await context.route("**", lambda route: route.abort())
            await context.route_web_socket("**", lambda socket: socket.close())
            page = await context.new_page()
            async with asyncio.timeout(self._timeout):
                await page.set_content(html, wait_until="load", timeout=0)
                return await page.pdf(format="A4", print_background=True)
        finally:
            await context.close()

    async def close(self) -> None:
        """Stop the browser process."""
        if self._chromium:
            await self._chromium.close()
        if self._relay_server:
            self._relay_server.close()
        if self._playwright:
            await self._playwright.stop()
        self._playwright = self._relay_server = self._chromium = None

    async def _checked(self, url: str) -> str:
        """The clean address to open; ValueError when the address guard refuses it."""
        target = normalize(url).start_url
        reason = await self._refusal(target)
        if reason == "invalid_ip":
            raise ConnectionError(f"the host of {target} does not resolve")
        if reason:
            raise ValueError(f"address refused: {reason}")
        return target

    async def _refusal(self, url: str) -> Reason | None:
        """Why the browser must not request the address, or None when it may.

        The reason is "invalid_ip" when the host name does not resolve.
        """
        parts = urlsplit(url)
        port = parts.port
        if port is None:
            port = _DEFAULT_PORTS.get(parts.scheme, 0)
        return (await self._vet(parts.scheme, parts.hostname or "", port))[0]

    async def _vet(
        self, scheme: str, host: str, port: int
    ) -> tuple[Reason | None, list[str]]:
        """Why the host must not be connected to, and the addresses it resolved to."""
        try:
            ips = await self._resolve(host, port)
        except OSError:
            ips = []
        # With no address the host alone is judged: metadata by name, IP spellings, port.
        for ip in ips or [""]:
            reason = check_address(
                scheme, host, port, ip, allow_private_hosts=self._allow_private_hosts
            )
            if reason:
                logger.warning("address refused: host=%s reason=%s", host, reason)
                return reason, ips
        return None, ips

    async def _relay(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """One SOCKS5 connection from Chromium: carried to a checked address or refused."""
        upstream: asyncio.StreamWriter | None = None
        try:
            _, methods = await reader.readexactly(2)
            await reader.readexactly(methods)
            writer.write(b"\x05\x00")  # no authentication
            _, command, _, kind = await reader.readexactly(4)
            if kind == _SOCKS_NAME:
                length = (await reader.readexactly(1))[0]
                host = (await reader.readexactly(length)).decode()
            else:
                size = 4 if kind == _SOCKS_IPV4 else 16
                host = str(ip_address(await reader.readexactly(size)))
            port = int.from_bytes(await reader.readexactly(2))
            # The relay sees no scheme; the port tells which default applies.
            scheme = "https" if port == _DEFAULT_PORTS["https"] else "http"
            reason, ips = await self._vet(scheme, host, port)
            if reason or command != _SOCKS_CONNECT:
                writer.write(_SOCKS_NOT_ALLOWED)
                await writer.drain()
                return
            # The address that was checked, not a second look-up of the name.
            source, upstream = await asyncio.open_connection(ips[0], port)
            writer.write(_SOCKS_GRANTED)
            await asyncio.gather(_pipe(reader, upstream), _pipe(source, writer))
        except (OSError, ValueError, asyncio.IncompleteReadError):
            pass  # a side went away, or it did not speak the protocol
        finally:
            writer.close()
            if upstream:
                upstream.close()

    async def _guard(self, devtools: CDPSession, event: dict[str, Any]) -> None:
        """Let a paused request go on, or cancel it when the address guard refuses it."""
        url: str = event["request"]["url"]
        reason: Reason | None
        try:
            # Inline data never reaches the network.
            reason = None if url.startswith("data:") else await self._refusal(url)
        except ValueError:  # an address that cannot even be read is not requested
            reason = "invalid_host"
        answer = "Fetch.failRequest" if reason else "Fetch.continueRequest"
        params = {"requestId": event["requestId"]}
        if reason:
            params["errorReason"] = (
                "NameNotResolved" if reason == "invalid_ip" else "BlockedByClient"
            )
        try:
            await devtools.send(answer, params)
        except PlaywrightError:  # the page went away while its request was checked
            pass

    async def _focus_walk(self, page: Page, url: str) -> list[FocusCheck] | None:
        """What the first elements the Tab key reaches look like with the focus.

        The last step of collection: the key presses reach the page's own scripts.
        Cut short, it keeps what it has; None when it has nothing.
        """
        checks: list[FocusCheck] = []
        try:
            async with asyncio.timeout(_FOCUS_SECONDS):
                for _ in range(_FOCUS_STEPS):
                    await page.keyboard.press("Tab")
                    reached = await page.evaluate(_FOCUS_CHECK)
                    if reached is None:
                        break  # the focus left the page: no further element
                    check = FocusCheck.model_validate(reached)
                    if check.selector in {seen.selector for seen in checks}:
                        break  # the focus is going round
                    checks.append(check)
        except (TimeoutError, PlaywrightError, ValidationError) as error:
            logger.warning(
                "focus walk cut short: url=%s error=%s", url, type(error).__name__
            )
            return checks or None
        return checks

    async def _collect(
        self, session: PlaywrightSession, page: Page, url: str, target: str
    ) -> PageSnapshot:
        # Every page is measured like a first visit; the context alone would reuse
        # files shared with the pages opened before it.
        devtools = await session.context.new_cdp_session(page)
        await devtools.send("Network.enable")
        await devtools.send("Network.setCacheDisabled", {"cacheDisabled": True})
        finished: list[Request] = []
        console: list[str] = []

        def heard(message: ConsoleMessage) -> None:
            ours = any(mark in message.text for mark in _OWN_NOISE)
            if message.type in _CONSOLE_LEVELS and not ours:
                console.append(f"{message.type}: {message.text}")

        # Playwright cannot take a built-in method such as list.append as a listener.
        page.on("requestfinished", lambda request: finished.append(request))
        page.on("console", heard)
        page.on("pageerror", lambda error: console.append(f"error: {error}"))
        response = None
        consent = "none"
        cut_short = False
        try:
            # One limit for the whole visit; Playwright's own per-call limits are off.
            async with asyncio.timeout(self._timeout):
                response = await page.goto(target, wait_until="commit", timeout=0)
                await page.wait_for_load_state("load", timeout=0)
                # Before scrolling, so the dialog does not cover what loads on scroll.
                consent = await page.evaluate(DISMISS_CONSENT, DISMISS_ARGS)
                await page.evaluate(_SCROLL_TO_END, _SCROLL_PAUSE_MS)
                await page.wait_for_load_state("networkidle", timeout=0)
        except (TimeoutError, PlaywrightError) as error:
            if response is None and _BLOCKED in str(error):
                raise ValueError(f"address refused on the way to {url}") from error
            if response is None and isinstance(error, PlaywrightError):
                raise NetworkError(f"no document came from {url}") from error
            if response is None:
                raise ConnectionError(f"no document came from {url}") from error
            session.partial_urls.append(url)
            cut_short = True
            logger.warning("page collected before it finished loading: url=%s", url)
        if response is None:
            raise ConnectionError(f"no document came from {url}")

        try:
            # A page that keeps its main thread busy must not hold the audit forever.
            async with asyncio.timeout(self._timeout):
                if self._max_html_bytes is not None:
                    # Asked before the document is brought over, in a world of its own:
                    # the page's scripts cannot change what the answer is read with.
                    frame = (await devtools.send("Page.getFrameTree"))["frameTree"]
                    world = await devtools.send(
                        "Page.createIsolatedWorld", {"frameId": frame["frame"]["id"]}
                    )
                    length = await devtools.send(
                        "Runtime.evaluate",
                        {
                            "expression": _HTML_LENGTH,
                            "contextId": world["executionContextId"],
                        },
                    )
                    if length["result"]["value"] > self._max_html_bytes:
                        raise ConnectionError(_over_size_limit(url))
                html = await page.content()
                # The page may have grown in between, and a character can be many bytes.
                if (
                    self._max_html_bytes is not None
                    and len(html.encode()) > self._max_html_bytes
                ):
                    raise ConnectionError(_over_size_limit(url))
                headers = await response.all_headers()
                measured = await page.evaluate("window.__sitescopePerf")
        except (TimeoutError, PlaywrightError) as error:
            raise ConnectionError(f"the document of {url} cannot be read") from error
        if is_bot_challenge(response.status, headers, html):
            logger.warning("bot protection page, not collected: url=%s", url)
            raise PermissionError(NOT_ALLOWED)

        chain: list[str] = []
        earlier = response.request.redirected_from
        while earlier:
            chain.insert(0, earlier.url)
            earlier = earlier.redirected_from
        try:
            perf = PerfMetrics.model_validate(measured)
        except ValidationError:  # the page replaced the measurements with its own value
            perf = None
        # None for all when the page does not answer: the rules then leave them out.
        overflow_px: float | None = None
        tap_targets: list[TapTarget] | None = None
        images: list[ShownImage] | None = None
        try:
            async with asyncio.timeout(self._timeout):
                layout = await page.evaluate(_LAYOUT, _TARGET_LIMIT)
                shown = await page.evaluate(_IMAGES, _IMAGE_LIMIT)
            images = [ShownImage.model_validate(image) for image in shown]
            tap_targets = [
                TapTarget.model_validate(target) for target in layout["tap_targets"]
            ]
            overflow_px = float(layout["overflow_px"])
        except (
            TimeoutError,
            PlaywrightError,
            ValidationError,
            LookupError,
            TypeError,
            ValueError,
        ) as error:  # the last four: the page changed what the script reads with
            tap_targets = images = None
            logger.warning(
                "layout not measured: url=%s error=%s", url, type(error).__name__
            )
        # After the document is read, so nothing axe does can show up in the HTML.
        violations: list[AxeViolation] | None = None
        try:
            if session.accessibility:
                async with asyncio.timeout(self._timeout):
                    await page.evaluate(_AXE_SOURCE)
                    found = await page.evaluate(_RUN_AXE)
                violations = [AxeViolation.model_validate(entry) for entry in found]
        except (TimeoutError, PlaywrightError, ValidationError) as error:
            # The page is kept; None tells the rules that accessibility was not checked.
            logger.warning(
                "axe did not finish: url=%s error=%s", url, type(error).__name__
            )
        # None for both when they cannot be read: the rules then know they are missing.
        resources: list[Resource] | None = None
        cookies: list[Cookie] | None = None
        try:
            async with asyncio.timeout(self._timeout):
                resources = await _resources(finished)
                # The cookies the browser would send to this page, flags as it holds them.
                held = await devtools.send("Network.getCookies")
            cookies = [
                Cookie(
                    name=cookie["name"],
                    secure=cookie["secure"],
                    http_only=cookie["httpOnly"],
                    same_site=cookie.get("sameSite"),
                )
                for cookie in held["cookies"]
            ]
        except (TimeoutError, PlaywrightError) as error:
            logger.warning(
                "resources or cookies not read: url=%s error=%s",
                url,
                type(error).__name__,
            )
        focus_checks = (
            await self._focus_walk(page, url) if session.accessibility else None
        )
        notes: list[CollectionNote] = []
        if cut_short:
            notes.append("partial_load")
        if consent == "stuck":
            notes.append("consent_not_dismissed")
        return PageSnapshot(
            url=url,
            final_url=response.url,
            status=response.status,
            redirect_chain=chain,
            headers=headers,
            html=html,
            axe_violations=violations,
            perf=perf,
            resources=resources,
            cookies=cookies,
            # The snapshot has no field of its own for the first two; Chromium reports
            # a cancelled request on the console too, so they are kept with its errors.
            console_errors=[
                *(
                    f"blocked request: {address}"
                    for address in dict.fromkeys(session.blocked)
                ),
                *([NOT_DISMISSED] if consent == "stuck" else []),
                *console[:_CONSOLE_LIMIT],
            ]
            or None,
            overflow_px=overflow_px,
            tap_targets=tap_targets,
            images=images,
            focus_checks=focus_checks,
            notes=notes,
        )
