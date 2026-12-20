"""Collected once per site over plain HTTP: the internal link check and three probes."""

from collections.abc import Awaitable, Callable, Iterable
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import LinkCheck, PageSnapshot, Probes, SiteSnapshot
from sitescope.core.urlguard import normalize
from sitescope.ports.http import Http

# True or False for the certificate of an https address; None when no handshake ran.
CertificateCheck = Callable[[str], Awaitable[bool | None]]

# From the architecture document: the check stays a bounded, polite extra.
MAX_LINK_CHECKS = 50
# An address no site is expected to serve.
MISSING_PATH = "/sitescope-olmayan-sayfa-404"


def _internal_links(pages: Iterable[PageSnapshot]) -> list[str]:
    """Same-site link targets in page and document order, each once, without fragments."""
    links: dict[str, None] = {}
    for page in pages:
        host = normalize(page.final_url).host
        for anchor in LexborHTMLParser(page.html).css("a[href]"):
            try:
                link = normalize(
                    urljoin(page.final_url, anchor.attributes.get("href") or "")
                )
            except ValueError:  # mailto:, tel:, javascript: and broken addresses
                continue
            if link.host == host:
                links[link.start_url] = None
    return list(links)


async def check_links(
    http: Http, pages: Iterable[PageSnapshot], limit: int = MAX_LINK_CHECKS
) -> list[LinkCheck]:
    """Probe the first ``limit`` internal links; status None means nothing answered.

    Every probed link is returned, so a rule can tell the broken share of the checked ones.
    """
    urls = _internal_links(pages)[:limit]
    statuses = await http.probe(urls)
    return [LinkCheck(url=url, status=statuses.get(url)) for url in urls]


async def run_probes(
    http: Http, start_url: str, certificate_valid: CertificateCheck, max_bytes: int
) -> Probes:
    """Ask the site root over http, shake hands over TLS and request a missing address."""
    root = urlsplit(start_url)._replace(path="/", query="", fragment="")
    over_http = await http.get_text(root._replace(scheme="http").geturl(), 0)
    missing = await http.get_text(root._replace(path=MISSING_PATH).geturl(), max_bytes)
    return Probes(
        https_redirect=over_http.final_url.startswith("https://")
        if over_http
        else None,
        certificate_valid=await certificate_valid(
            root._replace(scheme="https").geturl()
        ),
        custom_404=_is_custom_404(missing.status, missing.text) if missing else None,
    )


def _is_custom_404(status: int, text: str) -> bool:
    # shortcut: "custom" means the 404 page offers a link to go on; a server's stock
    # page has none. Upgrade if real sites show stock pages with links.
    return status == 404 and bool(LexborHTMLParser(text).css_first("a[href]"))


async def with_site_checks(
    snapshot: SiteSnapshot,
    http: Http,
    certificate_valid: CertificateCheck,
    max_bytes: int,
) -> SiteSnapshot:
    """The snapshot with its link checks and probe results filled in."""
    return snapshot.model_copy(
        update={
            "link_checks": await check_links(http, snapshot.pages),
            "probes": await run_probes(
                http, snapshot.site.start_url, certificate_valid, max_bytes
            ),
        }
    )
