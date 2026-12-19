"""Http port: plain requests for robots.txt, sitemaps, pages and link probes."""

from typing import Protocol, runtime_checkable

from sitescope.core.models import Model


class HttpText(Model):
    """A text response after redirects were followed."""

    final_url: str
    status: int
    redirect_chain: list[str]
    headers: dict[str, str]
    text: str


@runtime_checkable
class Http(Protocol):
    async def get_text(self, url: str, max_bytes: int) -> HttpText | None:
        """Fetch a text body of at most max_bytes; None when there is no response."""
        ...

    async def probe(self, urls: list[str]) -> dict[str, int]:
        """Map each address that answered to its status code."""
        ...
