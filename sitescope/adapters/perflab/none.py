"""NoPerfLab: no timing service; every page stays unmeasured."""

from sitescope.core.models import PerfMetrics, Viewport


class NoPerfLab:
    async def measure(
        self, urls: list[str], viewport: Viewport
    ) -> dict[str, PerfMetrics]:
        return {}
