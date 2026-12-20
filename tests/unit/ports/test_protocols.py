"""Each port is satisfied by a plain fake, checked at runtime without mypy."""

from datetime import datetime

import pytest

from sitescope.core.models import (
    AuditRequest,
    AuditResult,
    PageSnapshot,
    PerfMetrics,
    Viewport,
)
from sitescope.core.rules.base import Need
from sitescope.ports.browser import Browser, BrowserSession
from sitescope.ports.http import Http, HttpText
from sitescope.ports.mailer import Mailer
from sitescope.ports.perflab import PerfLab
from sitescope.ports.storage import Session, Storage, User


class FakeBrowser:
    async def open_context(
        self, viewport: Viewport = "mobile", collect: frozenset[Need] | None = None
    ) -> BrowserSession:
        return object()

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        return PageSnapshot(
            url=url, final_url=url, status=200, redirect_chain=[], headers={}, html=""
        )

    async def close_context(self, session: BrowserSession) -> None:
        return None

    async def render_pdf(self, html: str) -> bytes:
        return b""


class FakeHttp:
    async def get_text(self, url: str, max_bytes: int) -> HttpText | None:
        return None

    async def probe(self, urls: list[str]) -> dict[str, int]:
        return {}


class FakePerfLab:
    async def measure(
        self, urls: list[str], viewport: Viewport
    ) -> dict[str, PerfMetrics]:
        return {}


class FakeStorage:
    async def save_user(self, user: User) -> None:
        return None

    async def get_user(self, user_id: str) -> User | None:
        return None

    async def get_user_by_email(self, email: str) -> User | None:
        return None

    async def save_session(self, session: Session) -> None:
        return None

    async def get_session(self, session_id: str) -> Session | None:
        return None

    async def delete_session(self, session_id: str) -> None:
        return None

    async def save_audit(
        self, audit_id: str, user_id: str | None, result: AuditResult
    ) -> None:
        return None

    async def get_audit(self, audit_id: str) -> AuditResult | None:
        return None

    async def delete_audit(self, audit_id: str) -> None:
        return None

    async def begin_audit(
        self, audit_id: str, user_id: str | None, request: AuditRequest
    ) -> None:
        return None

    async def set_audit_status(self, audit_id: str, status: str) -> None:
        return None

    async def unfinished_audits(self) -> list[str]:
        return []

    async def audits_of(self, user_id: str) -> list[str]:
        return []

    async def record_site(self, user_id: str, host: str, at: datetime) -> None:
        return None

    async def save_site_pages(
        self, user_id: str, host: str, pages: list[str], at: datetime
    ) -> None:
        return None

    async def site_pages(self, user_id: str, host: str) -> list[str] | None:
        return None

    async def sites_since(self, user_id: str, since: datetime) -> set[str]:
        return set()


class FakeMailer:
    async def send(self, to: str, subject: str, body: str) -> None:
        return None


PORTS_AND_FAKES = [
    (Browser, FakeBrowser),
    (Http, FakeHttp),
    (PerfLab, FakePerfLab),
    (Storage, FakeStorage),
    (Mailer, FakeMailer),
]


@pytest.mark.parametrize(("port", "fake"), PORTS_AND_FAKES)
def test_fake_satisfies_port(port: type, fake: type) -> None:
    assert isinstance(fake(), port)


@pytest.mark.parametrize(("port", "fake"), PORTS_AND_FAKES)
def test_object_without_the_methods_does_not_satisfy_port(
    port: type, fake: type
) -> None:
    assert not isinstance(object(), port)


def test_fake_missing_one_method_does_not_satisfy_port() -> None:
    class HalfHttp:
        async def probe(self, urls: list[str]) -> dict[str, int]:
            return {}

    assert not isinstance(HalfHttp(), Http)


def test_http_text_carries_what_a_plain_fetch_snapshot_needs() -> None:
    fetched = HttpText(
        final_url="https://example.test/",
        status=200,
        redirect_chain=["http://example.test/"],
        headers={"content-type": "text/html"},
        text="<html></html>",
    )

    PageSnapshot(
        url="http://example.test/",
        final_url=fetched.final_url,
        status=fetched.status,
        redirect_chain=fetched.redirect_chain,
        headers=fetched.headers,
        html=fetched.text,
    )
