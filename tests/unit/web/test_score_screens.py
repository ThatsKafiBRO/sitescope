from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sitescope.core.models import AuditResult, Finding
from sitescope.web.pages import add_pages

_SAMPLE = Path(__file__).parents[2] / "fixtures" / "sample_audit_result.json"
_BASE = "https://www.example.com"
_HOSTILE = "<script>alert(1)</script>"


def _sample(**update: Any) -> AuditResult:
    sample = AuditResult.model_validate_json(_SAMPLE.read_text(encoding="utf-8"))
    return sample.model_copy(update=update)


def _client(result: AuditResult) -> TestClient:
    async def load(audit_id: str) -> AuditResult | None:
        return result

    app = FastAPI()
    add_pages(app, load)
    return TestClient(app)


def _full_audit() -> AuditResult:
    sample = _sample()
    request = sample.request.model_copy(
        update={"categories": ["A", "B", "C", "D", "E"]}
    )
    return sample.model_copy(update={"request": request})


def _hostile() -> AuditResult:
    """The sample result with one finding whose every text field carries markup."""
    finding = Finding(
        rule_id="A1",
        severity="serious",
        page_url=_BASE + "/",
        message=f"mesaj {_HOSTILE}",
        selector=f"div{_HOSTILE}",
        snippet=_HOSTILE,
    )
    return _sample(findings=[finding])


def test_partial_audit_shows_its_scope_and_hides_the_total() -> None:
    text = _client(_sample()).get("/a/ornek").text

    assert "Kapsam: Erişilebilirlik, SEO, Güvenlik" in text
    assert "Toplam puan" not in text
    assert "10 / 15" not in text
    assert "2,5 / 5" in text  # category scores stay


def test_full_audit_shows_the_total_and_the_measurable_maximum() -> None:
    text = _client(_full_audit()).get("/a/ornek").text

    assert "Toplam puan" in text
    assert "10 / 15" in text
    assert "Kapsam:" not in text


def test_score_card_links_every_category_to_its_detail() -> None:
    text = _client(_sample()).get("/a/ornek").text

    for category in "ABD":
        assert f'href="/a/ornek/categories/{category}"' in text


def test_category_detail_lists_its_rules_with_how_each_scored() -> None:
    text = _client(_sample()).get("/a/ornek/categories/A").text

    assert text.count("<h1") == 1
    assert "Erişilebilirlik" in text
    assert "2,5 / 5" in text
    assert "A1" in text
    assert "Oran %50 × ağırlık 5 = 2,5 puan" in text
    assert "A3" in text
    assert "Uygulanamaz" in text
    assert "D2" not in text
    assert "Content-Security-Policy" not in text


def test_category_detail_shows_the_explanation_of_every_rule_result() -> None:
    sample = _sample()
    text = _client(sample).get("/a/ornek/categories/A").text

    shown = [e for e in sample.explanations if e.rule_id[0] == "A"]
    assert len(shown) == 4  # A1 and A3 on both pages
    for explained in shown:
        assert explained.explanation in text
    assert "Sayfada form alanı yok." in text  # why A3 is not applicable
    assert "4 başlıktan" not in text  # D2 belongs to another category
    assert f"{_BASE}/iletisim</span>: 8 öğeden 2 tanesinde" in text  # which page


def test_page_detail_shows_the_explanations_of_that_page_only() -> None:
    text = _client(_sample()).get("/a/ornek/pages/2").text

    assert "8 öğeden 2 tanesinde" in text
    assert "4 öğeden 1 tanesinde" not in text  # the start page
    assert "4 başlıktan 4&#39;ü var" in text  # D2 on this page
    assert "başlıkları benzersiz" not in text  # the site part of B1


def test_markup_inside_an_explanation_is_shown_as_text() -> None:
    explained = _sample().explanations[0].model_copy(update={"explanation": _HOSTILE})
    client = _client(_sample(explanations=[explained]))

    for path in ["/a/ornek/categories/A", "/a/ornek/pages/1"]:
        text = client.get(path).text
        assert "<script" not in text
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in text


def test_every_finding_is_shown_with_its_page_and_evidence() -> None:
    sample = _sample()
    client = _client(sample)

    for finding in sample.findings:
        text = client.get(f"/a/ornek/categories/{finding.rule_id[0]}").text
        evidence = finding.selector or finding.header or finding.resource_url
        assert evidence is not None
        assert any(
            finding.message in item
            and f"Sayfa: {finding.page_url}\n" in item  # not a longer address
            and evidence.replace(">", "&gt;") in item
            for item in text.split("<li")
        )


def test_unknown_or_unaudited_category_is_not_found() -> None:
    client = _client(_sample())

    assert client.get("/a/ornek/categories/C").status_code == 404
    assert client.get("/a/ornek/categories/Z").status_code == 404


def test_page_detail_shows_only_the_results_of_that_page() -> None:
    text = _client(_sample()).get("/a/ornek/pages/2").text

    assert text.count("<h1") == 1
    assert _BASE + "/iletisim" in text
    assert "12 / 15" in text
    assert "footer img.logo" in text
    assert "nth-of-type(2)" not in text
    assert "Content-Security-Policy" not in text
    assert "Bu sayfada bulgu yok." in text  # D2 found nothing on this page


def test_page_detail_of_a_missing_or_skipped_page_is_not_found() -> None:
    sample = _sample()
    plan = sample.plan.model_copy(
        update={"pages": [*sample.plan.pages, _BASE + "/acilamadi"]}
    )
    client = _client(sample.model_copy(update={"plan": plan}))

    assert client.get("/a/ornek/pages/0").status_code == 404
    assert client.get("/a/ornek/pages/3").status_code == 404  # planned, not audited
    assert client.get("/a/ornek/pages/4").status_code == 404


@pytest.mark.parametrize("path", ["/a/ornek/categories/A", "/a/ornek/pages/1"])
def test_markup_inside_a_finding_is_shown_as_text(path: str) -> None:
    text = _client(_hostile()).get(path).text

    assert "<script" not in text
    assert text.count("&lt;script&gt;alert(1)&lt;/script&gt;") == 3


def test_detail_screens_link_back_to_the_score_card() -> None:
    client = _client(_sample())

    for path in ["/a/ornek/categories/A", "/a/ornek/pages/1"]:
        assert 'href="/a/ornek"' in client.get(path).text
