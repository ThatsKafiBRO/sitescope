"""Measure an N page audit: wall time and peak memory, then try Chromium's own sandbox.

    python scripts/measure_audit.py https://example.org --pages 10

Memory is read from /proc, so it is reported on Linux only (the container).

With ``--service`` the audit is asked from a running SiteScope instead, twice, and
the moments of its progress are timed as a browser would see them:

    python scripts/measure_audit.py https://example.org --service https://<service>

The service picks the page count from the account. MEASURE_SESSION in the environment
is sent as the session cookie of a signed-in account; without it the audit is a
visitor's (fewer pages, no AI).
"""

import argparse
import asyncio
import contextlib
import json
import os
import re
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Self, get_args

import httpx2
from playwright.async_api import async_playwright

from sitescope.adapters.browser.playwright import PlaywrightBrowser
from sitescope.adapters.http.client import HttpxClient
from sitescope.app.pipeline import AuditFailed, audit_site
from sitescope.config import Settings
from sitescope.core.models import Category
from sitescope.core.profile import load_profile
from sitescope.web.auth import SESSION_COOKIE

_SAMPLE_SECONDS = 0.5
_MAX_TEXT_BYTES = 5_000_000  # robots.txt and each sitemap
_CGROUP_PEAK = Path("/sys/fs/cgroup/memory.peak")  # cgroup v2 only
_KIB_PER_MIB = 1024
_STATUS_FIELD = re.compile(r"^(Pid|PPid|VmRSS):\s+(\d+)", re.MULTILINE)
_AI_RULES = ("E1", "E2", "E4")  # the rules a model scores
_SERVICE_TIMEOUT_SECONDS = 60.0  # the stream sends a keep-alive every 15 seconds
_SESSION_VARIABLE = "MEASURE_SESSION"

# Seconds since the audit was asked for, the event's name and its data.
type TimedEvent = tuple[float, str, dict[str, object]]


def tree_rss_kib(statuses: Iterable[str], root: int) -> int:
    """Sum of VmRSS over `root` and its descendants, from /proc/<pid>/status texts."""
    rss: dict[int, int] = {}
    children: dict[int, list[int]] = {}
    for text in statuses:
        fields = {name: int(value) for name, value in _STATUS_FIELD.findall(text)}
        if "Pid" not in fields:
            continue
        rss[fields["Pid"]] = fields.get("VmRSS", 0)
        children.setdefault(fields.get("PPid", 0), []).append(fields["Pid"])
    total, queue = 0, [root]
    while queue:
        pid = queue.pop()
        total += rss.get(pid, 0)
        queue += children.get(pid, [])
    return total


def _read_statuses() -> list[str]:
    statuses = []
    for path in Path("/proc").glob("[0-9]*/status"):
        with contextlib.suppress(OSError):  # the process ended between list and read
            statuses.append(path.read_text())
    return statuses


class _PeakSampler:
    """Highest tree RSS seen while the block runs; None where /proc has no status files."""

    peak_kib: int | None = None

    async def _run(self) -> None:
        while True:
            # shortcut: samples can miss a spike shorter than the interval; the cgroup
            # peak printed next to it is exact where the kernel exposes it.
            self.peak_kib = max(
                self.peak_kib or 0, tree_rss_kib(_read_statuses(), os.getpid())
            )
            await asyncio.sleep(_SAMPLE_SECONDS)

    async def __aenter__(self) -> Self:
        self._task = (
            asyncio.create_task(self._run())
            if Path("/proc/self/status").exists()
            else None
        )
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task


async def _sandbox_result() -> str:
    """Whether Chromium starts and opens a page with its own sandbox switched on."""
    try:
        async with async_playwright() as playwright:
            chromium = await playwright.chromium.launch(chromium_sandbox=True)
            page = await chromium.new_page()
            await page.goto("about:blank")
            await chromium.close()
    except Exception as error:  # noqa: BLE001 - any failure is the answer being measured
        return f"failed ({type(error).__name__}: {str(error).splitlines()[0]})"
    return "worked"


def _mib(kib: int | None) -> str:
    return "not measured" if kib is None else f"{kib / _KIB_PER_MIB:.0f}"


async def measure(url: str, pages: int) -> bool:
    settings = Settings()
    browser = PlaywrightBrowser(
        settings.page_timeout_seconds, allow_private_hosts=settings.allow_private_hosts
    )
    http = HttpxClient(
        settings.page_timeout_seconds, allow_private_hosts=settings.allow_private_hosts
    )
    started = time.perf_counter()
    failure, audit = None, None
    async with _PeakSampler() as sampler:
        try:
            audit = await audit_site(
                url,
                get_args(Category),
                browser=browser,
                http=http,
                max_pages=pages,
                max_text_bytes=_MAX_TEXT_BYTES,
                params=load_profile().params,
            )
        except AuditFailed as error:
            failure = str(error)
        finally:
            await browser.close()
    seconds = time.perf_counter() - started

    if audit is None:
        print(f"audit: failed ({failure})")
    else:
        opened = len(audit.snapshot.pages)
        print(f"audit: completed, {opened} of {len(audit.pages)} planned pages opened")
    print(f"pages_requested: {pages}")
    print(f"duration_seconds: {seconds:.1f}")
    # Shared pages are counted once per process, so this is an upper bound.
    print(f"peak_tree_rss_mib: {_mib(sampler.peak_kib)}")
    cgroup_kib = (
        int(_CGROUP_PEAK.read_text()) // 1024 if _CGROUP_PEAK.exists() else None
    )
    print(f"cgroup_memory_peak_mib: {_mib(cgroup_kib)}")
    print(f"chromium_sandbox: {await _sandbox_result()}")
    return failure is None


def moments(events: Iterable[TimedEvent]) -> dict[str, object]:
    """The moments of the speed table, from the progress events of one audit."""
    pages: list[float] = []
    ai, end_seconds, end, crawled = None, None, None, False
    for seconds, name, data in events:
        if name == "page":
            pages.append(seconds)
        elif name == "step" and data.get("step") == "collect":
            crawled = True  # a result from the cache has no collect step
        elif name == "rule":
            # A model that gave no answer leaves its rules not applicable.
            if data.get("rule_id") in _AI_RULES and data.get("status") == "scored":
                ai = seconds
        elif name in ("done", "error"):
            end_seconds, end = seconds, name
    return {
        "crawled": crawled,
        "pages": len(pages),
        "first_page_seconds": pages[0] if pages else None,
        "last_page_seconds": pages[-1] if pages else None,
        "last_ai_rule_seconds": ai,
        "end_seconds": end_seconds,
        "end": end,
    }


async def _service_audit(client: httpx2.AsyncClient, url: str) -> dict[str, object]:
    """Ask the service for one audit and time its events until the stream ends."""
    started = time.perf_counter()
    asked = await client.post(
        "/api/audits",
        json={"url": url, "categories": get_args(Category), "viewport": "mobile"},
    )
    asked.raise_for_status()
    events: list[TimedEvent] = []
    name = ""
    # Events sent before the stream opened are stamped when they arrive, as on the
    # progress page.
    async with client.stream("GET", f"/api/audits/{asked.json()['id']}/events") as live:
        live.raise_for_status()
        async for line in live.aiter_lines():
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
            elif line.startswith("data: "):
                data = json.loads(line.removeprefix("data: "))
                events.append((time.perf_counter() - started, name, data))
    return moments(events)


def _seconds(value: object) -> str:
    return f"{value:.1f}" if isinstance(value, float) else "not measured"


async def measure_service(url: str, service: str) -> bool:
    session = os.environ.get(_SESSION_VARIABLE)
    async with httpx2.AsyncClient(
        base_url=service,
        cookies={SESSION_COOKIE: session} if session else None,
        timeout=_SERVICE_TIMEOUT_SECONDS,
    ) as client:
        started = time.perf_counter()
        (await client.get("/health")).raise_for_status()
        # A cold start only if the service had no running instance before this.
        print(f"first_request_seconds: {time.perf_counter() - started:.1f}")
        first = await _service_audit(client, url)
        # The same choices again: answered from the cache while the result is fresh.
        again = await _service_audit(client, url)
    print(f"account: {'signed in' if session else 'visitor'}")
    print(f"audit: {first['end'] or 'stream ended early'}, {first['pages']} pages")
    for key in ("first_page", "last_page", "last_ai_rule", "end"):
        print(f"{key}_seconds: {_seconds(first[f'{key}_seconds'])}")
    source = "crawled again" if again["crawled"] else "from the cache"
    print(f"repeat: {again['end'] or 'stream ended early'}, {source}")
    print(f"repeat_end_seconds: {_seconds(again['end_seconds'])}")
    return first["end"] == "done" and again["end"] == "done"


def _self_check() -> None:
    def status(pid: int, parent: int, rss: int | None) -> str:
        memory = "" if rss is None else f"VmRSS:\t  {rss} kB\n"
        return f"Name:\tx\nPid:\t{pid}\nPPid:\t{parent}\n{memory}Threads:\t1\n"

    statuses = [
        status(1, 0, 900),  # outside the tree
        status(10, 1, 100),
        status(11, 10, 20),
        status(12, 11, 3),  # grandchild
        status(13, 10, None),  # no VmRSS line: counts as zero
    ]
    assert tree_rss_kib(statuses, 10) == 123
    assert tree_rss_kib(statuses, 99) == 0

    def rule(rule_id: str, status: str = "scored") -> dict[str, object]:
        return {"rule_id": rule_id, "status": status}

    events: list[TimedEvent] = [
        (0.1, "step", {"step": "queued"}),
        (0.2, "step", {"step": "collect"}),
        (6.0, "page", {"number": 1}),
        (40.0, "page", {"number": 2}),
        (41.0, "rule", rule("B2")),  # a site rule is not the model's
        (50.0, "rule", rule("E1")),
        (52.0, "rule", rule("E4", "not_applicable")),  # the model gave no answer
        (55.0, "rule", rule("C1")),  # PageSpeed, after the model
        (56.0, "done", {"score": 80}),
    ]
    assert moments(events) == {
        "crawled": True,
        "pages": 2,
        "first_page_seconds": 6.0,
        "last_page_seconds": 40.0,
        "last_ai_rule_seconds": 50.0,
        "end_seconds": 56.0,
        "end": "done",
    }
    cut = moments(events[:1])  # the stream broke before anything was scored
    assert cut["pages"] == 0
    assert cut["first_page_seconds"] is None
    assert cut["crawled"] is False
    assert cut["end"] is None


if __name__ == "__main__":
    _self_check()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", help="start address of the site to audit")
    parser.add_argument("--pages", type=int, default=10, help="page limit of the audit")
    parser.add_argument(
        "--service",
        help="address of a running SiteScope; the audit is asked from it "
        "(--pages is not used: the service picks the page count)",
    )
    args = parser.parse_args()
    run = (
        measure_service(args.url, args.service.rstrip("/"))
        if args.service
        else measure(args.url, args.pages)
    )
    raise SystemExit(0 if asyncio.run(run) else 1)
