"""FakeHttp: answers from a dictionary, for tests that must not touch the network."""

from sitescope.ports.http import HttpText


class FakeHttp:
    def __init__(self, responses: dict[str, HttpText]) -> None:
        self._responses = responses

    async def get_text(self, url: str, max_bytes: int) -> HttpText | None:
        page = self._responses.get(url)
        if page is None:
            return None
        text = page.text.encode()[:max_bytes].decode(errors="ignore")
        return page.model_copy(update={"text": text})

    async def probe(self, urls: list[str]) -> dict[str, int]:
        return {
            url: self._responses[url].status for url in urls if url in self._responses
        }
