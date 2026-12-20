"""The visitor's scheme behind a TLS proxy, in the real application: the proxy speaks
plain http to the server and names the scheme the visitor used in X-Forwarded-Proto."""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.main import build_app

FORM = {
    "url": "https://www.example.com",
    "categories": ["A"],
    "viewport": "mobile",
    "pages": "1",
}
HTTPS = {"X-Forwarded-Proto": "https"}
# What a browser on the https address sends with a form.
ORIGIN = {"Origin": "https://testserver"}


def _client(empty: Path, **settings: bool) -> TestClient:
    app = build_app(
        Settings(_env_file=None, **settings),
        browser=FakeBrowser(empty),
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    # The proxy ends TLS: the server itself is always asked over http.
    return TestClient(app, base_url="http://testserver", follow_redirects=False)


def _static_links(page: str) -> list[str]:
    return re.findall(r'(?:href|src)="([^"]*/static/[^"]*)"', page)


def test_behind_the_proxy_the_pages_follow_the_scheme_of_the_visitor(
    tmp_path: Path,
) -> None:
    with _client(tmp_path, behind_proxy=True) as client:
        home = client.get("/", headers=HTTPS)
        started = client.post("/", data=FORM, headers=HTTPS | ORIGIN)
        progress = client.get(started.headers["location"], headers=HTTPS)
        slash = client.get("/login/", headers=HTTPS)
        signed_up = client.post(
            "/auth/register",
            json={"email": "ada@example.test", "password": "correct horse battery"},
            headers=HTTPS | ORIGIN,
        )
        signed_in = client.post(
            "/auth/login",
            json={"email": "ada@example.test", "password": "correct horse battery"},
            headers=HTTPS | ORIGIN,
        )

    # The style sheet: over http the browser blocks it as mixed content.
    assert _static_links(home.text) == [
        "https://testserver/static/app.css",
        "https://testserver/static/favicon.svg",
    ]
    # The form is accepted and sends the visitor on within the same address.
    assert started.status_code == 303
    assert started.headers["location"].startswith("/a/")
    # The script of the progress page.
    scripts = _static_links(progress.text)
    assert "https://testserver/static/progress.js" in scripts
    assert all(link.startswith("https://") for link in scripts)
    # The redirect the router makes for a trailing slash.
    assert slash.headers["location"] == "https://testserver/login"
    assert signed_up.status_code == 201
    assert signed_in.status_code == 200
    assert "secure" in signed_in.headers["set-cookie"].lower()


def test_a_scheme_the_client_wrote_itself_is_not_believed(tmp_path: Path) -> None:
    with _client(tmp_path, behind_proxy=True) as client:
        # The proxy appends the scheme it saw after whatever the client sent.
        home = client.get("/", headers={"X-Forwarded-Proto": "https, http"})
        unknown = client.get("/", headers={"X-Forwarded-Proto": "javascript"})

    plain = ["http://testserver/static/app.css", "http://testserver/static/favicon.svg"]
    assert _static_links(home.text) == plain
    assert _static_links(unknown.text) == plain


def test_without_the_setting_the_scheme_header_is_not_read(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        home = client.get("/", headers=HTTPS)
        slash = client.get("/login/", headers=HTTPS)

    assert _static_links(home.text) == [
        "http://testserver/static/app.css",
        "http://testserver/static/favicon.svg",
    ]
    assert slash.headers["location"] == "http://testserver/login"
