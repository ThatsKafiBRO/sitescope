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

    @app.get("/a/{audit_id}", response_class=HTMLResponse)
    async def result_page(request: Request, audit_id: str) -> HTMLResponse:
        result = await load_result(audit_id)
        if result is None:
            raise HTTPException(status_code=404)
        return _templates.TemplateResponse(
            request,
            "result.html",
            {
                "result": result,
                "audit_id": audit_id,
                "page_scores": {page.url: page for page in result.scorecard.pages},
                "skipped_reason": _SKIPPED_REASON,
                "category_names": _CATEGORY_NAMES,
                "severity_names": _SEVERITY_NAMES,
            },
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
