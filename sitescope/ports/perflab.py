"""PerfLab port: lab timing measurements from an external service."""

from typing import Protocol, runtime_checkable

from sitescope.core.models import PerfMetrics, Viewport


@runtime_checkable
class PerfLab(Protocol):
    async def measure(
        self, urls: list[str], viewport: Viewport
    ) -> dict[str, PerfMetrics]:
        """Measure the given pages, start page first, keyed by page url.

        A page the service could not measure is left out of the result.
        """
        ...
