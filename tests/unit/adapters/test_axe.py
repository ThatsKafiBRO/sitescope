"""axe-core run by PlaywrightBrowser inside the local sample sites, in a real Chromium."""

import hashlib
import re
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

import sitescope.adapters.browser
from sitescope.adapters.browser.playwright import PlaywrightBrowser
from sitescope.core.models import PageSnapshot

VENDOR = Path(sitescope.adapters.browser.__file__).parent / "vendor"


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


def test_vendored_axe_file_matches_the_digest_and_version_in_its_readme() -> None:
    script = (VENDOR / "axe.min.js").read_bytes()
    readme = (VENDOR / "README.md").read_text(encoding="utf-8")

    version = re.search(rb"axe v(\d+\.\d+\.\d+)", script[:200])
    assert version is not None
    assert version.group(1).decode() in readme
    assert hashlib.sha256(script).hexdigest() in readme


@pytest.mark.browser
async def test_flawed_site_reports_missing_alt_text_and_low_contrast_with_selectors(
    browser: PlaywrightBrowser, fixture_sites: dict[str, str]
) -> None:
    page = await snap(browser, fixture_sites["flawed"] + "/")

    assert page.axe_violations is not None
    found = {violation.rule: violation for violation in page.axe_violations}
    # The flawed site carries exactly these two accessibility flaws.
    assert set(found) == {"image-alt", "color-contrast"}
    assert found["image-alt"].selector == "img"
    assert found["image-alt"].impact == "critical"
    assert (
        found["image-alt"].snippet == '<img src="/logo.svg" width="120" height="120">'
    )
    assert found["color-contrast"].selector == ".low-contrast"
    assert found["color-contrast"].impact == "serious"
    assert found["color-contrast"].snippet is not None
    assert found["color-contrast"].snippet.startswith('<p class="low-contrast">')


@pytest.mark.browser
async def test_good_site_is_checked_and_has_no_violations(
    browser: PlaywrightBrowser, fixture_sites: dict[str, str]
) -> None:
    page = await snap(browser, fixture_sites["good"] + "/")

    # An empty list, not None: axe ran and found nothing.
    assert page.axe_violations == []
