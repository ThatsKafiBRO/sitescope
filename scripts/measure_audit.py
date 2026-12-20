"""Measure an N page audit: wall time and peak memory, then try Chromium's own sandbox.

    python scripts/measure_audit.py https://example.org --pages 10

Memory is read from /proc, so it is reported on Linux only (the container).
"""

import argparse
import asyncio
import contextlib
import os
import re
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Self, get_args

from playwright.async_api import async_playwright

from sitescope.adapters.browser.playwright import PlaywrightBrowser
from sitescope.adapters.http.client import HttpxClient
from sitescope.app.pipeline import AuditFailed, audit_site
from sitescope.config import Settings
from sitescope.core.models import Category
from sitescope.core.profile import load_profile

_SAMPLE_SECONDS = 0.5
_MAX_TEXT_BYTES = 5_000_000  # robots.txt and each sitemap
_CGROUP_PEAK = Path("/sys/fs/cgroup/memory.peak")  # cgroup v2 only
_KIB_PER_MIB = 1024
_STATUS_FIELD = re.compile(r"^(Pid|PPid|VmRSS):\s+(\d+)", re.MULTILINE)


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


if __name__ == "__main__":
    _self_check()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", help="start address of the site to audit")
    parser.add_argument("--pages", type=int, default=10, help="page limit of the audit")
    args = parser.parse_args()
    raise SystemExit(0 if asyncio.run(measure(args.url, args.pages)) else 1)
