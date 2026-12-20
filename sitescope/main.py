"""Composition root: the only module that chooses and wires adapters."""

from dataclasses import dataclass
from importlib.metadata import version
from urllib.parse import urlsplit

from fastapi import FastAPI

from sitescope.adapters.http.client import HttpxClient
from sitescope.app.pipeline import run_rules
from sitescope.config import Settings
from sitescope.core.models import (
    AuditRequest,
    AuditResult,
    CrawlPlan,
    PageSnapshot,
    Probes,
    SiteSnapshot,
)
from sitescope.core.profile import Profile, load_profile
from sitescope.core.scoring import build_scorecard
from sitescope.core.urlguard import normalize
from sitescope.ports.http import Http

# The architecture document names a page size limit without a value.
# TODO: move to the settings once the limit is decided.
_MAX_HTML_BYTES = 5_000_000


class StartPageUnavailable(Exception):
    """The start page gave no response, or the address guard refused it."""


@dataclass(frozen=True)
class Engine:
    """The thin line: one page over plain HTTP, the registered rules, a score card.

    Discovery, the browser, storage and the AI steps join in later slices.
    """

    http: Http
    profile: Profile

    async def audit(self, request: AuditRequest) -> AuditResult:
        """Audit the start page; ValueError when the address is not plain http(s)."""
        site = normalize(request.url)
        # The adapter runs the address guard on every hop and answers None when refused.
        fetched = await self.http.get_text(site.start_url, _MAX_HTML_BYTES)
        if fetched is None:
            raise StartPageUnavailable(site.start_url)
        page = PageSnapshot(
            url=site.start_url,
            final_url=fetched.final_url,
            status=fetched.status,
            redirect_chain=fetched.redirect_chain,
            headers=fetched.headers,
            html=fetched.text,
        )
        snapshot = SiteSnapshot(
            site=site, pages=[page], probes=await self._probe(site.start_url)
        )
        results = await run_rules(snapshot, request.categories, self.profile.params)
        return AuditResult(
            request=request,
            site=site,
            plan=CrawlPlan(pages=[page.url]),
            scorecard=build_scorecard(results, self.profile),
            findings=[finding for result in results for finding in result.findings],
            versions={"engine": version("sitescope"), "profile": "default"},
        )

    async def _probe(self, start_url: str) -> Probes:
        root = urlsplit(start_url)._replace(path="/", query="")
        over_http = await self.http.get_text(root._replace(scheme="http").geturl(), 0)
        over_https = await self.http.get_text(root._replace(scheme="https").geturl(), 0)
        return Probes(
            https_redirect=over_http.final_url.startswith("https://")
            if over_http
            else None,
            # shortcut: no answer is "not measured", the port cannot tell a bad
            # certificate from a closed port; upgrade when the adapter reports why.
            certificate_valid=True if over_https else None,
        )


def build_engine(settings: Settings | None = None) -> Engine:
    """Build the audit engine with the adapters the settings select."""
    settings = settings or Settings()
    return Engine(
        http=HttpxClient(
            settings.page_timeout_seconds,
            allow_private_hosts=settings.allow_private_hosts,
        ),
        profile=load_profile(),
    )


def build_app(settings: Settings | None = None) -> FastAPI:
    """Build the web application."""
    app = FastAPI(title="SiteScope")
    app.state.settings = settings or Settings()
    return app
