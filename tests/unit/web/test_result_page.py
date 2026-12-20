from fastapi import FastAPI
from fastapi.testclient import TestClient

from sitescope.core.models import AuditResult
from sitescope.web.pages import add_pages, dev_app


def test_result_page_shows_the_total_score_of_the_sample_result() -> None:
    response = TestClient(dev_app()).get("/a/ornek")

    assert response.status_code == 200
    assert '<html lang="tr">' in response.text
    assert "Toplam puan" in response.text
    assert "10 / 15" in response.text


def test_result_page_lists_categories_rules_and_how_each_rule_scored() -> None:
    text = TestClient(dev_app()).get("/a/ornek").text

    assert "Erişilebilirlik" in text
    assert "Güvenlik" in text
    assert "Oran %50 × ağırlık 5 = 2,5 puan" in text  # A1
    assert "Uygulanamaz" in text  # A3
    assert "Content-Security-Policy başlığı gönderilmiyor." in text


def test_result_page_shows_finding_snippets_as_text() -> None:
    text = TestClient(dev_app()).get("/a/ornek").text

    assert "&lt;img src=" in text
    assert "<img" not in text


def test_result_page_has_one_main_heading_and_a_skip_link() -> None:
    text = TestClient(dev_app()).get("/a/ornek").text

    assert text.count("<h1") == 1
    assert 'href="#icerik"' in text
    assert '<main id="icerik"' in text


def test_stylesheet_is_served_from_the_application() -> None:
    client = TestClient(dev_app())

    assert 'href="http://testserver/static/app.css"' in client.get("/a/ornek").text
    assert client.get("/static/app.css").status_code == 200


def test_unknown_audit_is_not_found() -> None:
    async def nothing(audit_id: str) -> AuditResult | None:
        return None

    app = FastAPI()
    add_pages(app, nothing)

    assert TestClient(app).get("/a/yok").status_code == 404
