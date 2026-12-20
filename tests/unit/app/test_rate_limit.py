"""One crawl per site in ten minutes, the audit time limit and the page retry."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.browser.retry import NetworkError, retried
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage, SqlStorage
from sitescope.app.cache import AuditCache, CacheKey
from sitescope.app.pipeline import AuditFailed, audit_site, audit_time_limit
from sitescope.app.rate_limit import _CRAWLS, SiteRateLimit, cached_or_crawl
from sitescope.core.models import (
    AuditRequest,
    AuditResult,
    CrawlPlan,
    PageSnapshot,
    PerfMetrics,
    SiteRef,
    Viewport,
)
from sitescope.core.profile import load_profile
from sitescope.core.rules import registry
from sitescope.core.scoring import build_scorecard
from sitescope.ports.browser import BrowserSession
from sitescope.web.auth import add_auth

FIXTURES = Path(__file__).parents[2] / "fixtures"
HOME = "https://example.com/"
PROFILE = load_profile()
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


def _result() -> AuditResult:
    return AuditResult(
        request=AuditRequest(url=HOME, categories=["A"], viewport="mobile"),
        site=SiteRef(host="example.com", start_url=HOME),
        plan=CrawlPlan(pages=[HOME]),
        scorecard=build_scorecard([], PROFILE, HOME),
        findings=[],
        versions={"engine": "1.0.0", "profile": "default"},
    )


def _key(host: str = "example.com") -> CacheKey:
    return CacheKey(
        host=host,
        pages=(HOME,),
        categories=frozenset({"A"}),
        viewport="mobile",
        profile="default",
        engine="1.0.0",
    )


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def limit(clock: Clock) -> SiteRateLimit:
    return SiteRateLimit(MemoryStorage(), clock=clock)


@pytest.fixture
def cache(clock: Clock) -> AuditCache:
    return AuditCache(PROFILE, clock=clock)


async def test_second_crawl_of_a_site_within_ten_minutes_does_not_start(
    limit: SiteRateLimit, cache: AuditCache, clock: Clock
) -> None:
    assert await cached_or_crawl(_key(), cache=cache, limit=limit) is None

    clock.now += timedelta(minutes=9, seconds=59)
    with pytest.raises(AuditFailed, match="son 10 dakika içinde tarandı"):
        await cached_or_crawl(_key(), cache=cache, limit=limit)


async def test_the_limit_ignores_the_choices(limit: SiteRateLimit) -> None:
    await limit.start("example.com")

    # Scope and viewport are not part of the count: the host alone is.
    with pytest.raises(AuditFailed):
        await limit.start("example.com")


async def test_a_refused_crawl_does_not_extend_the_wait(
    limit: SiteRateLimit, clock: Clock
) -> None:
    await limit.start("example.com")
    clock.now += timedelta(minutes=9)
    with pytest.raises(AuditFailed):
        await limit.start("example.com")

    clock.now += timedelta(minutes=1, seconds=1)
    await limit.start("example.com")


async def test_a_cached_result_is_returned_instead_of_the_error(
    limit: SiteRateLimit, cache: AuditCache, clock: Clock
) -> None:
    await cached_or_crawl(_key(), cache=cache, limit=limit)
    cache.put(_result(), [])

    clock.now += timedelta(minutes=1)
    assert await cached_or_crawl(_key(), cache=cache, limit=limit) == _result()


async def test_the_site_can_be_crawled_again_after_ten_minutes(
    limit: SiteRateLimit, cache: AuditCache, clock: Clock
) -> None:
    await cached_or_crawl(_key(), cache=cache, limit=limit)

    clock.now += timedelta(minutes=10, seconds=1)
    assert await cached_or_crawl(_key(), cache=cache, limit=limit) is None


async def test_another_site_is_not_held_back(limit: SiteRateLimit) -> None:
    await limit.start("example.com")

    await limit.start("other.example")


async def test_the_count_lives_in_storage_not_in_the_process(clock: Clock) -> None:
    storage = MemoryStorage()
    await SiteRateLimit(storage, clock=clock).start("example.com")

    with pytest.raises(AuditFailed):
        await SiteRateLimit(storage, clock=clock).start("example.com")


async def test_nobody_can_register_the_address_the_crawl_counts_are_kept_under(
    tmp_path: Path, clock: Clock
) -> None:
    # SQL storage: it is the one that refuses a second account with the same address.
    url = f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"
    config = Config(Path(__file__).parents[3] / "alembic.ini")
    config.attributes["url"] = url
    # Alembic runs its own event loop, so it needs a thread without one.
    await asyncio.to_thread(command.upgrade, config, "head")
    storage = SqlStorage(url)
    app = FastAPI()
    add_auth(app, storage)
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="https://testserver"
        ) as client:
            response = await client.post(
                "/auth/register",
                json={"email": _CRAWLS.email, "password": "long enough password"},
            )
        assert response.status_code == 422

        await SiteRateLimit(storage, clock=clock).start("example.com")
    finally:
        await storage.close()


def test_time_limit_is_the_page_limit_times_pages_up_to_the_cap() -> None:
    assert audit_time_limit(5, page_timeout=15, cap=480) == 75
    assert audit_time_limit(40, page_timeout=15, cap=480) == 480
    assert audit_time_limit(40, page_timeout=15, cap=None) == 600


class SlowBrowser(FakeBrowser):
    """The recorded sites; every visit takes ten seconds of the fake clock."""

    def __init__(self) -> None:
        super().__init__(FIXTURES / "snapshots")
        self.seconds = 0.0
        self.visited: list[str] = []

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        self.visited.append(url)
        self.seconds += 10
        return await super().snapshot(session, url)


async def test_pages_past_the_audit_time_limit_are_skipped_and_marked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry.load_rules()  # real rules import now, not into the patched dict
    monkeypatch.setattr(registry, "_rules", {})
    base = "http://multipage.test"
    browser = SlowBrowser()

    audit = await audit_site(
        f"{base}/",
        ["A"],
        browser=browser,
        http=FakeHttp({}),
        max_pages=10,
        max_text_bytes=100_000,
        time_limit_seconds=25,
        clock=lambda: browser.seconds,
    )

    assert len(audit.plan.pages) == 5
    assert browser.visited == audit.plan.pages[:3]  # 10 s, 20 s, 30 s: then stop
    assert [p.skipped is None for p in audit.pages] == [True, True, True, False, False]
    assert "Süre sınırı" in (audit.pages[-1].skipped or "")
    assert len(audit.snapshot.pages) == 3


async def test_the_timing_service_does_not_use_up_the_audit_time_limit() -> None:
    browser = SlowBrowser()

    class SlowLab:
        async def measure(
            self, urls: list[str], viewport: Viewport
        ) -> dict[str, PerfMetrics]:
            browser.seconds += 1000
            return {}

    audit = await audit_site(
        "http://multipage.test/",
        ["C"],
        browser=browser,
        http=FakeHttp({}),
        max_pages=3,
        max_text_bytes=100_000,
        perflab=SlowLab(),
        time_limit_seconds=100,
        clock=lambda: browser.seconds,
    )

    assert [page.skipped for page in audit.pages] == [None, None, None]


async def test_a_network_error_is_tried_once_more() -> None:
    calls = 0

    async def visit() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise NetworkError("connection reset")
        return "page"

    assert await retried(visit) == "page"
    assert calls == 2


async def test_a_second_network_error_is_final() -> None:
    calls = 0

    async def visit() -> str:
        nonlocal calls
        calls += 1
        raise NetworkError("connection reset")

    with pytest.raises(NetworkError):
        await retried(visit)
    assert calls == 2


@pytest.mark.parametrize("error", [ConnectionError("no document"), TimeoutError()])
async def test_only_a_network_error_is_retried(error: Exception) -> None:
    calls = 0

    async def visit() -> str:
        nonlocal calls
        calls += 1
        raise error

    with pytest.raises(type(error)):
        await retried(visit)
    assert calls == 1
