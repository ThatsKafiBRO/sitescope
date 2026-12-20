"""The crawl plan is cut at the account's page limit and timed by its page count."""

from sitescope.adapters.storage import MemoryStorage
from sitescope.app.quotas import Quotas
from sitescope.core.crawl import build_plan, plan_time_limit
from sitescope.core.models import CrawlPlan
from sitescope.ports.storage import User

START = "https://example.test/"
SITEMAP = [f"https://example.test/sayfa-{number}" for number in range(40)]
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)
LISTED = User(
    id="u2", email="hoca@example.test", display_name="Hoca", email_verified=True
)
QUOTAS = Quotas(MemoryStorage(), allowlist=[LISTED.email])


def _plan(user: User | None) -> CrawlPlan:
    plan, _ = build_plan(
        START,
        robots_txt=None,
        pages_html={},
        sitemap_urls=SITEMAP,
        max_pages=QUOTAS.max_pages(user),
    )
    return plan


def test_a_standard_member_gets_a_plan_of_fifteen_pages() -> None:
    assert _plan(MEMBER).pages == [START, *SITEMAP[:14]]


def test_a_visitor_gets_a_plan_of_five_pages() -> None:
    assert _plan(None).pages == [START, *SITEMAP[:4]]


def test_an_account_with_access_gets_every_page() -> None:
    assert _plan(LISTED).pages == [START, *SITEMAP]


def test_the_time_limit_grows_with_the_pages_of_the_plan() -> None:
    assert plan_time_limit(_plan(None), page_timeout=15, cap=480) == 75
    assert plan_time_limit(_plan(MEMBER), page_timeout=15, cap=480) == 225


def test_the_time_limit_stops_at_the_cap_unless_the_account_has_none() -> None:
    assert plan_time_limit(_plan(LISTED), page_timeout=15, cap=480) == 480
    assert plan_time_limit(_plan(LISTED), page_timeout=15, cap=None) == 615
