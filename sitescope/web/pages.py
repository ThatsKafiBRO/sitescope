"""Server-rendered pages: a Jinja shell filled from an audit result."""

from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from sitescope.core.models import AuditResult, Category, Model
from sitescope.core.profile import TOTAL_WEIGHT
from sitescope.core.rules import registry
from sitescope.core.urlguard import Reason, check_address, normalize
from sitescope.ports.storage import AccessLevel, User
from sitescope.web.api import (
    MODEL_NOT_OPEN,
    STORED_DATA,
    ModelChoice,
    SiteHistory,
    Views,
    open_models,
)
from sitescope.web.auth import current_user

ResultLoader = Callable[[str], Awaitable[AuditResult | None]]


class AuditChoices(Model):
    """A checked audit form."""

    url: str
    categories: list[Category]
    viewport: Literal["mobile", "desktop", "both"]
    pages: int
    model: ModelChoice


def _anonymous(request: Request) -> AccessLevel | None:
    return None


@dataclass(frozen=True)
class AuditForm:
    """What the home page form needs; wired in the composition root."""

    # Returns the new audit's id, or the two ids of both views, mobile first; the
    # request tells who asks, for the quota. A refusal is an HTTPException.
    start: Callable[[AuditChoices, Request], Awaitable[list[str]]]
    max_pages_anonymous: int
    max_pages_member: int
    allow_private_hosts: bool = False
    # None is a visitor who has not signed in.
    account_level: Callable[[Request], AccessLevel | None] = _anonymous

    def page_limit(self, level: AccessLevel | None) -> int | None:
        if level is None:
            return self.max_pages_anonymous
        return self.max_pages_member if level == "standard" else None


class SitesLeft(Protocol):
    """New sites a standard member can still audit in the day and in the week."""

    @property
    def day(self) -> int: ...

    @property
    def week(self) -> int: ...


@dataclass(frozen=True)
class AccountPages:
    """What the account pages need; wired in the composition root."""

    # None for an account with access: it has no site limit.
    sites_left: Callable[[User], Awaitable[SitesLeft | None]]
    providers: Sequence[
        str
    ] = ()  # the sign-in providers that are wired: github, google


_HERE = Path(__file__).parent
_SAMPLE_RESULT = _HERE.parents[1] / "tests" / "fixtures" / "sample_audit_result.json"

_CATEGORY_NAMES: dict[Category, str] = {
    "A": "Erişilebilirlik",
    "B": "SEO",
    "C": "Performans",
    "D": "Güvenlik",
    "E": "İçerik",
}
_SEVERITY_NAMES = {
    "critical": "Kritik",
    "serious": "Ciddi",
    "moderate": "Orta",
    "minor": "Düşük",
}
_VIEWPORT_NAMES = {
    "mobile": "Mobil",
    "desktop": "Masaüstü",
    "both": "İkisi birden",
}
_STATUS_NAMES = {
    "queued": "Sırada",
    "running": "Sürüyor",
    "done": "Bitti",
    "failed": "Başarısız",
    "interrupted": "Yarıda kaldı",
}
_OVERALL = "Genel puan"
_MODEL_NAMES = {"auto": "Otomatik", "gemini": "Gemini", "claude": "Claude"}
_PROVIDER_NAMES = {"github": "GitHub", "google": "Google"}

_BAD_ADDRESS = "Adres geçersiz."
# Keyed by the messages of urlguard.normalize; an unknown one falls back to _BAD_ADDRESS.
_NORMALIZE_ERRORS = {
    "only http and https addresses are accepted": (
        "Yalnızca http ve https adresleri kabul edilir."
    ),
    "addresses with user information are not accepted": (
        "Kullanıcı adı ya da şifre içeren adresler kabul edilmez."
    ),
    "the host name has characters that are not accepted": (
        "Alan adında kabul edilmeyen karakterler var."
    ),
    "the address has no valid host name": "Adreste geçerli bir alan adı yok.",
}
_GUARD_ERRORS: dict[Reason, str] = {
    "scheme": "Yalnızca http ve https adresleri kabul edilir.",
    "port": "Yalnızca 80 ve 443 numaralı kapılardaki adresler denetlenebilir.",
    "empty_host": "Adreste geçerli bir alan adı yok.",
    "userinfo": "Kullanıcı adı ya da şifre içeren adresler kabul edilmez.",
    "invalid_host": "Adreste geçerli bir alan adı yok.",
    "ip_literal_host": "IP adresiyle yazılmış adresler denetlenemez; alan adını yazın.",
    "metadata": "Bulut yönetim adresi denetlenemez.",
    "embedded_ipv4": "Bu adres iç ağa işaret ediyor; denetlenemez.",
    "private_ip": "Bu adres iç ağa işaret ediyor; denetlenemez.",
    "invalid_ip": _BAD_ADDRESS,
}
# The form does not resolve names: a public stand-in leaves only the checks on how the
# address is written. The adapters check the resolved address on every request.
_PUBLIC_IP = "1.1.1.1"

# The name the fix plan is stored under in a result's AI outputs.
_FIX_PLAN = "fix_plan"
# For results stored before the reason was kept per page.
_SKIPPED_REASON = "Sayfa açılamadı; denetim dışında bırakıldı."


def _number(value: float) -> str:
    """Turkish decimal comma, one decimal at most, no trailing zero."""
    return f"{round(value, 1):g}".replace(".", ",")


# The pages load nothing from another site and carry no inline script or style.
_SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


class _Templates(Jinja2Templates):
    def TemplateResponse(self, *args: Any, **kwargs: Any) -> Any:
        response = super().TemplateResponse(*args, **kwargs)
        response.headers.update(_SECURITY_HEADERS)
        return response


# Presentation only, the score is not touched: the least share of the highest score
# for each wording. The total, the category bars and the page bars all read this.
_BANDS = (
    (0.8, "good", "✓ İyi"),
    (0.5, "fair", "◐ Geliştirilmeli"),
    (0.0, "poor", "✕ Zayıf"),
)


def _band(score: float, max_score: float) -> dict[str, object]:
    ratio = score / max_score if max_score else 0.0
    key, label = next((key, label) for least, key, label in _BANDS if ratio >= least)
    return {"key": key, "label": label, "ratio": ratio}


def _rule_names() -> dict[str, str]:
    registry.load_rules()
    return {rule.id: rule.title for rule in registry.select()}


_templates = _Templates(directory=_HERE / "templates")
_templates.env.filters["number"] = _number
_templates.env.globals["band"] = _band
_templates.env.globals["version"] = version("sitescope")


def _address_error(url: str, allow_private_hosts: bool) -> str | None:
    """Why the address cannot be audited, in Turkish; None when it can be tried."""
    try:
        parts = urlsplit(normalize(url).start_url)
    except ValueError as error:
        return _NORMALIZE_ERRORS.get(str(error), _BAD_ADDRESS)
    reason = check_address(
        parts.scheme,
        parts.hostname or "",
        parts.port or (443 if parts.scheme == "https" else 80),
        _PUBLIC_IP,
        allow_private_hosts=allow_private_hosts,
    )
    return _GUARD_ERRORS[reason] if reason else None


def _open_choices(
    level: AccessLevel | None,
) -> tuple[dict[str, str], dict[str, str]]:
    """The views and models the account may choose; both and the models need sign-in."""
    models: dict[str, str] = {key: _MODEL_NAMES[key] for key in open_models(level)}
    if level is None:
        return {k: v for k, v in _VIEWPORT_NAMES.items() if k != "both"}, models
    return _VIEWPORT_NAMES, models


def _add_form(app: FastAPI, form: AuditForm) -> None:
    app.state.audit_form = True  # the header links to the home page
    rule_count = len(_rule_names())

    def show(
        request: Request,
        values: dict[str, object] | None = None,
        errors: dict[str, str] | None = None,
        status_code: int = 422,
    ) -> HTMLResponse:
        level = form.account_level(request)
        limit = form.page_limit(level)
        viewports, models = _open_choices(level)
        defaults: dict[str, object] = {
            "url": "",
            "categories": list(_CATEGORY_NAMES),
            "viewport": "mobile",
            "pages": limit or form.max_pages_member,
            "model": "auto",
        }
        context = {
            "values": defaults | (values or {}),
            "errors": errors or {},
            "category_names": _CATEGORY_NAMES,
            "viewport_names": viewports,
            "model_names": models,
            "page_limit": limit,
            # The numbers the page tells about itself are read, not written in.
            "rule_count": rule_count,
            "total_weight": TOTAL_WEIGHT,
        }
        return _templates.TemplateResponse(
            request, "form.html", context, status_code=status_code if errors else 200
        )

    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request) -> HTMLResponse:
        return show(request)

    @app.post("/", response_class=HTMLResponse)
    async def submit(request: Request) -> Response:
        # A urlencoded form needs no upload parser; anything else reads as an empty form.
        fields = parse_qs((await request.body()).decode("utf-8", "replace"))
        level = form.account_level(request)
        limit = form.page_limit(level)
        viewports, models = _open_choices(level)
        values: dict[str, object] = {
            "url": fields.get("url", [""])[0].strip(),
            "categories": fields.get("categories", []),
            "viewport": fields.get("viewport", [""])[0],
            "pages": fields.get("pages", [""])[0].strip(),
            "model": fields.get("model", ["auto"])[0],
        }
        errors: dict[str, str] = {}

        address_error = _address_error(str(values["url"]), form.allow_private_hosts)
        if address_error:
            errors["url"] = address_error
        categories = fields.get("categories", [])
        if not categories:
            errors["categories"] = "En az bir kategori seçin."
        elif not set(categories) <= set(_CATEGORY_NAMES):
            errors["categories"] = "Geçersiz kategori seçimi."
        if values["viewport"] not in _VIEWPORT_NAMES:
            errors["viewport"] = "Geçersiz görünüm seçimi."
        elif values["viewport"] not in viewports:
            errors["viewport"] = "İki görünüm birden için giriş yapmalısınız."
        try:
            pages = int(str(values["pages"]))
        except ValueError:
            pages = 0
        if pages < 1:
            errors["pages"] = "Sayfa sayısı en az 1 olmalı."
        elif limit is not None and pages > limit:
            who = "Giriş yapmadan" if level is None else "Standart üyede"
            errors["pages"] = f"{who} en fazla {limit} sayfa denetlenebilir."
        if values["model"] != "auto" and values["model"] not in models:
            errors["model"] = MODEL_NOT_OPEN

        if errors:
            return show(request, values, errors)
        choices = AuditChoices.model_validate({**values, "pages": pages})
        try:
            ids = await form.start(choices, request)
        except HTTPException as error:
            # A refused start (quota, unverified address) is read on the form page.
            return show(request, values, {"form": str(error.detail)}, error.status_code)
        pair = f"?linked={ids[1]}" if len(ids) > 1 else ""
        return RedirectResponse(f"/a/{ids[0]}{pair}", status_code=303)


def _charts(history: SiteHistory) -> list[dict[str, object]]:
    """One chart for the overall score and one per audited category, each with a
    line per audited view; the page draws them and lists them from this."""
    lines = [(_OVERALL, [(v.viewport, v.overall) for v in history.views])]
    for category, name in _CATEGORY_NAMES.items():
        lines.append(
            (
                name,
                [(v.viewport, v.categories.get(category, [])) for v in history.views],
            )
        )
    return [
        {
            "title": title,
            "series": [
                {
                    "viewport": viewport,
                    "label": _VIEWPORT_NAMES[viewport],
                    "points": [point.model_dump() for point in points],
                }
                for viewport, points in series
                if points
            ],
        }
        for title, series in lines
        if any(points for _, points in series)
    ]


def _add_views(app: FastAPI, views: Views) -> None:
    @app.get("/sites/{host}", response_class=HTMLResponse)
    async def trend_page(request: Request, host: str) -> HTMLResponse:
        history = await views.history(host, request)
        charts = _charts(history)
        # A line needs two audits of one view; with fewer the page shows no chart.
        drawable = any(
            len(v.overall) > 1 or any(len(p) > 1 for p in v.categories.values())
            for v in history.views
        )
        context = {"host": history.host, "charts": charts, "drawable": drawable}
        return _templates.TemplateResponse(request, "trend.html", context)

    @app.get("/batches/{batch_id}", response_class=HTMLResponse)
    async def batch_page(request: Request, batch_id: str) -> HTMLResponse:
        batch = await views.batch(batch_id, request)
        context = {
            "batch": batch,
            # Every site of a batch has the same scope; a finished row shows it.
            "scope": next((r.categories for r in batch.rows if r.categories), ()),
            "active": any(r.status in ("queued", "running") for r in batch.rows),
            "category_names": _CATEGORY_NAMES,
            "status_names": _STATUS_NAMES,
        }
        return _templates.TemplateResponse(request, "batch.html", context)


def _add_account(app: FastAPI, account: AccountPages) -> None:
    """The pages in front of the account endpoints, which do the work and word the
    answers: none of them tells whether an address has an account."""
    app.state.account_pages = True  # the header links to them
    providers = {name: _PROVIDER_NAMES[name] for name in account.providers}

    def add(path: str, template: str) -> None:
        async def show(request: Request) -> HTMLResponse:
            context = {"providers": providers}
            return _templates.TemplateResponse(request, template, context)

        app.add_api_route(path, show, methods=["GET"], response_class=HTMLResponse)

    add("/register", "register.html")
    add("/login", "login.html")
    # The mailed links open these two; the token after their "#" stays in the browser.
    add("/auth/verify", "verify.html")
    add("/auth/reset", "reset.html")

    @app.get("/account", response_class=HTMLResponse)
    async def account_page(request: Request) -> Response:
        user = current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        context = {"user": user, "sites_left": await account.sites_left(user)}
        return _templates.TemplateResponse(request, "account.html", context)


def add_pages(
    app: FastAPI,
    load_result: ResultLoader,
    form: AuditForm | None = None,
    account: AccountPages | None = None,
    unfinished: Callable[[str], bool] | None = None,
    views: Views | None = None,
) -> None:
    """Add the pages and their static files; the home page form, the account pages
    and the trend and comparison pages when they are given. ``unfinished`` tells
    whether an audit without a result is in line, running or stopped: its page then
    shows the live progress."""
    app.mount("/static", StaticFiles(directory=_HERE / "static"), name="static")
    if form is not None:
        _add_form(app, form)
    if account is not None:
        _add_account(app, account)
    if views is not None:
        _add_views(app, views)

    @app.get("/privacy", response_class=HTMLResponse)
    async def privacy_page(request: Request) -> HTMLResponse:
        return _templates.TemplateResponse(
            request, "privacy.html", {"stored_data": STORED_DATA}
        )

    rule_names = _rule_names()

    async def loaded(audit_id: str) -> AuditResult:
        result = await load_result(audit_id)
        if result is None:
            raise HTTPException(status_code=404)
        return result

    def render(
        request: Request,
        template: str,
        audit_id: str,
        result: AuditResult,
        **extra: object,
    ) -> HTMLResponse:
        context = {
            "result": result,
            "audit_id": audit_id,
            "category_names": _CATEGORY_NAMES,
            "severity_names": _SEVERITY_NAMES,
            "rule_names": rule_names,
            **extra,
        }
        return _templates.TemplateResponse(request, template, context)

    def known(audit_id: str, result: AuditResult | None) -> bool:
        return result is not None or (unfinished is not None and unfinished(audit_id))

    @app.get("/a/{audit_id}", response_class=HTMLResponse)
    async def result_page(
        request: Request, audit_id: str, linked: str | None = None
    ) -> HTMLResponse:
        result = await load_result(audit_id)
        if linked is not None:
            # The two audits of both views, side by side while they run and after.
            # shortcut: the titles follow the order the form starts them in, mobile
            # first; read each audit's view once an unfinished audit can tell it.
            if not known(audit_id, result) or not known(
                linked, await load_result(linked)
            ):
                raise HTTPException(status_code=404)
            audits = [
                {"id": audit_id, "title": _VIEWPORT_NAMES["mobile"]},
                {"id": linked, "title": _VIEWPORT_NAMES["desktop"]},
            ]
            return _templates.TemplateResponse(
                request, "progress.html", {"audits": audits}
            )
        if result is None:
            if not known(audit_id, result):
                raise HTTPException(status_code=404)
            audits = [{"id": audit_id, "title": "Denetim"}]
            return _templates.TemplateResponse(
                request, "progress.html", {"audits": audits}
            )
        chosen = result.request.categories
        partial = set(chosen) != set(_CATEGORY_NAMES)
        rules = result.scorecard.rules
        lost = [r for r in rules if r.status == "scored" and r.weight > r.score]
        return render(
            request,
            "result.html",
            audit_id,
            result,
            page_scores={page.url: page for page in result.scorecard.pages},
            skipped_reason=_SKIPPED_REASON,
            plan=result.ai_outputs.get(_FIX_PLAN),
            # What fixing a whole rule wins back; the plan is ordered by it.
            gains={r.rule_id: r.weight - r.score for r in rules},
            # The three scored rules that lost the most points, from the same numbers.
            top_fixes=sorted(lost, key=lambda r: r.score - r.weight)[:3],
            viewport=_VIEWPORT_NAMES[result.request.viewport],
            category_findings=Counter(f.rule_id[0] for f in result.findings),
            page_findings=Counter(f.page_url for f in result.findings),
            # A partial audit names its scope instead of showing a site total.
            scope=", ".join(_CATEGORY_NAMES[c] for c in chosen) if partial else None,
        )

    @app.get("/a/{audit_id}/categories/{category}", response_class=HTMLResponse)
    async def category_page(
        request: Request, audit_id: str, category: str
    ) -> HTMLResponse:
        result = await loaded(audit_id)
        card = result.scorecard
        score = next((c for c in card.categories if c.category == category), None)
        if score is None:
            raise HTTPException(status_code=404)
        return render(
            request,
            "category.html",
            audit_id,
            result,
            category=score,
            rules=[r for r in card.rules if r.rule_id[0] == category],
            findings=result.findings,
            explanations=result.explanations,
        )

    @app.get("/a/{audit_id}/pages/{number}", response_class=HTMLResponse)
    async def page_page(request: Request, audit_id: str, number: int) -> HTMLResponse:
        """number is the page's 1-based place in the crawl plan."""
        result = await loaded(audit_id)
        planned = result.plan.pages
        url = planned[number - 1] if 1 <= number <= len(planned) else None
        page = next((p for p in result.scorecard.pages if p.url == url), None)
        if page is None:  # outside the plan, or planned but never audited
            raise HTTPException(status_code=404)
        return render(
            request,
            "page.html",
            audit_id,
            result,
            page=page,
            rules=result.scorecard.rules,
            findings=[f for f in result.findings if f.page_url == url],
            explanations=[e for e in result.explanations if e.page_url == url],
        )


def dev_app() -> FastAPI:
    """Development only: every /a/{id} shows the sample result of the repository.

    uv run uvicorn sitescope.web.pages:dev_app --factory --reload
    """
    sample = AuditResult.model_validate_json(_SAMPLE_RESULT.read_text(encoding="utf-8"))

    async def load_sample(audit_id: str) -> AuditResult | None:
        return sample

    app = FastAPI(title="SiteScope (sample result)")
    add_pages(app, load_sample)
    return app
