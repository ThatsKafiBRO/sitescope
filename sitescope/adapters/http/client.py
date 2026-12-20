"""HttpxClient: plain HTTP fetches that pass the address guard on every hop."""

import asyncio
import logging
import socket
import ssl
from collections.abc import Awaitable, Callable
from urllib.parse import urljoin, urlsplit

import httpx2

from sitescope.core.urlguard import check_address, normalize
from sitescope.ports.http import HttpText

logger = logging.getLogger(__name__)

Resolver = Callable[[str, int], Awaitable[list[str]]]

USER_AGENT = "Mozilla/5.0 (compatible; SiteScope)"
MAX_REDIRECTS = 5
_DEFAULT_PORTS = {"http": 80, "https": 443}


async def resolve_host(host: str, port: int) -> list[str]:
    """Every IP address the system resolver returns for the host."""
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


class HttpxClient:
    def __init__(
        self,
        timeout_seconds: float,
        *,
        allow_private_hosts: bool = False,
        probe_concurrency: int = 4,
        resolve: Resolver = resolve_host,
    ) -> None:
        self._timeout = timeout_seconds
        self._allow_private_hosts = allow_private_hosts
        self._probe_concurrency = probe_concurrency
        self._resolve = resolve

    async def get_text(self, url: str, max_bytes: int) -> HttpText | None:
        async with self._client() as client:
            return await self._fetch(client, "GET", url, max_bytes)

    async def probe(self, urls: list[str]) -> dict[str, int]:
        limit = asyncio.Semaphore(self._probe_concurrency)

        async def status(client: httpx2.AsyncClient, url: str) -> int | None:
            async with limit:
                answer = await self._fetch(client, "HEAD", url, 0)
                # Some servers refuse or mishandle HEAD, so a failure is confirmed with GET.
                if answer is None or answer.status >= 400:
                    answer = await self._fetch(client, "GET", url, 0)
                return answer.status if answer else None

        async with self._client() as client:
            statuses = await asyncio.gather(*(status(client, url) for url in urls))
        return {url: code for url, code in zip(urls, statuses) if code is not None}

    async def certificate_valid(self, url: str) -> bool | None:
        """TLS handshake with an https address: is its certificate valid for the name?

        None when no handshake ran: address refused, nothing listening, time limit.
        """
        try:
            target = await self._checked_target(url)
            if target is None:
                return None
            url, host, _, ips = target
            port = urlsplit(url).port or _DEFAULT_PORTS["https"]
            for ip in ips:
                try:
                    async with asyncio.timeout(self._timeout):
                        _, writer = await asyncio.open_connection(
                            ip,
                            port,
                            ssl=ssl.create_default_context(),
                            server_hostname=host,
                        )
                except ssl.SSLCertVerificationError:
                    return False
                except (OSError, TimeoutError):
                    continue
                writer.close()
                return True
        except OSError:  # the name did not resolve
            pass
        return None

    def _client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            timeout=self._timeout,
            follow_redirects=False,
            # A proxy from the environment would connect somewhere the guard never saw.
            trust_env=False,
            # A reused connection would skip the certificate check for the next host on that IP.
            limits=httpx2.Limits(max_keepalive_connections=0),
        )

    async def _fetch(
        self, client: httpx2.AsyncClient, method: str, url: str, max_bytes: int
    ) -> HttpText | None:
        """One request with its redirects, under one time limit; None when nothing usable came."""
        try:
            # httpx2 timeouts are per read; this one also bounds a body that drips forever.
            async with asyncio.timeout(self._timeout):
                return await self._follow(client, method, url, max_bytes)
        except (httpx2.HTTPError, OSError, TimeoutError):
            return None

    async def _follow(
        self, client: httpx2.AsyncClient, method: str, url: str, max_bytes: int
    ) -> HttpText | None:
        chain: list[str] = []
        # Redirects are followed by hand so that every hop is resolved and checked again.
        while len(chain) <= MAX_REDIRECTS:
            target = await self._checked_target(url)
            if target is None:
                return None
            url, host, netloc, ips = target
            response = await self._send(client, method, url, host, netloc, ips)
            try:
                if response.has_redirect_location:
                    chain.append(url)
                    url = urljoin(url, response.headers["location"])
                    continue
                body = bytearray()
                if max_bytes > 0:
                    # Decoded bytes are counted, so a compressed bomb stops here too.
                    async for chunk in response.aiter_bytes():
                        body += chunk
                        if len(body) >= max_bytes:
                            break
                return HttpText(
                    final_url=url,
                    status=response.status_code,
                    redirect_chain=chain,
                    headers=dict(response.headers),
                    text=_decode(bytes(body[:max_bytes]), response.charset_encoding),
                )
            finally:
                await response.aclose()
        return None

    async def _send(
        self,
        client: httpx2.AsyncClient,
        method: str,
        url: str,
        host: str,
        netloc: str,
        ips: list[str],
    ) -> httpx2.Response:
        """Open the response on the first checked IP that accepts a connection."""
        error: httpx2.HTTPError = httpx2.ConnectError("no address")
        for ip in ips:
            request = client.build_request(
                method,
                # Connect to the checked IP, keep the name for the site and its certificate.
                httpx2.URL(url).copy_with(host=ip),
                headers={"Host": netloc},
                extensions={"sni_hostname": host},
            )
            try:
                return await client.send(request, stream=True)
            except (httpx2.ConnectError, httpx2.ConnectTimeout) as failed:
                error = failed
        raise error

    async def _checked_target(self, url: str) -> tuple[str, str, str, list[str]] | None:
        """Clean address, host, netloc and the checked IPs; None when the address is refused."""
        try:
            url = normalize(url).start_url
        except ValueError:
            return None
        parts = urlsplit(url)
        host = parts.hostname or ""
        port = parts.port or _DEFAULT_PORTS[parts.scheme]
        ips = await self._resolve(host, port)
        for ip in ips:
            reason = check_address(
                parts.scheme,
                host,
                port,
                ip,
                allow_private_hosts=self._allow_private_hosts,
            )
            if reason:
                logger.warning("address refused: host=%s reason=%s", host, reason)
                return None
        if not ips:
            return None
        return url, host, parts.netloc, ips


def _decode(body: bytes, charset: str | None) -> str:
    try:
        return body.decode(charset or "utf-8", errors="replace")
    except LookupError:  # a charset name Python does not know
        return body.decode("utf-8", errors="replace")
