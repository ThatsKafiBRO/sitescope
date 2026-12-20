"""Which finished requests PlaywrightBrowser keeps as resources; stand-ins, no Chromium."""

from dataclasses import dataclass, field

from sitescope.adapters.browser.playwright import _resources
from sitescope.core.models import Resource


@dataclass
class Answer:
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)

    async def all_headers(self) -> dict[str, str]:
        return self.headers


@dataclass
class Asked:
    """Stands in for a finished Playwright request."""

    url: str
    resource_type: str = "script"
    answer: Answer | None = field(default_factory=Answer)
    header_bytes: int = 0
    body_bytes: int = 0

    async def response(self) -> Answer | None:
        return self.answer

    async def sizes(self) -> dict[str, int]:
        return {
            "responseHeadersSize": self.header_bytes,
            "responseBodySize": self.body_bytes,
        }


async def test_resource_size_is_headers_plus_body_and_only_known_headers_are_kept() -> (
    None
):
    asked = Asked(
        "https://shop.test/app.js",
        answer=Answer(
            headers={
                "cache-control": "max-age=60",
                "content-encoding": "gzip",
                "set-cookie": "session=secret",
                "server": "nginx",
            }
        ),
        header_bytes=120,
        body_bytes=880,
    )

    assert await _resources([asked]) == [  # type: ignore[list-item]
        Resource(
            url="https://shop.test/app.js",
            type="script",
            size_bytes=1000,
            headers={"cache-control": "max-age=60", "content-encoding": "gzip"},
        )
    ]


async def test_inline_data_redirect_hops_and_unanswered_requests_are_not_resources() -> (
    None
):
    finished = [
        Asked("data:image/png;base64,AAAA", "image"),
        Asked("https://shop.test/old.css", "stylesheet", Answer(status=301)),
        Asked("https://shop.test/gone.js", answer=None),
        Asked("https://shop.test/new.css", "stylesheet"),
    ]

    kept = await _resources(finished)  # type: ignore[arg-type]

    assert [resource.url for resource in kept] == ["https://shop.test/new.css"]
