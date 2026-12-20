"""Scope selection in the audit line: only the rules of the selected categories run,
only their data is collected, and the maximum score is the sum of their weights.

The rules keep their real category, scope and declared needs; only their verdict is
replaced by a full score, so the maximum does not depend on what the pages contain.

| Collection work | Categories that need it |
|---|---|
| axe results on the page | A |
| sitemap read, link check | B |
| PageSpeed call, page timings | C |
| page resources | C, D |
| site probes | D, E |
| model calls | E |
"""

import json
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import pytest
from pydantic import BaseModel

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.browser.text_extract import extract_text
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.http.probes import MISSING_PATH, check_links, run_probes
from sitescope.adapters.llm.mock import MockClient, recording_path
from sitescope.app.pipeline import SiteAudit, audit_site
from sitescope.app.tasks.page_review import review_pages
from sitescope.config import Settings
from sitescope.core.models import (
    Category,
    PageSnapshot,
    PerfMetrics,
    RuleResult,
    Viewport,
)
from sitescope.core.profile import load_profile
from sitescope.core.rules import registry
from sitescope.core.rules.base import Rule, RuleContext
from sitescope.core.scoring import build_scorecard
from sitescope.ports.browser import BrowserSession
from sitescope.ports.http import HttpText
from sitescope.ports.llm import LLMTask

BASE = "http://scope.test"
HOME = f"{BASE}/"
ABOUT = f"{BASE}/hakkinda.html"
ROBOTS = f"{BASE}/robots.txt"
SITEMAP = f"{BASE}/sitemap.xml"
PROFILE = load_profile()
SETTINGS = Settings(_env_file=None)

SUBSETS: list[list[Category]] = [
    ["A"],
    ["B"],
    ["C"],
    ["D"],
    ["E"],
    ["A", "B"],
    ["C", "D"],
    ["B", "E"],
    ["A", "C", "E"],
    ["A", "B", "C", "D", "E"],
]


def _text(url: str, text: str) -> HttpText:
    return HttpText(final_url=url, status=200, redirect_chain=[], headers={}, text=text)


def _page(url: str) -> PageSnapshot:
    """A page with text and a link to the other one, every browser field collected."""
    return PageSnapshot(
        url=url,
        final_url=url,
        status=200,
        redirect_chain=[],
        headers={},
        html=(
            '<!DOCTYPE html><html lang="tr"><head><title>Atölye</title></head><body>'
            f'<nav><a href="{HOME}">Ana sayfa</a> <a href="{ABOUT}">Hakkında</a></nav>'
            "<main><h1>Atölye</h1><p>Meşe masalar elde yapılır.</p></main>"
            "</body></html>"
        ),
        axe_violations=[],
        perf=PerfMetrics(lcp_ms=1200),
        resources=[],
    )


class RecordingBrowser(FakeBrowser):
    def __init__(self, directory: Path) -> None:
        super().__init__(directory)
        self.opened: list[str] = []

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        self.opened.append(url)
        return await super().snapshot(session, url)


class RecordingHttp(FakeHttp):
    def __init__(self, responses: dict[str, HttpText]) -> None:
        super().__init__(responses)
        self.fetched: list[str] = []
        self.probed: list[str] = []

    async def get_text(self, url: str, max_bytes: int) -> HttpText | None:
        self.fetched.append(url)
        return await super().get_text(url, max_bytes)

    async def probe(self, urls: list[str]) -> dict[str, int]:
        self.probed += urls
        return await super().probe(urls)


class RecordingLlm(MockClient):
    """MockClient that notes every call; the answer it replays is written first, by
    hand and never by a model."""

    def __init__(self, recordings_dir: Path) -> None:
        super().__init__(recordings_dir)
        self._dir = recordings_dir
        self.tasks: list[str] = []

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        self.tasks.append(task.name)
        review = {
            "readability_score": 3,
            "problem_sentences": [],
            "language_issues": [],
        }
        answer = {"reviews": [review for _ in json.loads(task.content)["pages"]]}
        path = recording_path(self._dir, task)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(answer), encoding="utf-8")
        return await super().run(task)


class Lab:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def measure(
        self, urls: list[str], viewport: Viewport
    ) -> dict[str, PerfMetrics]:
        self.calls.append(urls)
        return {url: PerfMetrics(lcp_ms=1200) for url in urls}


@dataclass
class Run:
    audit: SiteAudit
    evaluated: list[tuple[str, str | None]]  # rule id and page, as the rules ran
    browser: RecordingBrowser
    http: RecordingHttp
    llm: RecordingLlm
    lab: Lab
    handshakes: list[str]

    @property
    def results(self) -> list[RuleResult]:
        pages = [result for page in self.audit.pages for result in page.results]
        return pages + self.audit.site_results


@pytest.fixture
def evaluated(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str | None]]:
    """Every real rule answers with a full score and notes that it ran."""
    ran: list[tuple[str, str | None]] = []

    async def full_score(self: Rule, ctx: RuleContext) -> RuleResult:
        page_url = ctx.page.url if ctx.page else None
        ran.append((self.id, page_url))
        return RuleResult(
            rule_id=self.id,
            page_url=page_url,
            status="scored",
            ratio=1.0,
            measured={},
            explanation="stand-in",
            findings=[],
        )

    registry.load_rules()
    for rule in registry.select():
        monkeypatch.setattr(type(rule), "evaluate", full_score)
    return ran


async def _run(
    categories: list[Category], tmp_path: Path, evaluated: list[tuple[str, str | None]]
) -> Run:
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    for number, url in enumerate((HOME, ABOUT)):
        (snapshots / f"{number}.json").write_text(
            _page(url).model_dump_json(), encoding="utf-8"
        )
    browser = RecordingBrowser(snapshots)
    http = RecordingHttp(
        {
            ROBOTS: _text(ROBOTS, f"User-agent: *\nAllow: /\nSitemap: {SITEMAP}\n"),
            SITEMAP: _text(
                SITEMAP,
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                f"<url><loc>{HOME}</loc></url><url><loc>{ABOUT}</loc></url></urlset>",
            ),
        }
    )
    llm = RecordingLlm(tmp_path / "llm")
    lab = Lab()
    handshakes: list[str] = []

    async def certificate_valid(url: str) -> bool | None:
        handshakes.append(url)
        return None

    audit = await audit_site(
        HOME,
        categories,
        browser=browser,
        http=http,
        max_pages=5,
        max_text_bytes=10_000,
        perflab=lab,
        # Wired as in the composition root, over the recording fakes.
        check_links=partial(check_links, http),
        probe=partial(
            run_probes, http, certificate_valid=certificate_valid, max_bytes=10_000
        ),
        review=partial(
            review_pages,
            llm,
            partial(extract_text, max_chars=SETTINGS.max_page_text_chars),
            group_pages=5,
        ),
    )
    return Run(audit, evaluated, browser, http, llm, lab, handshakes)


def _selected_ids(categories: list[Category]) -> set[str]:
    return {rule.id for rule in registry.select() if rule.category in categories}


@pytest.mark.parametrize("categories", SUBSETS, ids="".join)
async def test_only_the_rules_of_the_selected_categories_run(
    categories: list[Category],
    tmp_path: Path,
    evaluated: list[tuple[str, str | None]],
) -> None:
    run = await _run(categories, tmp_path, evaluated)

    expected = {
        (rule.id, url)
        for rule in registry.select(categories)
        for url in ((HOME, ABOUT) if rule.scope == "page" else (None,))
    }
    assert {rule_id[0] for rule_id, _ in run.evaluated} == set(categories)
    assert len(run.evaluated) == len(expected)  # each rule once for a page
    assert set(run.evaluated) == expected
    assert {(r.rule_id, r.page_url) for r in run.results} == expected


@pytest.mark.parametrize("categories", SUBSETS, ids="".join)
async def test_the_maximum_score_is_the_sum_of_the_selected_weights(
    categories: list[Category],
    tmp_path: Path,
    evaluated: list[tuple[str, str | None]],
) -> None:
    run = await _run(categories, tmp_path, evaluated)

    card = build_scorecard(run.results, PROFILE, HOME)
    weights = sum(
        PROFILE.rules[rule_id].weight for rule_id in _selected_ids(categories)
    )
    assert card.max_score == pytest.approx(weights)
    assert card.score == pytest.approx(weights)
    assert [score.category for score in card.categories] == categories
    for score in card.categories:
        assert score.max_score == pytest.approx(
            sum(
                PROFILE.rules[rule_id].weight
                for rule_id in _selected_ids([score.category])
            )
        )


@pytest.mark.parametrize("categories", SUBSETS, ids="".join)
async def test_the_data_of_an_unselected_category_is_not_collected(
    categories: list[Category],
    tmp_path: Path,
    evaluated: list[tuple[str, str | None]],
) -> None:
    run = await _run(categories, tmp_path, evaluated)
    chosen = set(categories)
    seo, perf, probes = "B" in chosen, "C" in chosen, bool(chosen & {"D", "E"})

    # SEO: the sitemap and the link check, both over plain HTTP.
    assert (SITEMAP in run.http.fetched) is seo
    assert run.http.probed == ([HOME, ABOUT] if seo else [])
    assert (run.audit.snapshot.link_checks is not None) is seo
    # Performance: PageSpeed.
    assert run.lab.calls == ([[HOME, ABOUT]] if perf else [])
    assert run.audit.snapshot.pagespeed == (
        {url: PerfMetrics(lcp_ms=1200) for url in (HOME, ABOUT)} if perf else {}
    )
    # Security and content: the three site probes.
    assert (f"{BASE}{MISSING_PATH}" in run.http.fetched) is probes
    assert run.handshakes == (["https://scope.test/"] if probes else [])
    assert (run.audit.snapshot.probes is not None) is probes
    # Content: the model.
    assert run.llm.tasks == (["content_review"] if "E" in chosen else [])
    # What the rules are handed of each page.
    for page in run.audit.snapshot.pages:
        assert (page.axe_violations is not None) is ("A" in chosen)
        assert (page.perf is not None) is perf
        assert (page.resources is not None) is bool(chosen & {"C", "D"})


@pytest.mark.parametrize("categories", SUBSETS, ids="".join)
async def test_every_scope_opens_each_page_once(
    categories: list[Category],
    tmp_path: Path,
    evaluated: list[tuple[str, str | None]],
) -> None:
    run = await _run(categories, tmp_path, evaluated)

    assert run.audit.plan.pages == [HOME, ABOUT]
    assert sorted(run.browser.opened) == sorted([HOME, ABOUT])
    assert ROBOTS in run.http.fetched  # robots.txt is read whatever the scope
