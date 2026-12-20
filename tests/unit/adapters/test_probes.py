"""Link checks and site probes: local sample sites, FakeHttp and a faked TLS handshake."""

import asyncio
import ssl

import pytest

from sitescope.adapters.http.client import HttpxClient
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.http.probes import (
    MAX_LINK_CHECKS,
    MISSING_PATH,
    check_links,
    run_probes,
    with_site_checks,
)
from sitescope.core.models import LinkCheck, PageSnapshot, Probes, SiteSnapshot
from sitescope.core.urlguard import normalize
from sitescope.ports.http import HttpText

MAX_BYTES = 100_000
CUSTOM_404 = '<html><h1>Sayfa bulunamadı</h1><a href="/">Ana sayfaya dön</a></html>'


def local_client() -> HttpxClient:
    return HttpxClient(timeout_seconds=5, allow_private_hosts=True)


def page(url: str, html: str) -> PageSnapshot:
    return PageSnapshot(
        url=url, final_url=url, status=200, redirect_chain=[], headers={}, html=html
    )


def answer(url: str, status: int, text: str = "", final_url: str = "") -> HttpText:
    return HttpText(
        final_url=final_url or url,
        status=status,
        redirect_chain=[],
        headers={},
        text=text,
    )


async def no_tls(url: str) -> bool | None:
    return None


async def test_check_links_reports_the_broken_link_of_a_local_site(
    fixture_sites: dict[str, str],
) -> None:
    base = fixture_sites["good"]
    html = '<a href="/gizlilik.html">Gizlilik</a> <a href="/yok.html">Eski sayfa</a>'

    checks = await check_links(local_client(), [page(f"{base}/", html)])

    assert checks == [
        LinkCheck(url=f"{base}/gizlilik.html", status=200),
        LinkCheck(url=f"{base}/yok.html", status=404),
    ]


async def test_check_links_keeps_internal_links_once_and_marks_no_answer() -> None:
    html = """
      <a href="/a">A</a> <a href="/a#bolum">A yine</a> <a href="b">B</a>
      <a href="https://baska.test/">Dış</a> <a href="mailto:bilgi@example.com">Yaz</a>
    """
    http = FakeHttp({"https://example.com/a": answer("https://example.com/a", 500)})

    checks = await check_links(http, [page("https://example.com/dizin/", html)])

    assert checks == [
        LinkCheck(url="https://example.com/a", status=500),
        # No response at all (time limit, refused connection) is a broken link too.
        LinkCheck(url="https://example.com/dizin/b", status=None),
    ]


async def test_check_links_probes_at_most_the_limit() -> None:
    html = "".join(f'<a href="/s{i}">s{i}</a>' for i in range(MAX_LINK_CHECKS + 10))

    checks = await check_links(FakeHttp({}), [page("https://example.com/", html)])

    assert MAX_LINK_CHECKS == 50
    assert [check.url for check in checks] == [
        f"https://example.com/s{i}" for i in range(50)
    ]


async def test_probes_of_a_local_site_with_a_custom_404_page(
    fixture_sites: dict[str, str],
) -> None:
    client = local_client()

    probes = await run_probes(
        client, f"{fixture_sites['good']}/", client.certificate_valid, MAX_BYTES
    )

    # The sample sites speak plain HTTP: no redirect, and no handshake to judge.
    assert probes == Probes(
        https_redirect=False, certificate_valid=None, custom_404=True
    )


async def test_a_bare_404_answer_is_not_a_custom_page(
    fixture_sites: dict[str, str],
) -> None:
    # The guarded site has no 404.html, so the server answers with plain "Not found".
    probes = await run_probes(
        local_client(), f"{fixture_sites['guarded']}/cerez/", no_tls, MAX_BYTES
    )

    assert probes.custom_404 is False


async def test_a_missing_address_answered_with_200_is_not_a_custom_404() -> None:
    missing = f"https://example.com{MISSING_PATH}"
    http = FakeHttp({missing: answer(missing, 200, CUSTOM_404)})

    probes = await run_probes(http, "https://example.com/", no_tls, MAX_BYTES)

    assert probes.custom_404 is False


async def test_probes_see_the_https_redirect_and_the_certificate_result() -> None:
    http = FakeHttp(
        {
            "http://example.com/": answer(
                "http://example.com/", 200, final_url="https://example.com/"
            )
        }
    )
    asked: list[str] = []

    async def bad_certificate(url: str) -> bool | None:
        asked.append(url)
        return False

    probes = await run_probes(
        http, "https://example.com/urunler?sayfa=2", bad_certificate, MAX_BYTES
    )

    assert asked == ["https://example.com/"]
    # Nothing answered at the missing address, so that probe did not run.
    assert probes == Probes(
        https_redirect=True, certificate_valid=False, custom_404=None
    )


async def test_with_site_checks_puts_both_results_on_the_snapshot() -> None:
    missing = f"https://example.com{MISSING_PATH}"
    http = FakeHttp({missing: answer(missing, 404, CUSTOM_404)})
    snapshot = SiteSnapshot(
        site=normalize("https://example.com/"),
        pages=[page("https://example.com/", '<a href="/kirik">Kırık</a>')],
    )

    checked = await with_site_checks(snapshot, http, no_tls, MAX_BYTES)

    assert checked.link_checks == [
        LinkCheck(url="https://example.com/kirik", status=None)
    ]
    assert checked.probes == Probes(custom_404=True)
    assert checked.pages == snapshot.pages


class _Writer:
    def close(self) -> None:
        pass


async def _resolve(host: str, port: int) -> list[str]:
    return {"example.test": ["93.184.216.34"], "internal.test": ["10.0.0.5"]}.get(
        host, []
    )


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        (None, True),
        (ssl.SSLCertVerificationError("certificate has expired"), False),
        # No handshake result: a closed port says nothing about the certificate.
        (ConnectionRefusedError(), None),
        (TimeoutError(), None),
    ],
)
async def test_certificate_valid_reads_the_handshake_result(
    monkeypatch: pytest.MonkeyPatch,
    outcome: Exception | None,
    expected: bool | None,
) -> None:
    calls: list[tuple[object, ...]] = []

    async def open_connection(
        host: str, port: int, *, ssl: ssl.SSLContext, server_hostname: str
    ) -> tuple[None, _Writer]:
        calls.append((host, port, ssl.verify_mode, server_hostname))
        if outcome:
            raise outcome
        return None, _Writer()

    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    client = HttpxClient(timeout_seconds=5, resolve=_resolve)

    assert await client.certificate_valid("https://example.test/") is expected
    # The handshake goes to the checked IP and verifies the certificate for the name.
    assert calls == [("93.184.216.34", 443, ssl.CERT_REQUIRED, "example.test")]


async def test_certificate_valid_never_connects_to_a_refused_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def open_connection(*args: object, **kwargs: object) -> None:
        raise AssertionError("the address guard must stop this connection")

    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    client = HttpxClient(timeout_seconds=5, resolve=_resolve)

    assert await client.certificate_valid("https://internal.test/") is None
