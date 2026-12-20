"""The visitor's address behind a proxy, in the real application: the audit and
sign-up limits count the address the proxy added, not one the client wrote."""

from pathlib import Path

from fastapi.testclient import TestClient

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.main import build_app

AUDIT = {"url": "https://www.example.com", "categories": ["A"], "viewport": "mobile"}
ADA, BOB = "203.0.113.7", "198.51.100.9"


def _client(empty: Path, **settings: bool) -> TestClient:
    app = build_app(
        Settings(_env_file=None, **settings),
        browser=FakeBrowser(empty),
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    return TestClient(app)


def _audit(client: TestClient, forwarded: str) -> int:
    headers = {"X-Forwarded-For": forwarded}
    return client.post("/api/audits", json=AUDIT, headers=headers).status_code


def _register(client: TestClient, name: str, forwarded: str) -> int:
    return client.post(
        "/auth/register",
        json={"email": f"{name}@example.test", "password": "correct horse battery"},
        headers={"X-Forwarded-For": forwarded},
    ).status_code


def test_behind_the_proxy_each_visitor_has_their_own_audit_limit(
    tmp_path: Path,
) -> None:
    with _client(tmp_path, behind_proxy=True) as client:
        used_up = [_audit(client, ADA) for _ in range(4)]
        other_visitor = _audit(client, BOB)

    assert used_up == [202, 202, 202, 429]
    assert other_visitor == 202


def test_an_address_the_client_wrote_itself_is_not_believed(tmp_path: Path) -> None:
    with _client(tmp_path, behind_proxy=True) as client:
        # The proxy appends the address it saw after whatever the client sent.
        answers = [_audit(client, f"10.0.0.{n}, {ADA}") for n in range(4)]

    assert answers == [202, 202, 202, 429]


def test_behind_the_proxy_each_visitor_has_their_own_sign_up_limit(
    tmp_path: Path,
) -> None:
    with _client(tmp_path, behind_proxy=True) as client:
        used_up = [_register(client, f"a{n}", f"{BOB}, {ADA}") for n in range(4)]
        other_visitor = _register(client, "b", BOB)

    assert used_up == [201, 201, 201, 429]
    assert other_visitor == 201


def test_without_the_setting_the_header_is_not_read(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        answers = [_audit(client, f"203.0.113.{n}") for n in range(4)]

    assert answers == [202, 202, 202, 429]


def test_a_last_value_that_is_no_address_leaves_the_connection_address(
    tmp_path: Path,
) -> None:
    with _client(tmp_path, behind_proxy=True) as client:
        answers = [_audit(client, f"{ADA}, not-an-address-{n}") for n in range(4)]

    assert answers == [202, 202, 202, 429]
