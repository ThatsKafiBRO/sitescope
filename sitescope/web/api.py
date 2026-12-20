"""JSON endpoints: start an audit, read its status and result, one page, delete, health.

Who may read or delete an audit is not checked yet; the unguessable id is the only key.
"""

from typing import Literal, Protocol

from fastapi import FastAPI, HTTPException, Response

from sitescope.core.models import AuditRequest, AuditResult, Finding, Model
from sitescope.core.urlguard import normalize
from sitescope.ports.storage import Storage
from sitescope.web.events import AuditEvents

_ACTIVE = ("queued", "running")


class AuditStatus(Model):
    status: Literal["queued", "running", "done", "failed", "interrupted"]
    position: int | None = None  # 0 while running, 1 for the next in line
    error: str | None = None  # the explanation shown to the user


class AuditView(AuditStatus):
    id: str
    result: AuditResult | None = None


class PageView(Model):
    url: str
    score: float
    max_score: float
    findings: list[Finding]


class Audits(Protocol):
    """What the endpoints need from the audit line; wired in the composition root."""

    async def start(self, request: AuditRequest) -> str:
        """Put the audit in line and return its new, unguessable id."""
        ...

    def status(self, audit_id: str) -> AuditStatus | None:
        """Where the audit stands; None when this process never ran it."""
        ...


def add_api(
    app: FastAPI, audits: Audits, storage: Storage, events: AuditEvents
) -> None:
    """Add the JSON endpoints to the application."""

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

    @app.post("/api/audits", status_code=202)
    async def start_audit(request: AuditRequest) -> AuditView:
        try:
            normalize(request.url)
        except ValueError as error:
            raise HTTPException(status_code=422, detail="Adres geçersiz.") from error
        return await view(await audits.start(request))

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

    @app.delete("/api/audits/{audit_id}", status_code=204)
    async def delete_audit(audit_id: str) -> Response:
        if (await view(audit_id)).status in _ACTIVE:
            # The line has no way to stop an audit; it can be deleted once it ends.
            raise HTTPException(status_code=409, detail="Denetim henüz bitmedi.")
        await storage.delete_audit(audit_id)
        events.forget(audit_id)
        return Response(status_code=204)
