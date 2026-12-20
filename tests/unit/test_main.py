import asyncio
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.http.probes import MISSING_PATH
from sitescope.adapters.storage import MemoryStorage
from sitescope.app.quotas import QuotaLimits, Quotas
from sitescope.app.rate_limit import SiteRateLimit
from sitescope.config import Settings
from sitescope.core.models import AuditRequest, AuditResult, Category, PageSnapshot
from sitescope.core.profile import load_profile
from sitescope.main import AuditLine, audit_limits, build_app
from sitescope.ports.browser import BrowserSession
from sitescope.ports.http import HttpText
from sitescope.ports.storage import User
from sitescope.web.events import AuditEvents

SNAPSHOTS = Path(__file__).parents[1] / "fixtures" / "snapshots"


def test_build_app_returns_app_carrying_the_given_settings() -> None:
    settings = Settings(_env_file=None, llm="mock")

    app = build_app(settings)

    assert isinstance(app, FastAPI)
    assert app.state.settings is settings


def test_a_visitor_is_refused_after_the_audits_of_the_hour_are_used_up(
    tmp_path: Path,
) -> None:
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(tmp_path),
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    request = {
        "url": "https://www.example.com",
        "categories": ["A"],
        "viewport": "mobile",
    }

    with TestClient(app) as client:
        answers = [client.post("/api/audits", json=request) for _ in range(4)]
        # An address that is refused anyway does not use up an audit.
        bad = client.post("/api/audits", json={**request, "url": "ftp://x.test"})

    assert [answer.status_code for answer in answers] == [202, 202, 202, 429]
    assert "saatte en fazla 3" in answers[3].json()["detail"]
    assert bad.status_code == 422
    # The refused audit never reached the line.
    started = [answer.json()["id"] for answer in answers[:3]]
    assert all(app.state.events.known(audit_id) for audit_id in started)
    assert len(app.state.events._logs) == 3


def test_a_second_audit_of_a_site_within_ten_minutes_fails_with_the_explanation(
    tmp_path: Path,
) -> None:
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(tmp_path),
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    request = {
        "url": "https://www.example.com",
        "categories": ["A"],
        "viewport": "mobile",
    }

    with TestClient(app) as client:
        client.post("/api/audits", json=request)
        second = client.post("/api/audits", json=request).json()["id"]
        client.get(f"/api/audits/{second}/events")  # ends when the audit does
        body = client.get(f"/api/audits/{second}").json()

    assert body["status"] == "failed"
    assert "Bu site son 10 dakika içinde tarandı" in body["error"]


class CountingBrowser(FakeBrowser):
    """The recorded sites; counts the pages it is asked to open."""

    def __init__(self) -> None:
        super().__init__(SNAPSHOTS)
        self.visits = 0

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        self.visits += 1
        return await super().snapshot(session, url)


def test_the_same_audit_within_the_hour_is_answered_from_the_cache() -> None:
    browser = CountingBrowser()
    storage = MemoryStorage()
    app = build_app(
        Settings(_env_file=None),
        browser=browser,
        http=FakeHttp({}),
        storage=storage,
    )
    wide = {
        "url": "http://multipage.test",
        "categories": ["A", "B"],
        "viewport": "mobile",
    }

    def audit(client: TestClient, request: dict[str, object]) -> str:
        audit_id: str = client.post("/api/audits", json=request).json()["id"]
        client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
        assert client.get(f"/api/audits/{audit_id}").json()["status"] == "done"
        return audit_id

    with TestClient(app) as client:
        first_id = audit(client, wide)
        visits = browser.visits
        again_id = audit(client, wide)
        narrow_id = audit(client, {**wide, "categories": ["A"]})

    assert visits > 0
    assert browser.visits == visits  # the site was not opened again
    first = asyncio.run(storage.get_audit(first_id))
    again = asyncio.run(storage.get_audit(again_id))
    narrow = asyncio.run(storage.get_audit(narrow_id))
    assert first is not None and again is not None and narrow is not None
    assert again.scorecard == first.scorecard
    # The narrower request is cut out of the wider result.
    assert narrow.request.categories == ["A"]
    assert [score.category for score in narrow.scorecard.categories] == ["A"]


def test_an_audit_answered_from_the_cache_still_sends_what_the_page_draws() -> None:
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(SNAPSHOTS),
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    wide = {
        "url": "http://multipage.test",
        "categories": ["A", "B"],
        "viewport": "mobile",
    }

    def drawn(client: TestClient, request: dict[str, object]) -> list[list[str]]:
        audit_id = client.post("/api/audits", json=request).json()["id"]
        blocks = client.get(f"/api/audits/{audit_id}/events").text.strip().split("\n\n")
        events = [
            [line for line in block.splitlines() if not line.startswith("id: ")]
            for block in blocks
        ]
        return [e for e in events if e[0] in ("event: page", "event: rule")]

    with TestClient(app) as client:
        first = drawn(client, wide)
        again = drawn(client, wide)
        narrow = drawn(client, {**wide, "categories": ["A"]})

    assert {event[0] for event in first} == {"event: page", "event: rule"}
    assert again == first
    # The narrower request draws its own categories only.
    pages = [event for event in narrow if event[0] == "event: page"]
    assert len(pages) == len([e for e in first if e[0] == "event: page"])
    assert narrow != first
    assert all('"rule_id": "A' in e[1] for e in narrow if e[0] == "event: rule")


class SlowBrowser(FakeBrowser):
    """The recorded sites; every visit takes ten seconds of the fake clock."""

    def __init__(self) -> None:
        super().__init__(SNAPSHOTS)
        self.seconds = 0.0

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        self.seconds += 10
        return await super().snapshot(session, url)


async def test_the_line_skips_the_pages_left_when_the_time_limit_passes() -> None:
    browser = SlowBrowser()
    storage = MemoryStorage()
    events = AuditEvents()
    line = AuditLine(
        browser=browser,
        http=FakeHttp({}),
        storage=storage,
        events=events,
        profile=load_profile(),
        max_pages=5,
        max_page_text_chars=20_000,
        site_limit=SiteRateLimit(storage),
        time_limit_seconds=25,
        clock=lambda: browser.seconds,
    )

    audit_id = await line.start(
        AuditRequest(url="http://multipage.test", categories=["A"], viewport="mobile"),
        "u1",
    )
    while (status := line.status(audit_id)) and status.status != "done":
        assert status.status != "failed"
        await asyncio.sleep(0)

    skipped = [data["skipped"] for name, data in events.log(audit_id) if name == "page"]
    assert [reason is None for reason in skipped] == [True, True, True, False, False]
    assert "Süre sınırı doldu" in str(skipped[-1])
    # Stored under the account that asked, so it is still theirs after a restart.
    assert await storage.audits_of("u1") == [audit_id]
    # The reason is kept in the result, for the screens and reports that read it.
    result = await storage.get_audit(audit_id)
    assert result is not None
    assert list(result.page_notes) == result.plan.pages[3:]
    assert all("Süre sınırı doldu" in notes[0] for notes in result.page_notes.values())


async def _finished(
    line: AuditLine, user_id: str | None, categories: list[Category]
) -> AuditResult:
    audit_id = await line.start(
        AuditRequest(
            url="http://multipage.test", categories=categories, viewport="mobile"
        ),
        user_id,
    )
    while (status := line.status(audit_id)) and status.status != "done":
        assert status.status != "failed"
        await asyncio.sleep(0)
    result = await line.storage.get_audit(audit_id)
    assert result is not None
    return result


async def _audited(line: AuditLine, user_id: str | None) -> list[str]:
    return (await _finished(line, user_id, ["A"])).plan.pages


def _line(storage: MemoryStorage) -> AuditLine:
    return AuditLine(
        browser=FakeBrowser(SNAPSHOTS),
        http=FakeHttp({}),
        storage=storage,
        events=AuditEvents(),
        profile=load_profile(),
        max_pages=5,
        max_page_text_chars=20_000,
        site_limit=SiteRateLimit(storage),
    )


async def test_the_stored_result_explains_every_rule_result() -> None:
    result = await _finished(_line(MemoryStorage()), None, ["A", "B"])

    explained = {(e.rule_id, e.page_url) for e in result.explanations}
    # Page rules on each audited page, site rules once with no page.
    assert {("A1", page) for page in result.plan.pages} <= explained
    assert ("B2", None) in explained
    assert {rule for rule, _ in explained} == {
        r.rule_id for r in result.scorecard.rules
    }
    assert all(e.explanation for e in result.explanations)


async def test_the_first_page_list_of_a_members_site_is_kept() -> None:
    visited = MemoryStorage()
    await _audited(_line(visited), None)
    assert visited._pages == {}  # a visitor has no account to keep a list under

    storage = MemoryStorage()
    first = await _audited(_line(storage), "u1")
    assert len(first) == 5
    assert await storage.site_pages("u1", "multipage.test") == first


async def test_a_member_is_audited_on_the_kept_page_list_of_the_site() -> None:
    storage = MemoryStorage()
    kept = ["http://multipage.test/", "http://multipage.test/iletisim.html"]
    await storage.save_site_pages("u1", "multipage.test", kept, datetime.now(UTC))

    assert await _audited(_line(storage), "u1") == kept
    # The list is fixed at the first audit: a later one does not replace it.
    assert await storage.site_pages("u1", "multipage.test") == kept


async def test_a_kept_list_of_another_start_address_is_not_used() -> None:
    storage = MemoryStorage()
    kept = ["http://multipage.test/iletisim.html", "http://multipage.test/"]
    await storage.save_site_pages("u1", "multipage.test", kept, datetime.now(UTC))

    assert len(await _audited(_line(storage), "u1")) == 5
    assert await storage.site_pages("u1", "multipage.test") == kept


async def valid_certificate(url: str) -> bool | None:
    return True


def test_an_audit_started_from_the_web_runs_the_site_probes_and_the_link_check() -> (
    None
):
    not_found = f"http://good.test{MISSING_PATH}"
    storage = MemoryStorage()
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(SNAPSHOTS),
        http=FakeHttp(
            {
                "http://good.test/": HttpText(
                    final_url="https://good.test/",
                    status=200,
                    redirect_chain=["http://good.test/"],
                    headers={},
                    text="",
                ),
                not_found: HttpText(
                    final_url=not_found,
                    status=404,
                    redirect_chain=[],
                    headers={},
                    text='<h1>Sayfa bulunamadı</h1><a href="/">Ana sayfa</a>',
                ),
                "http://good.test/gizlilik.html": HttpText(
                    final_url="http://good.test/gizlilik.html",
                    status=200,
                    redirect_chain=[],
                    headers={},
                    text="",
                ),
            }
        ),
        storage=storage,
        certificate_valid=valid_certificate,
    )
    request = {
        "url": "http://good.test",
        "categories": ["B", "D", "E"],
        "viewport": "mobile",
    }

    with TestClient(app) as client:
        audit_id = client.post("/api/audits", json=request).json()["id"]
        client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does

    result = asyncio.run(storage.get_audit(audit_id))
    assert result is not None
    ratios = {rule.rule_id: rule.ratio for rule in result.scorecard.rules}
    assert ratios["D1"] == 1.0
    assert ratios["E5"] == 1.0
    explanations = {
        data["rule_id"]: data["explanation"]
        for name, data in app.state.events.log(audit_id)
        if name == "rule"
    }
    # The links were probed: the rule counts them instead of "not measured".
    assert "bağlantının 0 tanesi kırık" in explanations["B2"]


FORM = {
    "url": "http://multipage.test",
    "categories": ["A"],
    "viewport": "mobile",
    "pages": "2",
}


def test_the_application_serves_the_pages_and_audits_from_the_home_page_form() -> None:
    storage = MemoryStorage()
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(SNAPSHOTS),
        http=FakeHttp({}),
        storage=storage,
    )

    with TestClient(app, follow_redirects=False) as client:
        home = client.get("/")
        privacy = client.get("/privacy")
        styles = client.get("/static/app.css")
        started = client.post("/", data=FORM)
        first = started.headers["location"]
        first_id = first.removeprefix("/a/")
        # Ends when the audit does.
        assert client.get(f"/api/audits/{first_id}/events").status_code == 200
        result = client.get(first)
        # The same site again within ten minutes, in the view nothing is cached for:
        # this audit fails.
        other_view = {**FORM, "viewport": "desktop"}
        second = client.post("/", data=other_view).headers["location"]
        second_id = second.removeprefix("/a/")
        assert client.get(f"/api/audits/{second_id}/events").status_code == 200
        failed = client.get(second)
        unknown = client.get("/a/yok")

    assert home.status_code == 200
    assert 'name="url"' in home.text
    assert privacy.status_code == 200
    assert styles.status_code == 200
    assert started.status_code == 303
    assert result.status_code == 200
    stored = asyncio.run(storage.get_audit(first_id))
    assert stored is not None
    # The page count of the form reached the crawl.
    assert len(stored.plan.pages) == 2
    # An audit without a result shows the live progress, which tells why it stopped.
    assert failed.status_code == 200
    assert f'data-audit-id="{second_id}"' in failed.text
    assert unknown.status_code == 404


def test_an_audit_from_the_form_counts_for_the_quota_and_stays_under_the_page_limit(
    tmp_path: Path,
) -> None:
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(tmp_path),
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    form = {**FORM, "url": "https://www.example.com"}

    with TestClient(app, follow_redirects=False) as client:
        answers = [client.post("/", data=form) for _ in range(4)]
        too_many = client.post("/", data={**form, "pages": "6"})

    assert [answer.status_code for answer in answers] == [303, 303, 303, 429]
    assert too_many.status_code == 422
    assert len(app.state.events._logs) == 3


MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)
LISTED = User(
    id="u2", email="Hoca@Example.test", display_name="Hoca", email_verified=True
)


def _sign_in(app: FastAPI, storage: MemoryStorage, user: User) -> None:
    """Every request comes from this account, as the session guard would mark it."""
    asyncio.run(storage.save_user(user))

    def signed_in(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = user
            await inner(scope, receive, send)

        return marked

    app.add_middleware(signed_in)


def test_an_account_on_the_allow_list_has_no_site_limit(tmp_path: Path) -> None:
    storage = MemoryStorage()
    app = build_app(
        Settings(_env_file=None, allowlist="ekip@example.test, hoca@example.test"),
        browser=FakeBrowser(tmp_path),
        http=FakeHttp({}),
        storage=storage,
    )
    _sign_in(app, storage, LISTED)

    with TestClient(app) as client:
        answers = [
            client.post(
                "/api/audits",
                json={
                    "url": f"https://site{number}.example.com",
                    "categories": ["A"],
                    "viewport": "mobile",
                },
            )
            for number in range(4)
        ]

    # A standard member is refused at the third site of the day.
    assert [answer.status_code for answer in answers] == [202] * 4


def test_the_page_and_time_limits_of_an_audit_follow_the_account() -> None:
    settings = Settings(_env_file=None)
    quotas = Quotas(MemoryStorage(), allowlist=[LISTED.email])

    assert audit_limits(settings, quotas, None, None) == (5, 75)
    assert audit_limits(settings, quotas, None, 9) == (5, 75)
    assert audit_limits(settings, quotas, MEMBER, None) == (15, 225)
    assert audit_limits(settings, quotas, MEMBER, 3) == (3, 45)
    # The longest member audit ends at the cap; an account with access has none.
    wide = Quotas(MemoryStorage(), limits=QuotaLimits(max_pages_member=40))
    assert audit_limits(settings, wide, MEMBER, None) == (40, 480)
    assert audit_limits(settings, quotas, LISTED, 40) == (40, 600)
    assert audit_limits(settings, quotas, LISTED, None) == (15, 225)


def test_a_member_audits_more_pages_than_a_visitor_from_the_form() -> None:
    storage = MemoryStorage()
    app = build_app(
        Settings(_env_file=None, max_pages_anonymous=2),
        browser=FakeBrowser(SNAPSHOTS),
        http=FakeHttp({}),
        storage=storage,
    )
    _sign_in(app, storage, MEMBER)

    with TestClient(app, follow_redirects=False) as client:
        too_many = client.post("/", data={**FORM, "pages": "16"})
        started = client.post("/", data={**FORM, "pages": "4"})
        audit_id = started.headers["location"].removeprefix("/a/")
        client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does

    assert too_many.status_code == 422
    assert "Standart üyede en fazla 15" in too_many.text
    stored = asyncio.run(storage.get_audit(audit_id))
    assert stored is not None
    assert len(stored.plan.pages) == 4


class StuckBrowser(FakeBrowser):
    """Never finishes a page: the audit is still running when the process ends."""

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


def test_an_audit_cut_short_by_a_restart_is_marked_interrupted_at_startup() -> None:
    storage = MemoryStorage()
    request = {
        "url": "http://multipage.test",
        "categories": ["A"],
        "viewport": "mobile",
    }

    def app(browser: FakeBrowser) -> FastAPI:
        return build_app(
            Settings(_env_file=None),
            browser=browser,
            http=FakeHttp({}),
            storage=storage,
        )

    with TestClient(app(StuckBrowser(SNAPSHOTS))) as client:
        running = client.post("/api/audits", json=request).json()["id"]
        waiting = client.post("/api/audits", json=request).json()["id"]
        while client.get(f"/api/audits/{running}").json()["status"] != "running":
            pass
    # Leaving the block ends the first application with both audits unfinished.

    with TestClient(app(FakeBrowser(SNAPSHOTS))) as client:
        after = [
            client.get(f"/api/audits/{audit_id}") for audit_id in (running, waiting)
        ]
        unknown = client.get("/api/audits/never-started")
        page = client.get(f"/a/{running}")

    assert [answer.json()["status"] for answer in after] == ["interrupted"] * 2
    assert unknown.status_code == 404
    assert page.status_code == 200


def test_the_application_starts_when_the_unfinished_audits_cannot_be_read(
    tmp_path: Path,
) -> None:
    class Unreadable(MemoryStorage):
        async def unfinished_audits(self) -> list[str]:
            raise OSError("the database is away")

    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(tmp_path),
        http=FakeHttp({}),
        storage=Unreadable(),
    )

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
