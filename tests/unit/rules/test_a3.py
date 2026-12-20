"""A3: share of form fields with a label and, when invalid, a linked error message."""

import pytest
from rule_pages import URL, evaluate_page, site_page, violation

from sitescope.core.rules import registry
from sitescope.core.rules.a3 import A3

GOOD_FORM = """
<form>
  <label for="ad">Ad</label><input id="ad" type="text">
  <label for="eposta">E-posta</label>
  <input id="eposta" type="email" aria-invalid="true" aria-describedby="hata">
  <p id="hata">Geçerli bir e-posta adresi yazın.</p>
  <input type="hidden" name="token"><button type="submit">Gönder</button>
</form>
"""
FLAWED_FORM = """
<form>
  <input id="ad" type="text">
  <label for="eposta">E-posta</label><input id="eposta" type="email" aria-invalid="true">
  <label for="konu">Konu</label><select id="konu"><option>Soru</option></select>
  <label for="ileti">İleti</label><textarea id="ileti"></textarea>
</form>
"""


def test_a3_registers_as_a_page_rule_of_the_accessibility_category() -> None:
    registry.load_rules()

    assert "A3" in [rule.id for rule in registry.select(["A"], "page")]


async def test_good_form_is_fully_labelled() -> None:
    result = await evaluate_page(A3(), GOOD_FORM, [])

    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []
    assert result.measured["total"] == 2  # hidden inputs and buttons are not fields


async def test_flawed_form_reports_the_unlabelled_and_the_unexplained_field() -> None:
    result = await evaluate_page(A3(), FLAWED_FORM, [violation("label", "#ad")])

    # 2 of 4 correct: 50 % is the zero threshold.
    assert result.measured == {"total": 4, "failed": 2, "share": 0.5}
    assert result.ratio == 0.0
    assert [(f.page_url, f.selector) for f in result.findings] == [
        (URL, "#ad"),
        (URL, "input#eposta"),
    ]
    assert "hata mesajı" in result.findings[1].message
    assert "4 alandan 2 tanesinde etiket ya da hata mesajı eksik" in result.explanation


async def test_one_flawed_field_of_four_is_half_the_ratio() -> None:
    html = FLAWED_FORM.replace(' aria-invalid="true"', "")

    result = await evaluate_page(A3(), html, [violation("label", "#ad")])

    assert result.ratio == pytest.approx(0.5)


async def test_page_without_a_form_is_not_applicable() -> None:
    result = await evaluate_page(A3(), site_page("good"), [])

    assert result.status == "not_applicable"
    assert result.ratio is None
    assert result.findings == []
    assert "form alanı yok" in result.explanation


async def test_page_axe_did_not_check_is_not_applicable() -> None:
    result = await evaluate_page(A3(), FLAWED_FORM, None)

    assert result.status == "not_applicable"
