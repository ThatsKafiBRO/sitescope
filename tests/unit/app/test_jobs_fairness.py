"""Fairness in the line: between two pages a long audit lets a shorter job go first."""

import asyncio
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.app.jobs import JobManager, Work
from sitescope.app.rate_limit import SiteRateLimit
from sitescope.config import Settings
from sitescope.core.models import AuditRequest, PageSnapshot
from sitescope.core.profile import load_profile
from sitescope.main import AuditLine, build_app
from sitescope.ports.browser import BrowserSession
from sitescope.ports.storage import User
from sitescope.web.api import BATCH_MAX_PAGES
from sitescope.web.events import AuditEvents

SNAPSHOTS = Path(__file__).parents[2] / "fixtures" / "snapshots"
LONG = "http://multipage.test"  # five recorded pages
SHORT = "http://good.test"  # two recorded pages
WAIT_SECONDS = 10
TEAM = User(
    id="u1",
    email="ada@example.test",
    display_name="Ada",
    email_verified=True,
    access="privileged",
)


class Clock:
    """Seconds that pass only when a fake page says so."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _audit(
    manager: JobManager, name: str, pages: int, clock: Clock, log: list[str]
) -> Work:
    """An audit of so many pages, a second each, that gives way between them."""

    async def run() -> None:
        for number in range(1, pages + 1):
            await manager.give_way()
            await asyncio.sleep(0)  # the page is open: others may be submitted
            clock.now += 1
            log.append(f"{name}-{number}")

    return run


async def _all_done(manager: JobManager, *job_ids: str) -> None:
    for _ in range(1000):
        jobs = [manager.get(job_id) for job_id in job_ids]
        if all(job and job.status not in ("queued", "running") for job in jobs):
            return
        await asyncio.sleep(0)
    raise AssertionError(f"{job_ids} did not finish")


async def test_a_short_audit_does_not_wait_for_the_long_one_to_end() -> None:
    manager = JobManager()
    clock = Clock()
    log: list[str] = []
    finished: dict[str, float] = {}

    def timed(name: str, pages: int) -> Work:
        async def run() -> None:
            await _audit(manager, name, pages, clock, log)()
            finished[name] = clock.now

        return run

    await manager.submit("long", timed("long", 10), pages=10)
    await asyncio.sleep(0)  # the long audit is on its first page
    await manager.submit("short", timed("short", 2), pages=2)
    await _all_done(manager, "long", "short")

    assert log[:4] == ["long-1", "short-1", "short-2", "long-2"]
    assert finished == {"short": 3.0, "long": 12.0}  # not 12 and 10
    statuses = [job.status for name in ("long", "short") if (job := manager.get(name))]
    assert statuses == ["done", "done"]


async def test_audits_of_the_same_length_keep_their_order() -> None:
    """The sites of a batch do not open one inside the other."""
    manager = JobManager()
    log: list[str] = []
    for name in ("first", "second", "third"):
        await manager.submit(name, _audit(manager, name, 2, Clock(), log), pages=2)
    await _all_done(manager, "first", "second", "third")

    assert log == ["first-1", "first-2", "second-1", "second-2", "third-1", "third-2"]


async def test_the_shortest_of_the_waiting_jobs_goes_first_and_may_give_way_too() -> (
    None
):
    manager = JobManager()
    log: list[str] = []
    clock = Clock()
    await manager.submit("long", _audit(manager, "long", 3, clock, log), pages=3)
    await asyncio.sleep(0)
    await manager.submit("same", _audit(manager, "same", 3, clock, log), pages=3)
    await manager.submit("mid", _audit(manager, "mid", 2, clock, log), pages=2)
    await manager.submit("tiny", _audit(manager, "tiny", 1, clock, log), pages=1)
    await _all_done(manager, "long", "same", "mid", "tiny")

    assert log == [
        "long-1",
        "tiny-1",
        "mid-1",
        "mid-2",
        "long-2",
        "long-3",
        "same-1",
        "same-2",
        "same-3",
    ]


async def test_the_long_audit_keeps_place_zero_and_a_failed_short_one_lets_it_go_on() -> (
    None
):
    manager = JobManager()
    seen: list[int | None] = []

    async def broken() -> None:
        seen.append(manager.position("long"))
        raise RuntimeError("text quoted from the page")

    async def long() -> None:
        await asyncio.sleep(0)
        await manager.give_way()
        seen.append(manager.position("long"))

    await manager.submit("long", long, pages=10)
    await asyncio.sleep(0)
    await manager.submit("broken", broken, pages=1)
    await _all_done(manager, "long", "broken")

    assert seen == [0, 0]
    statuses = [job.status for name in ("long", "broken") if (job := manager.get(name))]
    assert statuses == ["done", "failed"]


async def test_giving_way_with_nobody_in_line_or_outside_a_job_does_nothing() -> None:
    manager = JobManager()
    await manager.give_way()  # no job is running

    await manager.submit("only", manager.give_way)
    await _all_done(manager, "only")


class Logged(FakeBrowser):
    """The recorded sites; notes each visit and runs a hook before it."""

    def __init__(self, before: Callable[[str], Awaitable[None]] | None = None) -> None:
        super().__init__(SNAPSHOTS)
        self.before = before
        self.opened: list[str] = []

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        if self.before:
            await self.before(url)
        self.opened.append(url)
        return await super().snapshot(session, url)


def _request(url: str) -> AuditRequest:
    return AuditRequest(url=url, categories=["B", "D"], viewport="mobile")


async def test_the_time_spent_waiting_is_not_taken_from_the_long_audits_limit() -> None:
    clock = Clock()
    started: list[str] = []

    async def a_second_per_page(url: str) -> None:
        clock.now += 1
        if not started:  # the long audit is on its first page
            started.append(await line.start(_request(SHORT), max_pages=2))

    browser = Logged(a_second_per_page)
    storage = MemoryStorage()
    line = AuditLine(
        browser=browser,
        http=FakeHttp({}),
        storage=storage,
        events=AuditEvents(),
        profile=load_profile(),
        max_pages=5,
        max_page_text_chars=1000,
        site_limit=SiteRateLimit(storage),
        time_limit_seconds=4.5,  # its own five pages fit; the short one's two do not
        clock=clock,
    )

    long = await line.start(_request(LONG))
    await _all_done(line.jobs, long, *started)

    assert browser.opened[:4] == [
        f"{LONG}/",
        f"{SHORT}/",
        f"{SHORT}/gizlilik.html",
        f"{LONG}/hakkimizda.html",
    ]
    assert len([url for url in browser.opened if url.startswith(LONG)]) == 5


def _signed_in(app: FastAPI, user: User) -> TestClient:
    """Every request comes from this account, as the session guard would mark it."""

    def guard(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = user
            await inner(scope, receive, send)

        return marked

    app.add_middleware(guard)
    return TestClient(app)


def test_a_site_of_a_batch_runs_between_the_pages_of_a_longer_audit() -> None:
    """Through the real application: request -> line -> browser, by page counts."""
    reached, release = threading.Event(), threading.Event()

    async def hold_the_second_page(url: str) -> None:
        if url == f"{LONG}/hakkimizda.html":
            reached.set()
            await asyncio.to_thread(release.wait, WAIT_SECONDS)

    browser = Logged(hold_the_second_page)
    storage = MemoryStorage()
    asyncio.run(storage.save_user(TEAM))
    settings = Settings(_env_file=None)
    assert settings.max_pages_member > BATCH_MAX_PAGES  # the single audit is longer
    app = build_app(settings, browser=browser, http=FakeHttp({}), storage=storage)
    body = {"categories": ["B", "D"], "viewport": "mobile"}
    with _signed_in(app, TEAM) as client:
        long = client.post("/api/audits", json={"url": LONG, **body}).json()["id"]
        assert reached.wait(WAIT_SECONDS)
        batch = client.post("/api/batches", json={"urls": [SHORT], **body}).json()
        [row] = batch["rows"]
        release.set()
        for audit_id in (row["audit_id"], long):
            client.get(f"/api/audits/{audit_id}/events")  # ends with the audit
        statuses = [
            client.get(f"/api/audits/{audit_id}").json()["status"]
            for audit_id in (row["audit_id"], long)
        ]

    assert statuses == ["done", "done"]
    assert browser.opened[:5] == [
        f"{LONG}/",
        f"{LONG}/hakkimizda.html",
        f"{SHORT}/",
        f"{SHORT}/gizlilik.html",
        f"{LONG}/hizmetler.html",
    ]
