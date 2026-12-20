"""Cookie consent dialogs are dismissed and bot protection pages are told apart."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sitescope.adapters.browser.challenge import NOT_ALLOWED, is_bot_challenge
from sitescope.adapters.browser.consent import NOT_DISMISSED
from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.browser.playwright import PlaywrightBrowser
from sitescope.core.models import PageSnapshot

SITES_DIR = Path(__file__).parent.parent.parent / "fixtures" / "sites"
PLAIN = "<!doctype html><title>Shop</title><h1>Shop</h1>"
CHALLENGE = (SITES_DIR / "guarded" / "dogrulama" / "index.html").read_text(
    encoding="utf-8"
)


@pytest.mark.parametrize(
    ("status", "headers", "html"),
    [
        (200, {}, CHALLENGE),
        (403, {}, "<title>\n  Attention Required! | Cloudflare </title>"),
        (403, {"cf-mitigated": "challenge"}, PLAIN),
        (202, {"X-Amzn-Waf-Action": "challenge"}, PLAIN),
        (200, {}, PLAIN + "<script>window._cf_chl_opt = {};</script>"),
        (403, {}, PLAIN + '<div id="px-captcha"></div>'),
        (503, {"set-cookie": "lang=tr; Path=/\n_abck=abc; Secure"}, PLAIN),
        (403, {}, PLAIN + '<script src="/_Incapsula_Resource?x=1"></script>'),
        (403, {}, "<TITLE>Access Denied</TITLE>"),
    ],
)
def test_bot_protection_page_is_recognised(
    status: int, headers: dict[str, str], html: str
) -> None:
    assert is_bot_challenge(status, headers, html)


@pytest.mark.parametrize(
    ("status", "headers", "html"),
    [
        (200, {}, PLAIN),
        (200, {}, (SITES_DIR / "good" / "index.html").read_text(encoding="utf-8")),
        # An ordinary error page is the site's own answer and is scored as one.
        (403, {}, "<title>403 Forbidden</title>"),
        (503, {}, "<title>Service unavailable</title>"),
        # Protected sites send these on every page, also on the ones they let through.
        (200, {"set-cookie": "_abck=abc; Secure\n__cf_bm=1"}, PLAIN),
        (200, {}, PLAIN + '<script src="/cdn-cgi/challenge-platform/x.js"></script>'),
        (200, {"cf-mitigated": ""}, "<h1>Just a moment...</h1>"),
        (403, {"set-cookie": "session=_abck"}, PLAIN),
    ],
)
def test_ordinary_page_is_not_taken_for_bot_protection(
    status: int, headers: dict[str, str], html: str
) -> None:
    assert not is_bot_challenge(status, headers, html)


async def test_fake_browser_refuses_a_recorded_bot_protection_page(
    tmp_path: Path,
) -> None:
    url = "http://guarded.test/"
    recorded = PageSnapshot(
        url=url,
        final_url=url,
        status=403,
        redirect_chain=[],
        headers={},
        html=CHALLENGE,
    )
    (tmp_path / "page.json").write_text(recorded.model_dump_json(), encoding="utf-8")
    fake = FakeBrowser(tmp_path)

    with pytest.raises(PermissionError, match="otomatik denetime izin vermiyor"):
        await fake.snapshot(await fake.open_context(), url)


@pytest.fixture
async def browser() -> AsyncIterator[PlaywrightBrowser]:
    started = PlaywrightBrowser(timeout_seconds=10, allow_private_hosts=True)
    yield started
    await started.close()


async def snap(browser: PlaywrightBrowser, url: str) -> PageSnapshot:
    session = await browser.open_context()
    try:
        return await browser.snapshot(session, url)
    finally:
        await browser.close_context(session)


@pytest.mark.browser
async def test_consent_dialog_is_dismissed_with_its_accept_button(
    browser: PlaywrightBrowser, fixture_sites: dict[str, str]
) -> None:
    page = await snap(browser, fixture_sites["guarded"] + "/cerez/")

    assert 'data-consent="accepted"' in page.html
    assert page.console_errors is None


@pytest.mark.browser
async def test_consent_dialog_that_stays_open_is_noted_on_the_snapshot(
    browser: PlaywrightBrowser, fixture_sites: dict[str, str]
) -> None:
    page = await snap(browser, fixture_sites["guarded"] + "/cerez-kapanmayan/")

    assert page.console_errors == [NOT_DISMISSED]
    assert page.notes == ["consent_not_dismissed"]
    assert "<h1>Kapanmayan çerez penceresi</h1>" in page.html


@pytest.mark.browser
async def test_page_without_a_consent_dialog_gets_no_note(
    browser: PlaywrightBrowser, fixture_sites: dict[str, str]
) -> None:
    page = await snap(browser, fixture_sites["multipage"] + "/gizlilik.html")

    assert page.console_errors is None


@pytest.mark.browser
async def test_bot_protection_page_gives_no_snapshot_and_says_why(
    browser: PlaywrightBrowser, fixture_sites: dict[str, str]
) -> None:
    with pytest.raises(PermissionError) as refused:
        await snap(browser, fixture_sites["guarded"] + "/dogrulama/")

    assert str(refused.value) == NOT_ALLOWED
    assert "otomatik denetime izin vermiyor" in NOT_ALLOWED
