"""PageSpeedClient: lab timings from the PageSpeed Insights service."""

import asyncio
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median
from typing import Any

import httpx2

from sitescope.core.models import PerfMetrics, Viewport

logger = logging.getLogger(__name__)

ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
# From the architecture document: the start page and two more pages are measured,
# the start page three times.
MAX_PAGES = 3
START_PAGE_RUNS = 3


@dataclass(frozen=True)
class Reading:
    """What the service said about one page."""

    lab: PerfMetrics
    # Real-user percentiles by the service's own metric names, in its own units;
    # shown as information, never scored. None when the service has no such data.
    field: dict[str, float] | None = None


class PageSpeedClient:
    def __init__(self, api_key: str, timeout_seconds: float) -> None:
        self._api_key = api_key
        self._timeout = timeout_seconds

    async def measure(
        self, urls: list[str], viewport: Viewport
    ) -> dict[str, PerfMetrics]:
        readings = await self.read(urls, viewport)
        return {url: reading.lab for url, reading in readings.items()}

    async def read(self, urls: list[str], viewport: Viewport) -> dict[str, Reading]:
        """Lab values and real-user data per page; an unmeasured page is left out."""
        pages = urls[:MAX_PAGES]
        async with httpx2.AsyncClient(timeout=self._timeout) as client:
            readings = await asyncio.gather(
                *(
                    self._page(
                        client, url, viewport, START_PAGE_RUNS if index == 0 else 1
                    )
                    for index, url in enumerate(pages)
                )
            )
        return {url: reading for url, reading in zip(pages, readings) if reading}

    async def _page(
        self, client: httpx2.AsyncClient, url: str, viewport: Viewport, runs: int
    ) -> Reading | None:
        # TODO: check with a live call whether consecutive requests for one address
        # give separate measurements or the same stored answer.
        answers = [await self._run(client, url, viewport) for _ in range(runs)]
        usable = [answer for answer in answers if answer]
        if not usable:
            return None
        return Reading(
            lab=PerfMetrics(
                lcp_ms=_median(reading.lab.lcp_ms for reading in usable),
                cls=_median(reading.lab.cls for reading in usable),
                tbt_ms=_median(reading.lab.tbt_ms for reading in usable),
            ),
            field=usable[0].field,
        )

    async def _run(
        self, client: httpx2.AsyncClient, url: str, viewport: Viewport
    ) -> Reading | None:
        params = {"url": url, "strategy": viewport, "category": "performance"}
        if self._api_key:
            params["key"] = self._api_key
        try:
            response = await client.get(ENDPOINT, params=params)
            payload = response.json() if response.status_code == 200 else None
        except (httpx2.HTTPError, ValueError) as failed:
            # Only the error type: the request address carries the key.
            logger.warning("pagespeed gave no answer: %s", type(failed).__name__)
            return None
        if payload is None:
            logger.warning("pagespeed answered with status %s", response.status_code)
            return None
        return _reading(payload)


def _reading(payload: Any) -> Reading | None:
    """Pick the values out of one answer; None when it holds no lab value."""
    try:
        audits = payload["lighthouseResult"]["audits"]
        lab = PerfMetrics(
            lcp_ms=_number(audits.get("largest-contentful-paint")),
            cls=_number(audits.get("cumulative-layout-shift")),
            tbt_ms=_number(audits.get("total-blocking-time")),
        )
        metrics = (payload.get("loadingExperience") or {}).get("metrics") or {}
        field = {
            name: float(metric["percentile"])
            for name, metric in metrics.items()
            if isinstance(metric.get("percentile"), int | float)
        }
    except (KeyError, TypeError, AttributeError):
        return None
    if lab == PerfMetrics():
        return None
    return Reading(lab=lab, field=field or None)


def _number(audit: Any) -> float | None:
    value = audit.get("numericValue") if isinstance(audit, dict) else None
    # bool is an int in Python; a true/false here is not a measurement.
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _median(values: Iterable[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return median(known) if known else None
