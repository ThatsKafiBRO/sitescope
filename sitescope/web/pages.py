"""Server-rendered pages: a Jinja shell filled from an audit result."""

from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from sitescope.core.models import AuditResult

ResultLoader = Callable[[str], Awaitable[AuditResult | None]]

_HERE = Path(__file__).parent
_SAMPLE_RESULT = _HERE.parents[1] / "tests" / "fixtures" / "sample_audit_result.json"

_CATEGORY_NAMES = {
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
# The result keeps no reason per page; an unopened page is the only way a planned page is left out.
_SKIPPED_REASON = "Sayfa açılamadı; denetim dışında bırakıldı."


def _number(value: float) -> str:
    """Turkish decimal comma, one decimal at most, no trailing zero."""
    return f"{round(value, 1):g}".replace(".", ",")


_templates = Jinja2Templates(directory=_HERE / "templates")
_templates.env.filters["number"] = _number


def add_pages(app: FastAPI, load_result: ResultLoader) -> None:
    """Add the pages and their static files to the application."""
    app.mount("/static", StaticFiles(directory=_HERE / "static"), name="static")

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
            **extra,
        }
        return _templates.TemplateResponse(request, template, context)

    @app.get("/a/{audit_id}", response_class=HTMLResponse)
    async def result_page(request: Request, audit_id: str) -> HTMLResponse:
        result = await loaded(audit_id)
        chosen = result.request.categories
        partial = set(chosen) != set(_CATEGORY_NAMES)
        return render(
            request,
            "result.html",
            audit_id,
            result,
            page_scores={page.url: page for page in result.scorecard.pages},
            skipped_reason=_SKIPPED_REASON,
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
