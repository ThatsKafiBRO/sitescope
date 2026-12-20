from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sitescope.core.models import AuditResult, PageScore
from sitescope.web.pages import add_pages

_SAMPLE = Path(__file__).parents[2] / "fixtures" / "sample_audit_result.json"
_BASE = "https://www.example.com"


def _multipage_text(page_notes: dict[str, list[str]]) -> str:
    """The sample result widened to four planned pages; the last one was skipped."""
    sample = AuditResult.model_validate_json(_SAMPLE.read_text(encoding="utf-8"))
    paths = ["/", "/iletisim", "/hakkimizda", "/hizmetler"]
    scores = [9.0, 12.0, 7.5]
    card = sample.scorecard.model_copy(
        update={
            "pages": [
                PageScore(url=_BASE + path, score=score, max_score=15.0)
                for path, score in zip(paths, scores, strict=False)
            ]
        }
    )
    plan = sample.plan.model_copy(update={"pages": [_BASE + path for path in paths]})
    result = sample.model_copy(
        update={"plan": plan, "scorecard": card, "page_notes": page_notes}
    )

    async def load(audit_id: str) -> AuditResult | None:
        return result

    app = FastAPI()
    add_pages(app, load)
    return TestClient(app).get("/a/ornek").text


@pytest.fixture
def multipage_text() -> str:
    """A result stored before the notes were kept."""
    return _multipage_text({})


def _row(text: str, url: str) -> str:
    """The table row of one page address."""
    start = text.index(f">{url}<")
    return text[text.rindex("<tr", 0, start) : text.index("</tr>", start)]


def test_every_planned_page_is_listed_in_plan_order(multipage_text: str) -> None:
    assert "Sayfalar" in multipage_text
    positions = [
        multipage_text.index(f">{_BASE}{path}<")
        for path in ["/", "/iletisim", "/hakkimizda", "/hizmetler"]
    ]
    assert positions == sorted(positions)


def test_audited_pages_show_their_scores(multipage_text: str) -> None:
    assert "9 / 15" in _row(multipage_text, _BASE + "/")
    assert "12 / 15" in _row(multipage_text, _BASE + "/iletisim")
    assert "7,5 / 15" in _row(multipage_text, _BASE + "/hakkimizda")


def test_audited_page_links_to_its_detail(multipage_text: str) -> None:
    assert 'href="/a/ornek/pages/2"' in _row(multipage_text, _BASE + "/iletisim")


def test_skipped_page_is_marked_with_the_reason_and_has_no_score(
    multipage_text: str,
) -> None:
    row = _row(multipage_text, _BASE + "/hizmetler")

    assert "Atlandı" in row
    assert "Sayfa açılamadı" in row
    assert "/ 15" not in row
    assert "href=" not in row


def test_page_count_tells_audited_from_planned(multipage_text: str) -> None:
    assert "3 / 4 sayfa denetlendi" in multipage_text


def test_page_skipped_at_the_time_limit_says_so() -> None:
    reason = "Süre sınırı doldu; sayfa denetim dışında bırakıldı."

    row = _row(_multipage_text({_BASE + "/hizmetler": [reason]}), _BASE + "/hizmetler")

    assert "Atlandı" in row
    assert reason in row
    assert "Sayfa açılamadı" not in row


def test_audited_page_shows_what_was_noted_while_it_was_collected() -> None:
    note = "Sayfa süre sınırında tam yüklenmedi."

    text = _multipage_text({_BASE + "/iletisim": [note]})

    assert note in _row(text, _BASE + "/iletisim")
    assert "12 / 15" in _row(text, _BASE + "/iletisim")
    assert note not in _row(text, _BASE + "/")
