"""JSON endpoints: start an audit, read its status and result, one page, its
report, delete, a site's trend, several sites in one batch, delete the account,
health.

A result is open to whoever has its unguessable id. Deleting an audit and reading
a site's history are for the account that started the audits; everyone else gets
the 404 of an audit that does not exist, so the answer tells nothing.
"""

import csv
import io
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from typing import Literal, Protocol, get_args

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import Field

from sitescope.core.models import (
    AuditRequest,
    AuditResult,
    Category,
    CategoryScore,
    Finding,
    Model,
    ScoreCard,
    Viewport,
)
from sitescope.core.scoring import TrendChange, compare_scorecards
from sitescope.core.urlguard import normalize
from sitescope.ports.storage import AccessLevel, Storage, User
from sitescope.web.auth import SESSION_COOKIE, current_user
from sitescope.web.events import AuditEvents

logger = logging.getLogger(__name__)

_ACTIVE = ("queued", "running")
_NOT_FINISHED = "Denetim henüz bitmedi."
_SIGN_IN = "Önce giriş yapın."
_BOTH_NEEDS_SIGN_IN = "İki görünüm birden için giriş yapmalısınız."
_MODEL_NEEDS_SIGN_IN = "Model seçimi için giriş yapmalısınız."
MODEL_NOT_OPEN = "Bu model seçeneği hesabınıza açık değil."
_NO_REPORT = "Rapor şu anda üretilemiyor."
_BAD_ADDRESS = "Adres geçersiz."
_BATCH_NEEDS_ACCESS = "Çoklu site karşılaştırması hesabınıza açık değil."
_NO_REASON = "Denetim tamamlanamadı."
_NO_RESULT = "Sonuç bulunamadı."
# Pages of one site in a batch; the architecture document's limit for several sites.
# shortcut: a constant here, not a setting; move it to the settings with the other
# page limits if it ever has to differ between installations.
BATCH_MAX_PAGES = 10
_STATUS_TR = {
    "queued": "sırada",
    "running": "sürüyor",
    "done": "bitti",
    "failed": "başarısız",
    "interrupted": "yarıda kaldı",
}
# A spreadsheet runs a cell that starts with one of these as a formula.
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
_CATEGORIES: tuple[Category, ...] = get_args(Category)
_VIEWPORTS: tuple[Viewport, ...] = get_args(Viewport)
_USAGE = "usage"  # the AI usage summary in AuditResult.ai_outputs
_AI_CATEGORY: Category = "E"  # the only category a model scores

ModelChoice = Literal["auto", "gemini", "claude"]


def open_models(level: AccessLevel | None) -> tuple[ModelChoice, ...]:
    """The models an account may choose (None: a visitor, who has no AI). Claude is
    paid, so only an account with access is offered it. The form shows these and
    the server checks against them: a request can be written by hand."""
    if level is None:
        return ()
    return ("auto", "gemini", "claude") if level == "privileged" else ("auto", "gemini")


def _signed_in_level(user: User | None) -> AccessLevel | None:
    return "standard" if user else None


# What is kept for an account; the privacy page lists these.
STORED_DATA = (
    "e-posta adresi",
    "görünen ad",
    "şifre özeti",
    "oturumlar",
    "denetlenen site adları",
    "denetim sonuçları: puanlar, bulgular ve kısa kod parçaları",
)


class AuditStatus(Model):
    status: Literal["queued", "running", "done", "failed", "interrupted"]
    position: int | None = None  # 0 while running, 1 for the next in line
    error: str | None = None  # the explanation shown to the user


class AuditView(AuditStatus):
    id: str
    result: AuditResult | None = None
    # Only in the answer that starts both views: the desktop audit of the pair.
    linked: tuple[str, ...] = ()


class AuditStart(Model):
    url: str
    categories: list[Category]
    viewport: Literal["mobile", "desktop", "both"]
    model: ModelChoice = "auto"


class BatchStart(Model):
    urls: list[str] = Field(min_length=1)
    categories: list[Category]
    viewport: Viewport


class BatchRow(AuditStatus):
    """One site of a batch; a site that failed keeps its row, with the reason."""

    host: str
    audit_id: str
    score: float | None = None  # the scores come with the finished audit
    max_score: float | None = None
    categories: tuple[CategoryScore, ...] = ()


class BatchView(Model):
    id: str
    rows: list[BatchRow]


def _cell(value: str) -> str:
    """The text as a CSV cell no spreadsheet takes for a formula."""
    return "'" + value if value.startswith(_FORMULA_STARTS) else value


def _batch_csv(rows: list[BatchRow]) -> str:
    # Every site of a batch has the same scope; a finished row shows it.
    scope = next((r.categories for r in rows if r.categories), ())
    header = ["site", "durum", "puan", "en yüksek puan"]
    for part in scope:
        header += [part.category, f"{part.category} en yüksek"]
    out = io.StringIO()
    table = csv.writer(out, lineterminator="\n")
    table.writerow([*header, "hata"])
    for row in rows:
        scores: list[float | str] = []
        for part in row.categories:
            scores += [part.score, part.max_score]
        table.writerow(
            [
                _cell(row.host),
                _STATUS_TR[row.status],
                "" if row.score is None else row.score,
                "" if row.max_score is None else row.max_score,
                *(scores or [""] * 2 * len(scope)),
                _cell(row.error or ""),
            ]
        )
    return out.getvalue()


class PageView(Model):
    url: str
    score: float
    max_score: float
    findings: list[Finding]


class TrendPoint(Model):
    """One audit in a series; the series are oldest first."""

    id: str
    score: float
    max_score: float
    # The models that scored the AI rules; empty where no model had a part.
    models: tuple[str, ...] = ()
    # Other models than in the series' last AI-scored audit: compare with care.
    model_changed: bool = False


class TrendStep(TrendChange):
    """From one full audit to the next one: did the score move, and which rules."""

    before: str
    after: str


class ViewTrend(Model):
    viewport: Viewport
    # Full audits only: a partial audit's total is not the site's score.
    overall: list[TrendPoint]
    changes: list[TrendStep]  # one per pair of consecutive points of overall
    categories: dict[Category, list[TrendPoint]]  # only the audited ones


class SiteHistory(Model):
    host: str
    views: list[ViewTrend]  # only the audited ones, mobile first


def _models(result: AuditResult) -> list[str]:
    usage = result.ai_outputs.get(_USAGE)
    models = usage.get("models") if isinstance(usage, dict) else None
    return [str(m) for m in models] if isinstance(models, list) else []


def _add(
    series: list[TrendPoint],
    audit_id: str,
    score: float,
    max_score: float,
    models: list[str],
) -> None:
    last = next((p.models for p in reversed(series) if p.models), models)
    series.append(
        TrendPoint(
            id=audit_id,
            score=score,
            max_score=max_score,
            models=tuple(models),
            model_changed=bool(models) and sorted(models) != sorted(last),
        )
    )


def _trend(viewport: Viewport, audits: list[tuple[str, AuditResult]]) -> ViewTrend:
    """The series of one view from its audits, oldest first."""
    overall: list[TrendPoint] = []
    changes: list[TrendStep] = []
    last_full: tuple[str, ScoreCard] | None = None
    by_category: dict[Category, list[TrendPoint]] = {}
    for audit_id, result in audits:
        card, models = result.scorecard, _models(result)
        if set(result.request.categories) == set(_CATEGORIES):
            _add(overall, audit_id, card.score, card.max_score, models)
            if last_full:
                changes.append(
                    TrendStep(
                        before=last_full[0],
                        after=audit_id,
                        **compare_scorecards(last_full[1], card).model_dump(),
                    )
                )
            last_full = (audit_id, card)
        for part in card.categories:
            _add(
                by_category.setdefault(part.category, []),
                audit_id,
                part.score,
                part.max_score,
                models if part.category == _AI_CATEGORY else [],
            )
    return ViewTrend(
        viewport=viewport,
        overall=overall,
        changes=changes,
        categories={c: by_category[c] for c in _CATEGORIES if c in by_category},
    )


class Audits(Protocol):
    """What the endpoints need from the audit line; wired in the composition root."""

    async def start(
        self,
        request: AuditRequest,
        user_id: str | None = None,
        max_pages: int | None = None,
        *,
        model: ModelChoice = "auto",
    ) -> str:
        """Put the audit in line for the account (None: a visitor); return its new,
        unguessable id. ``max_pages`` is the page count asked for; the account's
        own limit still holds."""
        ...

    async def start_both(
        self,
        url: str,
        categories: list[Category],
        user_id: str | None = None,
        max_pages: int | None = None,
        *,
        model: ModelChoice = "auto",
    ) -> list[str]:
        """Put the two linked audits of both views in line; their ids, mobile first.
        ``max_pages`` as in start, for each of the two."""
        ...

    def status(self, audit_id: str) -> AuditStatus | None:
        """Where the audit stands; None when this process never ran it."""
        ...


# Counts an audit that is about to start for the account (None: a visitor), the
# site's host and the client's address; raises the refusal when the quota is used up.
Admit = Callable[[User | None, str, str], Awaitable[None]]


@dataclass(frozen=True)
class Reports:
    """The report writers; wired in the composition root."""

    markdown: Callable[[AuditResult], str]
    pdf: Callable[[AuditResult], Awaitable[bytes]]  # printed by the browser


@dataclass(frozen=True)
class Views:
    """What the pages show of the endpoints' answers: the same data behind the same
    checks, so a page tells no more than its endpoint (404 for anyone else)."""

    history: Callable[[str, Request], Awaitable[SiteHistory]]  # by host
    batch: Callable[[str, Request], Awaitable[BatchView]]  # by batch id
    # What the endpoint does for a request, and the page count the form asks for.
    start: Callable[[AuditStart, Request, int | None], Awaitable[AuditView]]


def add_api(
    app: FastAPI,
    audits: Audits,
    storage: Storage,
    events: AuditEvents,
    admit: Admit | None = None,
    account_level: Callable[[User | None], AccessLevel | None] = _signed_in_level,
    reports: Reports | None = None,
) -> Views:
    """Add the JSON endpoints to the application. ``account_level`` tells which
    models an account may choose; without it nobody is offered Claude. The report
    endpoints are added when ``reports`` is given. Returns what the pages reuse."""
    # Audit id -> the account that started it in this process; None for a visitor.
    # An account's stored audits are read from the storage, so they stay its own
    # after a restart; this covers the audits that are not stored yet.
    # shortcut: after a restart a visitor's audit can no longer be deleted with
    # its id; ask the storage for an audit's owner if that is ever needed.
    owners: dict[str, str | None] = {}
    # Accounts being deleted: a request that was already let in starts no audit.
    closed: set[str] = set()
    # Batch id -> its account and its sites as (host, audit id), in the asked order.
    # shortcut: kept in this process, so a restart forgets the batches (their
    # audits stay); keep them in the storage once its port can hold a batch.
    batches: dict[str, tuple[str, list[tuple[str, str]]]] = {}

    def active(audit_id: str) -> bool:
        status = audits.status(audit_id)
        return status is not None and status.status in _ACTIVE

    async def audits_of(user: User) -> list[str]:
        """Every audit of the account: the stored ones, then those still in line."""
        stored = await storage.audits_of(user.id)
        waiting = [a for a, o in owners.items() if o == user.id and a not in stored]
        return stored + waiting

    async def remove(audit_id: str) -> None:
        await storage.delete_audit(audit_id)
        events.forget(audit_id)
        owners.pop(audit_id, None)

    async def view(audit_id: str) -> AuditView:
        result = await storage.get_audit(audit_id)
        if result is not None:
            return AuditView(id=audit_id, status="done", result=result)
        status = audits.status(audit_id)
        # Done without a stored result: the audit was deleted afterwards.
        if status is None or status.status == "done":
            raise HTTPException(status_code=404)
        return AuditView(id=audit_id, **status.model_dump())

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    async def start(
        request: AuditStart, http: Request, max_pages: int | None = None
    ) -> AuditView:
        """Start what the request asks for; the endpoint and the home page form
        share it. ``max_pages`` is the page count the form asked for."""
        try:
            site = normalize(request.url)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=_BAD_ADDRESS) from error
        user = current_user(http)
        if user is not None and user.id in closed:
            raise HTTPException(status_code=401, detail=_SIGN_IN)
        if request.viewport == "both" and user is None:
            raise HTTPException(status_code=401, detail=_BOTH_NEEDS_SIGN_IN)
        # Before the quota: a refused choice counts no audit.
        chosen = request.model
        if chosen != "auto" and chosen not in open_models(account_level(user)):
            if user is None:
                raise HTTPException(status_code=401, detail=_MODEL_NEEDS_SIGN_IN)
            raise HTTPException(status_code=403, detail=MODEL_NOT_OPEN)
        # The line's own defaults are not named, so a line without them still fits.
        pages = () if max_pages is None else (max_pages,)
        if admit is not None:
            # Not the forwarded headers: a client can write them itself.
            address = http.client.host if http.client else "unknown"
            # Once for both views: the pair counts as one audit.
            await admit(user, site.host, address)
        owner = user.id if user else None
        if request.viewport == "both":
            both = (
                audits.start_both
                if chosen == "auto"
                else partial(audits.start_both, model=chosen)
            )
            ids = await both(request.url, request.categories, owner, *pages)
        else:
            single = AuditRequest(
                url=request.url,
                categories=request.categories,
                viewport=request.viewport,
            )
            one = (
                audits.start
                if chosen == "auto"
                else partial(audits.start, model=chosen)
            )
            ids = [await one(single, owner, *pages)]
        owners.update(dict.fromkeys(ids, owner))
        started = await view(ids[0])
        return started.model_copy(update={"linked": tuple(ids[1:])})

    @app.post("/api/audits", status_code=202)
    async def start_audit(request: AuditStart, http: Request) -> AuditView:
        return await start(request, http)

    @app.get("/api/audits/{audit_id}")
    async def get_audit(audit_id: str) -> AuditView:
        return await view(audit_id)

    @app.get("/api/audits/{audit_id}/pages/{number}")
    async def get_page(audit_id: str, number: int) -> PageView:
        """number is the page's 1-based place in the crawl plan."""
        result = (await view(audit_id)).result
        if result is None:  # not finished
            raise HTTPException(status_code=404)
        planned = result.plan.pages
        url = planned[number - 1] if 1 <= number <= len(planned) else None
        page = next((p for p in result.scorecard.pages if p.url == url), None)
        if page is None:  # outside the plan, or planned but never audited
            raise HTTPException(status_code=404)
        return PageView(
            url=page.url,
            score=page.score,
            max_score=page.max_score,
            findings=[f for f in result.findings if f.page_url == url],
        )

    async def finished(audit_id: str) -> AuditResult:
        result = (await view(audit_id)).result
        if result is None:  # not finished
            raise HTTPException(status_code=404)
        return result

    if reports is not None:
        writers = reports
        app.state.report_links = True  # the result page links to the two reports

        @app.get("/api/audits/{audit_id}/report.md")
        async def report_markdown(audit_id: str) -> Response:
            return Response(
                writers.markdown(await finished(audit_id)),
                media_type="text/markdown; charset=utf-8",
                headers={
                    "Content-Disposition": 'attachment; filename="sitescope-rapor.md"'
                },
            )

        # shortcut: every request prints anew and takes a turn in the audits' line;
        # keep the printed report or limit the requests if that line gets crowded.
        @app.get("/api/audits/{audit_id}/report.pdf")
        async def report_pdf(audit_id: str) -> Response:
            result = await finished(audit_id)
            try:
                document = await writers.pdf(result)
            except Exception as error:  # whatever stopped the browser
                logger.error("the report was not printed: %s", type(error).__name__)
                raise HTTPException(status_code=503, detail=_NO_REPORT) from error
            return Response(
                document,
                media_type="application/pdf",
                headers={
                    "Content-Disposition": 'attachment; filename="sitescope-rapor.pdf"'
                },
            )

    @app.delete("/api/audits/{audit_id}", status_code=204)
    async def delete_audit(audit_id: str, request: Request) -> Response:
        user = current_user(request)
        # A visitor's audit has no owner: its id is the only key, as for reading.
        mine = user is not None and audit_id in await audits_of(user)
        # A missing entry: started before this process, by an account or no one.
        if not mine and owners.get(audit_id, "") is not None:
            # Not 403: that would confirm the audit exists.
            raise HTTPException(status_code=404)
        if (await view(audit_id)).status in _ACTIVE:
            # The line has no way to stop an audit; it can be deleted once it ends.
            raise HTTPException(status_code=409, detail=_NOT_FINISHED)
        await remove(audit_id)
        return Response(status_code=204)

    @app.get("/api/sites/{host}/history")
    async def site_history(host: str, request: Request) -> SiteHistory:
        """The trend of the caller's finished audits of the site, a view at a time."""
        user = current_user(request)
        try:
            site = normalize(f"https://{host}/").host
        except ValueError:
            raise HTTPException(status_code=404) from None
        mine: list[tuple[str, AuditResult]] = []
        for audit_id in await storage.audits_of(user.id) if user else []:
            result = await storage.get_audit(audit_id)
            if result is not None and result.site.host == site:
                mine.append((audit_id, result))
        if not mine:  # also when others audited the site: that is not told
            raise HTTPException(status_code=404)
        views = [
            _trend(v, [a for a in mine if a[1].request.viewport == v])
            for v in _VIEWPORTS
        ]
        return SiteHistory(
            host=site, views=[v for v in views if v.overall or v.categories]
        )

    async def batch_row(host: str, audit_id: str) -> BatchRow:
        result = await storage.get_audit(audit_id)
        if result is not None:
            card = result.scorecard
            return BatchRow(
                host=host,
                audit_id=audit_id,
                status="done",
                score=card.score,
                max_score=card.max_score,
                categories=tuple(card.categories),
            )
        status = audits.status(audit_id)
        if status is None or status.status == "done":  # deleted afterwards
            return BatchRow(
                host=host, audit_id=audit_id, status="failed", error=_NO_RESULT
            )
        if status.status in _ACTIVE:
            return BatchRow(host=host, audit_id=audit_id, **status.model_dump())
        # A stopped audit always tells why, so no row is empty without a reason.
        return BatchRow(
            host=host,
            audit_id=audit_id,
            status=status.status,
            error=status.error or _NO_REASON,
        )

    async def batch_view(batch_id: str, request: Request) -> BatchView:
        """The caller's own batch; anything else is the 404 of no batch at all."""
        user = current_user(request)
        owner, sites = batches.get(batch_id, ("", []))
        if user is None or user.id != owner:
            raise HTTPException(status_code=404)
        return BatchView(id=batch_id, rows=[await batch_row(*site) for site in sites])

    @app.post("/api/batches", status_code=202)
    async def start_batch(request: BatchStart, http: Request) -> BatchView:
        user = current_user(http)
        if user is None or user.id in closed:
            raise HTTPException(status_code=401, detail=_SIGN_IN)
        if account_level(user) != "privileged":
            raise HTTPException(status_code=403, detail=_BATCH_NEEDS_ACCESS)
        try:
            hosts = [normalize(url).host for url in request.urls]
        except ValueError as error:
            raise HTTPException(status_code=422, detail=_BAD_ADDRESS) from error
        if admit is not None:
            address = http.client.host if http.client else "unknown"
            for host in hosts:  # all before the first start: a refusal starts none
                await admit(user, host, address)
        sites: list[tuple[str, str]] = []
        for url, host in zip(request.urls, hosts, strict=True):
            single = AuditRequest(
                url=url, categories=request.categories, viewport=request.viewport
            )
            audit_id = await audits.start(single, user.id, BATCH_MAX_PAGES)
            owners[audit_id] = user.id
            sites.append((host, audit_id))
        batch_id = str(uuid.uuid4())
        batches[batch_id] = (user.id, sites)
        return await batch_view(batch_id, http)

    @app.get("/api/batches/{batch_id}")
    async def get_batch(batch_id: str, request: Request) -> BatchView:
        return await batch_view(batch_id, request)

    @app.get("/api/batches/{batch_id}/export.csv")
    async def export_batch(batch_id: str, request: Request) -> Response:
        rows = (await batch_view(batch_id, request)).rows
        name = "sitescope-karsilastirma.csv"
        return Response(
            # With the byte order mark a spreadsheet reads the Turkish letters right.
            _batch_csv(rows).encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.delete("/api/account", status_code=204)
    async def delete_account(request: Request) -> Response:
        user = current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail=_SIGN_IN)
        if any(active(a) for a, owner in owners.items() if owner == user.id):
            # A running audit would be stored after its account is gone.
            raise HTTPException(status_code=409, detail=_NOT_FINISHED)
        closed.add(user.id)  # before the first await
        for audit_id in await audits_of(user):
            await remove(audit_id)
        for batch_id in [b for b, (owner, _) in batches.items() if owner == user.id]:
            del batches[batch_id]
        # shortcut: the storage port cannot delete a user, so the row stays with
        # nothing personal in it, and the site names counted for the quota stay
        # under its id; delete both once the port can. The changed hash ends
        # every session of the account and matches no password.
        await storage.save_user(
            User(
                id=user.id,
                email=f"deleted-{user.id}@sitescope.invalid",
                display_name="",
                password_hash="deleted",
            )
        )
        session_id = request.cookies.get(SESSION_COOKIE)
        if session_id:
            await storage.delete_session(session_id)
        response = Response(status_code=204)
        response.delete_cookie(
            SESSION_COOKIE, httponly=True, secure=True, samesite="lax"
        )
        return response

    return Views(history=site_history, batch=batch_view, start=start)
