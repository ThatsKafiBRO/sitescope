"""The audit's scope reaches the browser in the real application: an audit without
the accessibility category tells it not to collect the accessibility scan."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.core.models import Category, Viewport
from sitescope.core.rules.base import Need
from sitescope.main import build_app
from sitescope.ports.browser import BrowserSession

SNAPSHOTS = Path(__file__).parents[1] / "fixtures" / "snapshots"


class Asked(FakeBrowser):
    """The recorded sites; keeps what each context was opened to collect."""

    def __init__(self) -> None:
        super().__init__(SNAPSHOTS)
        self.collect: list[frozenset[Need] | None] = []

    async def open_context(
        self, viewport: Viewport = "mobile", collect: frozenset[Need] | None = None
    ) -> BrowserSession:
        self.collect.append(collect)
        return await super().open_context(viewport, collect)


@pytest.mark.parametrize(
    ("categories", "scanned"),
    [(["A", "D"], True), (["B", "C", "D", "E"], False)],
)
def test_the_selected_categories_decide_whether_the_scan_is_collected(
    categories: list[Category], scanned: bool
) -> None:
    browser = Asked()
    app = build_app(
        Settings(_env_file=None),
        browser=browser,
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    request = {
        "url": "http://good.test/",
        "categories": categories,
        "viewport": "mobile",
    }

    with TestClient(app) as client:
        audit_id = client.post("/api/audits", json=request).json()["id"]
        client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
        body = client.get(f"/api/audits/{audit_id}").json()

    assert body["status"] == "done", body
    [collect] = browser.collect
    assert collect is not None
    assert (Need.AXE in collect) is scanned
