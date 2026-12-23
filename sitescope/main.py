"""Composition root: the only module that chooses and wires adapters."""

import asyncio
import ipaddress
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import cache, partial
from importlib.metadata import version

from fastapi import FastAPI, HTTPException, Request
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.playwright import PlaywrightBrowser
from sitescope.adapters.browser.text_extract import extract_text
from sitescope.adapters.http.client import HttpxClient
from sitescope.adapters.http.probes import CertificateCheck, check_links, run_probes
from sitescope.adapters.llm.claude import ClaudeClient
from sitescope.adapters.llm.fallback import select_client
from sitescope.adapters.llm.gemini import GeminiClient
from sitescope.adapters.llm.off import OffClient
from sitescope.adapters.mail import ConsoleMailer, SmtpMailer
from sitescope.adapters.perflab.pagespeed import PageSpeedClient
from sitescope.adapters.report import markdown as report_markdown
from sitescope.adapters.report import pdf as report_pdf
from sitescope.adapters.storage import SqlStorage
from sitescope.app.cache import AuditCache, CacheKey
from sitescope.app.jobs import Job, JobManager
from sitescope.app.pipeline import (
    AuditFailed,
    OnPage,
    OnRule,
    PageOutcome,
    SiteAudit,
    audit_site,
    audit_time_limit,
    linked_audits,
)
from sitescope.app.quotas import QuotaExceeded, QuotaLimits, Quotas
from sitescope.app.rate_limit import SiteRateLimit, cached_or_crawl
from sitescope.app.tasks import fix_plan
from sitescope.app.tasks.page_review import review_pages
from sitescope.app.tasks.quota import GeminiLimits, QuotaExhausted, QuotaTrackedClient
from sitescope.app.tasks.validation import ValidatedClient
from sitescope.config import LOCAL_URL, Settings
from sitescope.core.models import (
    AuditRequest,
    AuditResult,
    Category,
    PageSnapshot,
    RuleExplanation,
    RuleResult,
    SiteRef,
    Viewport,
)
from sitescope.core.profile import Profile, load_profile
from sitescope.core.rules.base import Need
from sitescope.core.scoring import build_scorecard
from sitescope.core.urlguard import normalize
from sitescope.ports.browser import Browser, BrowserSession
from sitescope.ports.http import Http
from sitescope.ports.llm import LLMClient
from sitescope.ports.mailer import Mailer
from sitescope.ports.perflab import PerfLab
from sitescope.ports.storage import AccessLevel, Storage, User
from sitescope.web.api import AuditStart, AuditStatus, ModelChoice, Reports, add_api
from sitescope.web.auth import OAuthApp, add_auth, current_user
from sitescope.web.events import AuditEvents, add_events
from sitescope.web.pages import AccountPages, AuditChoices, AuditForm, add_pages

# The architecture document names a page size limit without a value.
# TODO: move to the settings once the limit is decided.
_MAX_HTML_BYTES = 5_000_000
# Pages in one content review call: a ten-page audit makes two of them, one for the
# text alternatives and one for the fix plan, within the 3-4 calls an audit of the
# architecture document.
# TODO: move to the settings once the free tier limits are read from AI Studio.
_CONTENT_REVIEW_GROUP_PAGES = 5

logger = logging.getLogger(__name__)

_UNEXPECTED_FAILURE = "Denetim beklenmeyen bir hatayla durdu."


def _versions() -> dict[str, str]:
    return {"engine": version("sitescope"), "profile": "default"}


def _explanations(results: list[RuleResult]) -> list[RuleExplanation]:
    return [
        RuleExplanation(
            rule_id=result.rule_id,
            page_url=result.page_url,
            explanation=result.explanation,
        )
        for result in results
    ]


async def _no_handshake(url: str) -> bool | None:
    return None  # the certificate stays "not measured"


async def _collect(
    request: AuditRequest,
    max_pages: int,
    *,
    browser: Browser,
    http: Http,
    profile: Profile,
    certificate_valid: CertificateCheck,
    llm: LLMClient,
    max_page_text_chars: int,
    perflab: PerfLab | None = None,
    on_page: OnPage | None = None,
    on_rule: OnRule | None = None,
    time_limit_seconds: float | None = None,
    clock: Callable[[], float] = time.monotonic,
    previous: list[str] | None = None,
) -> SiteAudit:
    """The full audit of one request; the web line and the command line share it."""
    return await audit_site(
        request.url,
        request.categories,
        browser=browser,
        http=http,
        max_pages=max_pages,
        max_text_bytes=_MAX_HTML_BYTES,
        params=profile.params,
        on_page=on_page,
        on_rule=on_rule,
        viewport=request.viewport,
        perflab=perflab,
        check_links=partial(check_links, http),
        probe=partial(
            run_probes,
            http,
            certificate_valid=certificate_valid,
            max_bytes=_MAX_HTML_BYTES,
        ),
        review=partial(
            review_pages,
            llm,
            partial(extract_text, max_chars=max_page_text_chars),
            group_pages=_CONTENT_REVIEW_GROUP_PAGES,
        ),
        time_limit_seconds=time_limit_seconds,
        clock=clock,
        previous=previous,
    )


def _result(
    request: AuditRequest, audit: SiteAudit, profile: Profile
) -> tuple[AuditResult, list[RuleResult]]:
    site: SiteRef = audit.snapshot.site
    results: list[RuleResult] = [
        result for page in audit.pages for result in page.results
    ] + audit.site_results
    result = AuditResult(
        request=request,
        site=site,
        plan=audit.plan,
        scorecard=build_scorecard(results, profile, site.start_url),
        findings=[finding for result in results for finding in result.findings],
        explanations=_explanations(results),
        page_notes={
            page.url: [page.skipped] if page.skipped else list(page.notes)
            for page in audit.pages
            if page.skipped or page.notes
        },
        versions=_versions(),
    )
    return result, results


def audit_limits(
    settings: Settings, quotas: Quotas, user: User | None, asked: int | None
) -> tuple[int, float]:
    """Pages and seconds one audit of this account (None: a visitor) may take.

    ``asked`` is the page count that was asked for. An account with access has no
    page limit and no upper time limit; without a count it gets a member's pages.
    """
    limit = quotas.max_pages(user)
    pages = asked or limit or settings.max_pages_member
    if limit is not None:
        pages = min(pages, limit)
    return pages, audit_time_limit(
        pages,
        page_timeout=settings.page_timeout_seconds,
        cap=None if limit is None else settings.member_audit_timeout_seconds,
    )


@dataclass
class _TurnTaking:
    """The browser of one audit in the line: before each page a shorter job that
    waits is let through. ``waited`` is the time that took, by the line's clock."""

    inner: Browser
    give_way: Callable[[], Awaitable[None]]
    clock: Callable[[], float]
    waited: float = 0.0

    async def open_context(
        self, viewport: Viewport = "mobile", collect: frozenset[Need] | None = None
    ) -> BrowserSession:
        return await self.inner.open_context(viewport, collect)

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        before = self.clock()
        await self.give_way()
        self.waited += self.clock() - before
        return await self.inner.snapshot(session, url)

    async def close_context(self, session: BrowserSession) -> None:
        await self.inner.close_context(session)

    async def render_pdf(self, html: str) -> bytes:
        return await self.inner.render_pdf(html)


@dataclass
class AuditLine:
    """Audits started from the web: one at a time, progress published as events."""

    browser: Browser
    http: Http
    storage: Storage
    events: AuditEvents
    profile: Profile
    max_pages: int
    max_page_text_chars: int
    site_limit: SiteRateLimit
    time_limit_seconds: float | None = None
    # The pages and seconds of one audit, from the account and the page count asked
    # for; without it every audit has the line's own two limits above.
    limits: Callable[[User | None, int | None], tuple[int, float]] | None = None
    clock: Callable[[], float] = time.monotonic
    certificate_valid: CertificateCheck = _no_handshake
    # The timing service; without it the timing rules stay unmeasured.
    perflab: PerfLab | None = None
    # The AI client of an account (None: a visitor); without it no audit has AI.
    # The second argument is the model the audit asked for.
    llm_for: Callable[[User | None, ModelChoice], LLMClient] = lambda user, model: (
        OffClient()
    )
    # The models that may answer that client's calls, "" without AI: the result
    # cache keeps an audit with AI apart from one without, and model from model.
    ai_for: Callable[[User | None, ModelChoice], str] = lambda user, model: ""
    jobs: JobManager = field(default_factory=JobManager)
    # Groups whose first audit noted the crawl; the second one is the same crawl.
    _crawling: set[str] = field(default_factory=set)
    _cache: AuditCache = field(init=False)
    # The page list of the last audit of a start address and page count: the cache
    # key holds the list, and it is known only after discovery.
    # shortcut: kept in this process like the cache. A member's site has its kept
    # list in storage instead; a visitor has no account to keep one under.
    _plans: dict[tuple[str, int], tuple[str, ...]] = field(default_factory=dict)
    # What each crawl found, by its page list and view: an audit answered from the
    # cache sends its progress from here, since the stored result keeps neither why
    # a page was skipped nor a site rule's own result.
    # shortcut: kept in this process like the cache, and never emptied.
    _crawls: dict[
        tuple[tuple[str, ...], Viewport], tuple[list[PageOutcome], list[RuleResult]]
    ] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._cache = AuditCache(self.profile)

    async def start(
        self,
        request: AuditRequest,
        user_id: str | None = None,
        max_pages: int | None = None,
        *,
        model: ModelChoice = "auto",
    ) -> str:
        """``max_pages`` is the page count that was asked for; the limit of the
        account still holds. The caller checks ``model`` against the account."""
        audit_id = str(uuid.uuid4())
        self.events.publish(audit_id, "step", {"step": "queued"})
        time_limit = self.time_limit_seconds
        user = await self.storage.get_user(user_id) if user_id else None
        if self.limits is None:
            pages = min(max_pages or self.max_pages, self.max_pages)
        else:
            pages, time_limit = self.limits(user, max_pages)
        # Before the job: its status changes are noted on this row.
        await self.storage.begin_audit(audit_id, user_id, request)
        await self.jobs.submit(
            audit_id,
            partial(
                self._run,
                audit_id,
                request,
                user_id,
                pages,
                time_limit,
                self.llm_for(user, model),
                self.ai_for(user, model),
            ),
            pages=pages,
        )
        return audit_id

    async def start_both(
        self,
        url: str,
        categories: list[Category],
        user_id: str | None = None,
        max_pages: int | None = None,
        *,
        model: ModelChoice = "auto",
    ) -> list[str]:
        group = linked_audits(url, categories, "both")
        return [
            await self.start(request, user_id, max_pages, model=model)
            for request in group.requests
        ]

    async def render_pdf(self, html: str) -> bytes:
        """The HTML as a PDF. It waits its turn in the audits' line, so the browser
        never prints while it collects; what the browser raises reaches the caller."""
        printed: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()

        async def work() -> None:
            if printed.cancelled():  # the caller stopped waiting
                return
            try:
                pdf = await self.browser.render_pdf(html)
            except Exception as error:
                if not printed.cancelled():
                    printed.set_exception(error)
                raise  # the line notes the job as failed
            if not printed.cancelled():
                printed.set_result(pdf)

        # shortcut: the line keeps every finished job, these too; drop them when it
        # learns to forget.
        await self.jobs.submit(f"pdf-{uuid.uuid4()}", work)
        return await printed

    def status(self, audit_id: str) -> AuditStatus | None:
        job = self.jobs.get(audit_id)
        if job is None:
            return None
        return AuditStatus(
            status=job.status, position=self.jobs.position(audit_id), error=job.error
        )

    async def _run(
        self,
        audit_id: str,
        request: AuditRequest,
        user_id: str | None,
        max_pages: int,
        time_limit: float | None,
        llm: LLMClient,
        ai: str = "",
    ) -> None:
        publish = partial(self.events.publish, audit_id)
        try:
            # The page list of a member's site is fixed at its first audit.
            asked = normalize(request.url)
            kept = (
                await self.storage.site_pages(user_id, asked.host) if user_id else None
            )
            # A list kept for another start address of the site is not this audit's.
            previous = kept if kept and kept[0] == asked.start_url else None
            result = await self._audit(
                request, publish, max_pages, time_limit, llm, previous, ai
            )
            publish("step", {"step": "save"})
            await self.storage.save_audit(audit_id, user_id, result)
            if user_id and kept is None:
                await self.storage.save_site_pages(
                    user_id, asked.host, result.plan.pages, datetime.now(UTC)
                )
        except AuditFailed as error:
            publish("error", {"message": str(error)})
            raise
        except Exception:
            # The message may quote page text; the job line logs the error type.
            publish("error", {"message": _UNEXPECTED_FAILURE})
            raise
        card = result.scorecard
        publish("done", {"score": card.score, "max_score": card.max_score})

    async def _audit(
        self,
        request: AuditRequest,
        publish: Callable[..., None],
        max_pages: int,
        time_limit: float | None,
        llm: LLMClient,
        previous: list[str] | None = None,
        ai: str = "",
    ) -> AuditResult:
        # Before anything is fetched: a site crawled a moment ago is left alone.
        # The two linked audits of both views are one crawl; the line runs them in
        # order, and when the first was refused the second asks and is refused too.
        # A fresh result for the same choices is given back without a crawl.
        asked = normalize(request.url)
        versions = _versions()
        key = CacheKey(
            host=asked.host,
            pages=tuple(previous[:max_pages])
            if previous
            else self._plans.get((asked.start_url, max_pages), ()),
            categories=frozenset(request.categories),
            viewport=request.viewport,
            profile=versions["profile"],
            engine=versions["engine"],
            ai=ai,
        )
        group = request.group_id
        if group in self._crawling:
            self._crawling.discard(group)
            cached = self._cache.get(key)
        else:
            cached = await cached_or_crawl(
                key, cache=self._cache, limit=self.site_limit
            )
            if group is not None and cached is None:
                self._crawling.add(group)
        if cached is not None:
            # No crawl, but the progress page draws from these events all the same.
            wanted = set(request.categories)
            pages, site_results = self._crawls[
                tuple(cached.plan.pages), request.viewport
            ]
            for number, outcome in enumerate(pages, start=1):
                kept = [r for r in outcome.results if r.rule_id[0] in wanted]
                self._publish_page(publish, number, replace(outcome, results=kept))
            _publish_rules(publish, [r for r in site_results if r.rule_id[0] in wanted])
            # The plan was written for the stored scope; this request may be narrower.
            return fix_plan.narrowed(cached, wanted).model_copy(
                update={"request": request}
            )
        publish("step", {"step": "collect"})
        number = 0

        async def on_page(outcome: PageOutcome) -> None:
            nonlocal number
            number += 1
            self._publish_page(publish, number, outcome)

        # Site rules as they finish, then the AI rules of each page once answered.
        async def on_rule(result: RuleResult) -> None:
            _publish_rules(publish, [result])

        # The time a shorter job took is not this audit's: its limit does not count it.
        browser = _TurnTaking(self.browser, self.jobs.give_way, self.clock)
        audit = await _collect(
            request,
            max_pages,
            browser=browser,
            http=self.http,
            profile=self.profile,
            certificate_valid=self.certificate_valid,
            llm=llm,
            max_page_text_chars=self.max_page_text_chars,
            perflab=self.perflab,
            on_page=on_page,
            on_rule=on_rule,
            time_limit_seconds=time_limit,
            clock=lambda: self.clock() - browser.waited,
            previous=previous,
        )
        result, results = _result(request, audit, self.profile)
        # Last, from the final scores: one more call, bounded by the AI timeout.
        result = await fix_plan.add_plan(llm, result, audit.snapshot.pages)
        self._plans[asked.start_url, max_pages] = tuple(audit.plan.pages)
        self._crawls[tuple(audit.plan.pages), request.viewport] = (
            audit.pages,
            audit.site_results,
        )
        self._cache.put(result, results, ai)
        return result

    def _publish_page(
        self, publish: Callable[..., None], number: int, outcome: PageOutcome
    ) -> None:
        card = build_scorecard(outcome.results, self.profile)
        publish(
            "page",
            {
                "number": number,  # 1-based place in the crawl plan
                "url": outcome.url,
                "skipped": outcome.skipped,
                "score": card.score,
                "max_score": card.max_score,
            },
        )


def _publish_rules(
    publish: Callable[..., None], site_results: list[RuleResult]
) -> None:
    for rule in site_results:
        publish(
            "rule",
            {
                "rule_id": rule.rule_id,
                "page_url": rule.page_url,  # None for a site rule
                "status": rule.status,
                "ratio": rule.ratio,
                "explanation": rule.explanation,
            },
        )


def build_gemini(settings: Settings) -> QuotaTrackedClient:
    """The Gemini client behind the free tier limits of the settings."""
    return QuotaTrackedClient(
        GeminiClient(
            settings.gemini_api_key.get_secret_value(),
            settings.gemini_model,
            settings.llm_timeout_seconds,
        ),
        GeminiLimits(
            requests_per_minute=settings.gemini_requests_per_minute,
            tokens_per_minute=settings.gemini_tokens_per_minute,
            requests_per_day=settings.gemini_requests_per_day,
        ),
    )


def build_llm(
    settings: Settings,
    *,
    privileged: bool = False,
    choice: ModelChoice = "auto",
    gemini: Callable[[], LLMClient] | None = None,
) -> LLMClient:
    """The AI client the settings select, or the one an audit chose in their place;
    Claude only for an account with access. ``gemini`` hands over a Gemini client
    that other clients share, so the one key's quota is counted once."""
    # shortcut: "mock" is off here; give it its client once the recordings are wired.
    if settings.llm == "off" or settings.llm == "mock":
        return OffClient()
    anthropic_key = settings.anthropic_api_key.get_secret_value()
    client = select_client(
        settings.llm if choice == "auto" else choice,
        privileged=privileged and bool(anthropic_key),  # no key, no Claude
        gemini=gemini or partial(build_gemini, settings),
        claude=lambda: ClaudeClient(
            anthropic_key, settings.claude_model, settings.llm_timeout_seconds
        ),
        # The tracked client raises its own error for the provider's and for a
        # limit it refused itself.
        quota_errors=(QuotaExhausted,),
    )
    # Every call to a model goes out marked as untrusted and comes back validated.
    return client if isinstance(client, OffClient) else ValidatedClient(client)


def build_perflab(settings: Settings) -> PerfLab | None:
    """The PageSpeed client when a key is set; without one nothing is measured."""
    key = settings.pagespeed_api_key.get_secret_value()
    return PageSpeedClient(key, settings.pagespeed_timeout_seconds) if key else None


async def audit_once(
    request: AuditRequest, max_pages: int, settings: Settings | None = None
) -> AuditResult:
    """One audit from the command line, with the adapters the settings select.

    ValueError when the address is not plain http(s); AuditFailed when the audit
    cannot go on.
    """
    settings = settings or Settings()
    browser = PlaywrightBrowser(
        settings.page_timeout_seconds,
        allow_private_hosts=settings.allow_private_hosts,
        max_html_bytes=_MAX_HTML_BYTES,
    )
    http = HttpxClient(
        settings.page_timeout_seconds,
        allow_private_hosts=settings.allow_private_hosts,
    )
    profile = load_profile()
    try:
        audit = await _collect(
            request,
            max_pages,
            browser=browser,
            http=http,
            profile=profile,
            certificate_valid=http.certificate_valid,
            llm=(llm := build_llm(settings)),
            max_page_text_chars=settings.max_page_text_chars,
            perflab=build_perflab(settings),
        )
    finally:
        await browser.close()
    result = _result(request, audit, profile)[0]
    return await fix_plan.add_plan(llm, result, audit.snapshot.pages)


def build_providers(settings: Settings) -> dict[str, OAuthApp]:
    """The sign-in providers the settings hold both credentials of."""
    registered = {
        "github": (settings.github_client_id, settings.github_client_secret),
        "google": (settings.google_client_id, settings.google_client_secret),
    }
    return {
        name: OAuthApp(client_id, secret.get_secret_value())
        for name, (client_id, secret) in registered.items()
        if client_id and secret.get_secret_value()
    }


def build_mailer(settings: Settings) -> Mailer | None:
    """SMTP when an account is set. Without one only the local application prints
    its mails: printed on a published one, their tokens would sit in its log."""
    password = settings.smtp_password.get_secret_value()
    if settings.smtp_username and password:
        return SmtpMailer(
            host=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_username,
            password=password,
            sender=f"SiteScope <{settings.smtp_username}>",
        )
    return ConsoleMailer() if settings.public_url == LOCAL_URL else None


def proxied(inner: ASGIApp) -> ASGIApp:
    """Behind a proxy every connection comes from the proxy; the visitor's address is
    the last X-Forwarded-For value, the one the proxy appended. The values before it
    came with the request, so a client can write them and they are not read.

    The proxy ends TLS and asks the server over plain http; the scheme the visitor
    used is the last X-Forwarded-Proto value, read the same way. The links and
    redirects the application writes with its own address follow it."""

    def last_of(scope: Scope, header: bytes) -> str:
        values = [
            value.decode("latin-1")
            for name, value in scope["headers"]
            if name == header
        ]
        return ",".join(values).rpartition(",")[2].strip()

    # TODO: confirm on Cloud Run that its front end appends the visitor's address
    # last; a load balancer in front of the service would add one more value.
    async def addressed(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            last = last_of(scope, b"x-forwarded-for")
            try:
                ipaddress.ip_address(last)
            except ValueError:
                pass  # no header, or not an address: the connection's own stays
            else:
                scope = {**scope, "client": (last, 0)}
        if scope["type"] == "http":
            scheme = last_of(scope, b"x-forwarded-proto").lower()
            if scheme in ("http", "https"):  # anything else: the connection's own
                scope = {**scope, "scheme": scheme}
        await inner(scope, receive, send)

    return addressed


def build_app(
    settings: Settings | None = None,
    *,
    browser: Browser | None = None,
    http: Http | None = None,
    storage: Storage | None = None,
    site_limit: SiteRateLimit | None = None,
    certificate_valid: CertificateCheck | None = None,
    llm: LLMClient | None = None,
    perflab: PerfLab | None = None,
) -> FastAPI:
    """Build the web application; tests pass their fakes in place of the adapters."""
    settings = settings or Settings()
    closing: list[Callable[[], Awaitable[None]]] = []
    if browser is None:
        browser = chromium = PlaywrightBrowser(
            settings.page_timeout_seconds,
            allow_private_hosts=settings.allow_private_hosts,
            max_html_bytes=_MAX_HTML_BYTES,
        )
        closing.append(chromium.close)
    if storage is None:
        storage = database = SqlStorage(settings.database_url)
        closing.append(database.close)
    if http is None:
        http = client = HttpxClient(
            settings.page_timeout_seconds,
            allow_private_hosts=settings.allow_private_hosts,
        )
        # The handshake is the adapter's own; a fake given by a test has none.
        certificate_valid = certificate_valid or client.certificate_valid

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # What the storage still holds as unfinished was cut short by a restart.
        try:
            cut_short = await storage.unfinished_audits()
        except Exception as error:  # noqa: BLE001 - the application starts without them
            logger.error("unfinished audits were not read: %s", type(error).__name__)
            cut_short = []
        await line.jobs.restore(Job(id=a, status="running") for a in cut_short)
        yield
        for close in closing:
            await close()

    async def note_status(job: Job) -> None:
        await storage.set_audit_status(job.id, job.status)

    events = AuditEvents()
    quotas = Quotas(
        storage,
        allowlist=[email for email in settings.allowlist.split(",") if email.strip()],
        limits=QuotaLimits(
            max_pages_anonymous=settings.max_pages_anonymous,
            max_pages_member=settings.max_pages_member,
        ),
    )
    # A client given by a test stands in for the model at both account levels.
    choices: tuple[ModelChoice, ...] = ("auto", "gemini", "claude")
    shared_gemini = cache(partial(build_gemini, settings))
    clients: dict[tuple[str, ModelChoice], LLMClient] = {
        (level, choice): llm
        or build_llm(
            settings,
            privileged=level == "privileged",
            choice=choice,
            gemini=shared_gemini,
        )
        for level in ("standard", "privileged")
        for choice in choices
    }

    def llm_for(user: User | None, model: ModelChoice = "auto") -> LLMClient:
        level = quotas.level(user)
        # No AI without a session, whatever was asked for.
        if level == "anonymous":
            return OffClient("signed_out")
        return clients[level, model]

    def ai_for(user: User | None, model: ModelChoice = "auto") -> str:
        if isinstance(llm_for(user, model), OffClient):
            return ""
        # A client given by a test is named like the model it stands in for.
        picked = settings.llm if model == "auto" else model
        if picked == "gemini" or quotas.level(user) != "privileged":
            return settings.gemini_model
        if picked == "claude":
            return settings.claude_model
        return f"{settings.gemini_model}+{settings.claude_model}"

    def level_of(user: User | None) -> AccessLevel | None:
        level = quotas.level(user)
        return None if level == "anonymous" else level

    line = AuditLine(
        jobs=JobManager(on_change=note_status),
        browser=browser,
        http=http,
        storage=storage,
        events=events,
        profile=load_profile(),
        max_pages=settings.max_pages_anonymous,
        max_page_text_chars=settings.max_page_text_chars,
        site_limit=site_limit or SiteRateLimit(storage),
        certificate_valid=certificate_valid or _no_handshake,
        perflab=perflab or build_perflab(settings),
        time_limit_seconds=audit_time_limit(
            settings.max_pages_anonymous,
            page_timeout=settings.page_timeout_seconds,
            cap=settings.member_audit_timeout_seconds,
        ),
        limits=partial(audit_limits, settings, quotas),
        llm_for=llm_for,
        ai_for=ai_for,
    )

    async def admit(user: User | None, host: str, ip: str) -> None:
        try:
            await quotas.start(user, host, ip=ip)
        except QuotaExceeded as error:
            raise HTTPException(status_code=429, detail=str(error)) from error
        except AuditFailed as error:  # the address of the account is not verified
            raise HTTPException(status_code=403, detail=str(error)) from error

    app = FastAPI(title="SiteScope", lifespan=lifespan)
    app.state.settings = settings
    app.state.events = events
    app.state.llm = clients["standard", "auto"]
    app.state.llm_for = llm_for
    # For the report endpoints: PDFs go through the same line as the audits.
    app.state.render_pdf = line.render_pdf
    reports = Reports(
        markdown=report_markdown.render,
        pdf=partial(report_pdf.render, print_pdf=line.render_pdf),
    )
    providers = build_providers(settings)
    add_auth(
        app,
        storage,
        mailer=build_mailer(settings),
        public_url=settings.public_url,
        providers=providers,
    )
    views = add_api(app, line, storage, events, admit, level_of, reports)
    add_events(app, events)

    async def start_from_form(choices: AuditChoices, request: Request) -> list[str]:
        # The endpoint's own start: the same checks, quota and ownership, and both
        # views as its two linked audits.
        started = await views.start(
            AuditStart(
                url=choices.url,
                categories=choices.categories,
                viewport=choices.viewport,
                model=choices.model,
            ),
            request,
            choices.pages,
        )
        return [started.id, *started.linked]

    def account_level(request: Request) -> AccessLevel | None:
        return level_of(current_user(request))

    def unfinished(audit_id: str) -> bool:
        status = line.status(audit_id)
        # Done without a stored result: the audit was deleted afterwards.
        return status is not None and status.status != "done"

    add_pages(
        app,
        storage.get_audit,
        account=AccountPages(sites_left=quotas.sites_left, providers=list(providers)),
        form=AuditForm(
            start=start_from_form,
            max_pages_anonymous=settings.max_pages_anonymous,
            max_pages_member=settings.max_pages_member,
            allow_private_hosts=settings.allow_private_hosts,
            account_level=account_level,
        ),
        unfinished=unfinished,
        views=views,
    )
    if settings.behind_proxy:
        app.add_middleware(proxied)  # last: outermost, before anything reads it
    return app
