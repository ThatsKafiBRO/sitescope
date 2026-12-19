"""Shared fixtures: the sample sites served from a local HTTP server."""

import json
import threading
from collections.abc import Iterator
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

SITES_DIR = Path(__file__).parent / "fixtures" / "sites"
# Replaced with the site's local address in text files (canonical, sitemap, robots.txt).
BASE_URL_TOKEN = "{{BASE_URL}}"
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
}
# Describe the site to the tests; never served.
NOT_SERVED = {"headers.json", "README.md"}


class SiteHandler(BaseHTTPRequestHandler):
    """Serves one site root and adds the headers from its headers.json to every response."""

    def __init__(self, *args: object, root: Path, **kwargs: object) -> None:
        self.root = root
        self.extra_headers: dict[str, str] = json.loads(
            (root / "headers.json").read_text(encoding="utf-8")
        )
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]

    def version_string(self) -> str:
        # No software version in the Server header, so the good site leaks nothing.
        return "fixture-sites"

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        self._respond(with_body=True)

    def do_HEAD(self) -> None:
        self._respond(with_body=False)

    def _respond(self, *, with_body: bool) -> None:
        status, file = 200, self._resolve(unquote(urlsplit(self.path).path))
        if file is None:
            status, file = 404, self.root / "404.html"
        body = file.read_bytes() if file.is_file() else b"Not found"
        content_type = CONTENT_TYPES.get(file.suffix, "application/octet-stream")
        if content_type.endswith("charset=utf-8"):
            base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
            body = body.replace(BASE_URL_TOKEN.encode(), base_url.encode())
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in self.extra_headers.items():
            self.send_header(name, value)
        self.end_headers()
        if with_body:
            self.wfile.write(body)

    def _resolve(self, url_path: str) -> Path | None:
        file = (self.root / url_path.lstrip("/")).resolve()
        if file.is_dir():
            file = file / "index.html"
        inside_root = file.is_relative_to(self.root)
        if not inside_root or not file.is_file() or file.name in NOT_SERVED:
            return None
        return file


@pytest.fixture(scope="session")
def fixture_sites() -> Iterator[dict[str, str]]:
    """Base address (no trailing slash) of every sample site, keyed by directory name.

    Each site gets its own port so its robots.txt and sitemap.xml sit at the root.
    """
    servers = {
        root.name: ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(SiteHandler, root=root.resolve())
        )
        for root in sorted(SITES_DIR.iterdir())
        if root.is_dir()
    }
    for server in servers.values():
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield {
        name: f"http://127.0.0.1:{server.server_port}"
        for name, server in servers.items()
    }
    for server in servers.values():
        server.shutdown()
        server.server_close()
