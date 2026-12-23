from typing import Any

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from sitescope.core.models import AuditResult
from sitescope.ports.storage import AccessLevel
from sitescope.web.pages import AuditChoices, AuditForm, add_pages

_VALID = {
    "url": "https://example.com",
    "categories": ["A", "B", "C", "D", "E"],
    "viewport": "mobile",
    "pages": "5",
}


class _Started:
    def __init__(self) -> None:
        self.choices: list[AuditChoices] = []

    async def __call__(self, choices: AuditChoices, request: Request) -> list[str]:
        self.choices.append(choices)
        return ["yeni-kimlik"]


def _client(
    level: AccessLevel | None = None, started: _Started | None = None
) -> TestClient:
    async def nothing(audit_id: str) -> AuditResult | None:
        return None

    def account_level(request: Request) -> AccessLevel | None:
        return level

    app = FastAPI()
    form = AuditForm(
        start=started or _Started(),
        max_pages_anonymous=5,
        max_pages_member=15,
        account_level=account_level,
    )
    add_pages(app, nothing, form)
    return TestClient(app, follow_redirects=False)


def _post(client: TestClient, **changed: Any) -> Any:
    return client.post("/", data={**_VALID, **changed})


def test_every_form_control_has_a_label() -> None:
    tree = HTMLParser(_client("privileged").get("/").text)

    controls = tree.css("form input, form select")
    assert {c.attributes["name"] for c in controls} == {
        "url",
        "categories",
        "viewport",
        "pages",
        "model",
    }
    for control in controls:
        assert tree.css_first(f'label[for="{control.attributes["id"]}"]') is not None
    # Each group of choices is named by its legend.
    for name in ("categories", "viewport"):
        for control in tree.css(f'input[name="{name}"]'):
            parent = control.parent
            while parent is not None and parent.tag != "fieldset":
                parent = parent.parent
            assert parent is not None and parent.css_first("legend") is not None


def test_all_five_categories_and_the_mobile_view_are_chosen_by_default() -> None:
    tree = HTMLParser(_client().get("/").text)

    checked = tree.css('input[name="categories"][checked]')
    assert [c.attributes["value"] for c in checked] == ["A", "B", "C", "D", "E"]
    view = tree.css('input[name="viewport"][checked]')
    assert [v.attributes["value"] for v in view] == ["mobile"]


def test_anonymous_visitor_sees_no_model_choice_and_no_double_view() -> None:
    tree = HTMLParser(_client().get("/").text)

    assert tree.css_first('[name="model"]') is None
    views = [v.attributes["value"] for v in tree.css('input[name="viewport"]')]
    assert views == ["mobile", "desktop"]


def test_claude_is_offered_only_to_privileged_accounts() -> None:
    def models(level: AccessLevel) -> list[str | None]:
        tree = HTMLParser(_client(level).get("/").text)
        return [o.attributes["value"] for o in tree.css('select[name="model"] option')]

    assert models("standard") == ["auto", "gemini"]
    assert models("privileged") == ["auto", "gemini", "claude"]


def test_valid_form_starts_the_audit_and_goes_to_its_page() -> None:
    started = _Started()

    response = _post(
        _client("standard", started),
        categories=["A", "D"],
        viewport="both",
        pages="12",
        model="gemini",
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/a/yeni-kimlik"
    assert started.choices == [
        AuditChoices(
            url="https://example.com",
            categories=["A", "D"],
            viewport="both",
            pages=12,
            model="gemini",
        )
    ]


def test_address_that_is_not_http_is_refused_with_the_reason_in_turkish() -> None:
    started = _Started()

    response = _post(_client(started=started), url="ftp://example.com/dosya")

    assert response.status_code == 422
    assert "Yalnızca http ve https adresleri kabul edilir." in response.text
    assert started.choices == []


def test_refused_form_keeps_the_entry_and_ties_the_error_to_its_field() -> None:
    tree = HTMLParser(_post(_client(), url="ftp://example.com/dosya").text)

    field = tree.css_first("#url")
    assert field is not None
    assert field.attributes["value"] == "ftp://example.com/dosya"
    assert field.attributes["aria-invalid"] == "true"
    error = tree.css_first(f"#{field.attributes['aria-describedby']}")
    assert error is not None and "http ve https" in error.text()
    assert tree.css_first('[role="alert"]') is not None


def test_address_guard_reason_is_shown_in_turkish() -> None:
    client = _client()

    literal = _post(client, url="http://127.0.0.1/")
    port = _post(client, url="https://example.com:8443/")
    metadata = _post(client, url="http://metadata.google.internal/")

    assert literal.status_code == port.status_code == metadata.status_code == 422
    assert "IP adresiyle yazılmış adresler denetlenemez" in literal.text
    assert "80 ve 443" in port.text
    assert "Bulut yönetim adresi denetlenemez." in metadata.text


def test_member_asking_for_more_pages_than_the_limit_is_told_the_limit() -> None:
    started = _Started()

    response = _post(_client("standard", started), pages="16")

    assert response.status_code == 422
    assert "Standart üyede en fazla 15 sayfa denetlenebilir." in response.text
    assert started.choices == []


def test_anonymous_visitor_is_held_to_the_anonymous_page_limit() -> None:
    response = _post(_client(), pages="6")

    assert response.status_code == 422
    assert "Giriş yapmadan en fazla 5 sayfa denetlenebilir." in response.text


def test_privileged_account_has_no_page_limit() -> None:
    assert _post(_client("privileged"), pages="200").status_code == 303


def test_page_count_must_be_a_positive_number() -> None:
    client = _client()

    for pages in ("0", "-3", "çok", ""):
        response = _post(client, pages=pages)
        assert response.status_code == 422
        assert "Sayfa sayısı en az 1 olmalı." in response.text


def test_form_without_a_category_is_refused() -> None:
    response = _post(_client(), categories=[])

    assert response.status_code == 422
    assert "En az bir kategori seçin." in response.text


def test_anonymous_visitor_cannot_post_the_choices_hidden_from_the_form() -> None:
    client = _client()

    assert _post(client, viewport="both").status_code == 422
    assert _post(client, model="gemini").status_code == 422
    assert _post(_client("standard"), model="claude").status_code == 422


def test_pages_without_a_form_have_no_home_page() -> None:
    async def nothing(audit_id: str) -> AuditResult | None:
        return None

    app = FastAPI()
    add_pages(app, nothing)

    assert TestClient(app).get("/").status_code == 404


def test_category_that_does_not_exist_is_refused_and_starts_nothing() -> None:
    started = _Started()

    response = _post(_client(started=started), categories=["A", "Z"])

    assert response.status_code == 422
    assert "Geçersiz kategori seçimi." in response.text
    assert started.choices == []


def test_view_that_does_not_exist_is_refused_and_starts_nothing() -> None:
    started = _Started()

    response = _post(_client("privileged", started), viewport="tablet")

    assert response.status_code == 422
    assert "Geçersiz görünüm seçimi." in response.text
    assert started.choices == []


def test_form_without_an_account_lookup_treats_everyone_as_anonymous() -> None:
    async def nothing(audit_id: str) -> AuditResult | None:
        return None

    started = _Started()
    app = FastAPI()
    form = AuditForm(start=started, max_pages_anonymous=5, max_pages_member=15)
    add_pages(app, nothing, form)
    client = TestClient(app, follow_redirects=False)

    assert _post(client, pages="6").status_code == 422
    assert _post(client, viewport="both").status_code == 422
    assert started.choices == []
    _post(client)
    assert [choice.pages for choice in started.choices] == [5]


def test_detail_pages_of_an_unknown_audit_are_not_found() -> None:
    client = _client()

    assert client.get("/a/yok/categories/A").status_code == 404
    assert client.get("/a/yok/pages/1").status_code == 404
