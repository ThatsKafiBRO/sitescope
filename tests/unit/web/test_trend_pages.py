"""The trend page of a site and the comparison page of a batch, both through the
real application: storage -> endpoints' data -> page."""

import asyncio
import hashlib
import json
import re
from pathlib import Path
from typing import Any, get_args

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from selectolax.lexbor import LexborHTMLParser as HTMLParser
from starlette.types import ASGIApp, Receive, Scope, Send

import sitescope.web
from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.core.models import (
    AuditRequest,
    AuditResult,
    Category,
    CategoryScore,
    CrawlPlan,
    PageSnapshot,
    ScoreCard,
    Viewport,
)
from sitescope.core.urlguard import normalize
from sitescope.main import build_app
from sitescope.ports.browser import BrowserSession
from sitescope.ports.storage import User

SNAPSHOTS = Path(__file__).parents[2] / "fixtures" / "snapshots"
VENDOR = Path(sitescope.web.__file__).parent / "static" / "vendor"
URL = "https://www.example.com/"
GOOD = "http://multipage.test"
BROKEN = "http://flawed.test"
ALL: list[Category] = list(get_args(Category))
OWNER = User(
    id="u1",
    email="ada@example.test",
    display_name="Ada",
    email_verified=True,
    access="privileged",
)
STRANGER = OWNER.model_copy(update={"id": "u2", "email": "eve@example.test"})


class OneSiteDown(FakeBrowser):
    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        if url.startswith(BROKEN):
            raise ConnectionError("no document")
        return await super().snapshot(session, url)


def _app(storage: MemoryStorage, user: list[User | None]) -> FastAPI:
    """The real application; every request comes from ``user[0]``, as the session
    guard would mark it."""
    app = build_app(
        Settings(_env_file=None),
        browser=OneSiteDown(SNAPSHOTS),
        http=FakeHttp({}),
        storage=storage,
    )

    def guard(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = user[0]
            await inner(scope, receive, send)

        return marked

    app.add_middleware(guard)
    return app


def _save(
    storage: MemoryStorage,
    audit_id: str,
    categories: list[Category],
    *,
    viewport: Viewport = "mobile",
    score: float = 10,
    models: list[str] | None = None,
) -> None:
    """Store a finished audit that scored ``score`` in each of its categories."""
    card = ScoreCard(
        score=score * len(categories),
        max_score=20 * len(categories),
        categories=[
            CategoryScore(category=c, score=score, max_score=20) for c in categories
        ],
        rules=[],
        pages=[],
    )
    result = AuditResult(
        request=AuditRequest(url=URL, categories=categories, viewport=viewport),
        site=normalize(URL),
        plan=CrawlPlan(pages=[URL]),
        scorecard=card,
        findings=[],
        ai_outputs={"usage": {"models": models}} if models else {},
        versions={"engine": "1.0.0", "profile": "default"},
    )
    asyncio.run(storage.save_audit(audit_id, OWNER.id, result))


def _history() -> MemoryStorage:
    storage = MemoryStorage()
    _save(storage, "mobile-1", ALL, score=10, models=["gemini-x"])
    _save(storage, "desktop-1", ALL, viewport="desktop", score=8)
    _save(storage, "mobile-2", ALL, score=12, models=["claude-x"])
    _save(storage, "mobile-partial", ["C"], score=18)
    return storage


def _charts(tree: HTMLParser) -> list[dict[str, Any]]:
    data = tree.css_first('script#trend-verisi[type="application/json"]')
    assert data is not None
    charts: list[dict[str, Any]] = json.loads(data.text())
    return charts


def _text(tree: HTMLParser) -> str:
    return " ".join(tree.css_first("main").text().split())


def test_trend_page_data_has_a_separate_series_for_each_view() -> None:
    with TestClient(_app(_history(), [OWNER])) as client:
        response = client.get("/sites/www.example.com")
        assert response.status_code == 200
        tree = HTMLParser(response.text)
        scripts = [s.attributes.get("src") for s in tree.css("script[src]")]
        served = [client.get(str(src)).status_code for src in scripts]

    charts = _charts(tree)
    overall = charts[0]
    assert overall["title"] == "Genel puan"
    mobile, desktop = overall["series"]
    assert (mobile["viewport"], mobile["label"]) == ("mobile", "Mobil")
    assert (desktop["viewport"], desktop["label"]) == ("desktop", "Masaüstü")
    assert [p["score"] for p in mobile["points"]] == [50, 60]
    assert [p["score"] for p in desktop["points"]] == [40]
    # A canvas for each chart, drawn by the vendored library: nothing from a CDN.
    assert len(tree.css("canvas[data-chart]")) == len(charts)
    assert scripts == [
        "http://testserver/static/vendor/chart.umd.min.js",
        "http://testserver/static/trend.js",
    ]
    assert served == [200, 200]


def test_trend_page_has_a_chart_for_each_category_and_marks_a_model_change() -> None:
    with TestClient(_app(_history(), [OWNER])) as client:
        tree = HTMLParser(client.get("/sites/example.com").text)

    charts = {chart["title"]: chart for chart in _charts(tree)}
    assert list(charts) == [
        "Genel puan",
        "Erişilebilirlik",
        "SEO",
        "Performans",
        "Güvenlik",
        "İçerik",
    ]
    # The partial audit is in its category's line only.
    performance = charts["Performans"]["series"][0]["points"]
    assert [p["score"] for p in performance] == [10, 12, 18]
    for title in ("Genel puan", "İçerik"):
        mobile = charts[title]["series"][0]["points"]
        assert [p["model_changed"] for p in mobile] == [False, True]
    assert not any(p["model_changed"] for p in charts["SEO"]["series"][0]["points"])
    # The same is readable without the drawing.
    text = _text(tree)
    assert "example.com" in text
    assert "50 / 100" in text
    assert "Model değişti: claude-x" in text
    assert tree.css_first('a[href="/a/desktop-1"]') is not None


def test_trend_page_is_for_the_account_that_ran_the_audits() -> None:
    user: list[User | None] = [STRANGER]
    with TestClient(_app(_history(), user)) as client:
        stranger = client.get("/sites/example.com").status_code
        user[0] = None
        visitor = client.get("/sites/example.com").status_code
        user[0] = OWNER
        unknown = client.get("/sites/other.test").status_code

    assert (stranger, visitor, unknown) == (404, 404, 404)


def test_batch_page_shows_the_failed_site_and_links_the_csv() -> None:
    storage = MemoryStorage()
    asyncio.run(storage.save_user(OWNER))
    user: list[User | None] = [OWNER]
    batch = {"urls": [GOOD, BROKEN], "categories": ["B", "D"], "viewport": "mobile"}
    with TestClient(_app(storage, user)) as client:
        started = client.post("/api/batches", json=batch).json()
        for row in started["rows"]:
            client.get(f"/api/audits/{row['audit_id']}/events")  # ends with the audit
        good = client.get(f"/api/batches/{started['id']}").json()["rows"][0]
        response = client.get(f"/batches/{started['id']}")
        assert response.status_code == 200
        tree = HTMLParser(response.text)
        link = tree.css_first("a[download]")
        assert link is not None
        export = client.get(str(link.attributes.get("href")))
        user[0] = STRANGER
        strangers = client.get(f"/batches/{started['id']}").status_code

    rows = [
        [" ".join(cell.text().split()) for cell in row.css("th, td")]
        for row in tree.css("tbody tr")
    ]
    headers = [cell.text().strip() for cell in tree.css("thead th")]
    assert headers[:5] == ["Site", "Durum", "Puan", "SEO", "Güvenlik"]
    assert [row[0] for row in rows] == ["multipage.test", "flawed.test"]
    assert rows[0][1] == "Bitti"
    assert rows[0][2].split(" / ")[1] == f"{good['max_score']:g}".replace(".", ",")
    assert rows[1][1:5] == ["Başarısız", "–", "–", "–"]
    assert "Başlangıç sayfası açılamadı." in rows[1]
    assert tree.css_first(f'a[href="/a/{good["audit_id"]}"]') is not None
    assert link.attributes.get("href") == f"/api/batches/{started['id']}/export.csv"
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/csv")
    assert strangers == 404


def test_vendored_chart_library_is_the_one_its_readme_describes() -> None:
    library = (VENDOR / "chart.umd.min.js").read_bytes()
    readme = (VENDOR / "README").read_text(encoding="utf-8")

    version = re.search(r"\| Sürüm \| ([\d.]+) \|", readme)
    assert version is not None
    assert f"Chart.js v{version[1]}".encode() in library[:200]
    assert hashlib.sha256(library).hexdigest() in readme
    assert "MIT" in readme
