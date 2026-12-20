"""E5: contact information, privacy policy link and custom 404 page, as three items."""

import pytest
from rule_pages import URL, evaluate_site, page_snapshot, site_page

from sitescope.core.models import Probes
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.e5 import E5

CONTACT = '<a href="mailto:bilgi@example.com">bilgi@example.com</a>'
PRIVACY = '<a href="/gizlilik.html">Gizlilik politikası</a>'
CUSTOM_404 = Probes(custom_404=True)


def test_e5_registers_as_a_site_rule_of_the_content_category() -> None:
    registry.load_rules()

    assert "E5" in [rule.id for rule in registry.select(["E"], "site")]
    assert E5.needs == frozenset({Need.DOM, Need.PROBES})


async def test_good_site_satisfies_all_three_items() -> None:
    # The probe test of the local sites records a custom 404 page for this site.
    pages = [page_snapshot(URL, site_page("good"))]

    result = await evaluate_site(E5(), pages, probes=CUSTOM_404)

    assert result.rule_id == "E5"
    assert result.page_url is None
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.measured == {
        "items_satisfied": 3,
        "items_total": 3,
        "items_unmeasured": 0,
    }
    assert result.findings == []
    assert "3 maddeden 3'ü sağlandı" in result.explanation


async def test_flawed_site_has_none_of_the_three() -> None:
    page = page_snapshot(URL, '<a href="/urunler">Ürünler</a>')

    result = await evaluate_site(E5(), [page], probes=Probes(custom_404=False))

    assert result.ratio == 0.0
    assert [(f.page_url, f.selector, f.resource_url) for f in result.findings] == [
        (URL, 'a[href^="mailto:"], a[href^="tel:"], a[href*="iletisim"]', None),
        (URL, 'a[href*="gizlilik"]', None),
        (URL, None, URL),
    ]
    assert "3 maddeden 0'ı sağlandı" in result.explanation
    assert "iletişim bilgisi yok" in result.explanation
    assert "gizlilik politikası bağlantısı yok" in result.explanation
    assert "özel 404 sayfası yok" in result.explanation
    assert "oran 0.00" in result.explanation


async def test_items_are_looked_for_on_every_page() -> None:
    pages = [
        page_snapshot(URL, "<p>Merhaba</p>"),
        page_snapshot(f"{URL}a", CONTACT),
        page_snapshot(f"{URL}b", PRIVACY),
    ]

    result = await evaluate_site(E5(), pages, probes=CUSTOM_404)

    assert result.ratio == 1.0


@pytest.mark.parametrize(
    ("html", "found"),
    [
        ('<a href="tel:+902125550000">0212 555 00 00</a>', True),
        ('<a href="MAILTO:bilgi@example.com">Yazın</a>', True),
        ('<a href="/iletisim.html">Bize yazın</a>', True),
        ('<a href="/sayfa/7">İLETİŞİM</a>', True),
        ('<a href="/sayfa/7">Bize ulaşın</a>', True),
        ('<a href="/contact">Write to us</a>', True),
        ("<p>İletişim için arayın.</p>", False),  # words alone lead nowhere
        ('<a href="/urunler">Ürünler</a>', False),
    ],
)
async def test_contact_is_an_address_to_write_or_call_or_a_contact_link(
    html: str, found: bool
) -> None:
    result = await evaluate_site(
        E5(), [page_snapshot(URL, html + PRIVACY)], probes=CUSTOM_404
    )

    assert (result.ratio == 1.0) is found


@pytest.mark.parametrize(
    ("html", "found"),
    [
        ('<a href="/privacy-policy">Policy</a>', True),
        ('<a href="/sayfa/3">GİZLİLİK POLİTİKASI</a>', True),
        ('<a href="/sayfa/3">KVKK aydınlatma metni</a>', True),
        ('<a href="/sayfa/3">Kişisel verilerin korunması</a>', True),
        ("<p>Gizlilik politikası</p>", False),
        ('<a href="/sartlar">Kullanım şartları</a>', False),
    ],
)
async def test_privacy_policy_is_a_link_that_names_it(html: str, found: bool) -> None:
    result = await evaluate_site(
        E5(), [page_snapshot(URL, html + CONTACT)], probes=CUSTOM_404
    )

    assert (result.ratio == 1.0) is found


async def test_unprobed_404_counts_as_unsatisfied_without_a_finding() -> None:
    page = page_snapshot(URL, CONTACT + PRIVACY)

    result = await evaluate_site(E5(), [page])

    assert result.status == "scored"
    assert result.ratio == pytest.approx(2 / 3)
    assert result.findings == []
    assert result.measured["items_unmeasured"] == 1
    assert "özel 404 sayfası ölçülemedi" in result.explanation


async def test_site_without_pages_scores_only_the_probe() -> None:
    result = await evaluate_site(E5(), [], probes=CUSTOM_404)

    assert result.status == "scored"
    assert result.ratio == pytest.approx(1 / 3)
    assert result.measured["items_unmeasured"] == 2
    assert result.findings == []


async def test_rule_is_not_applicable_when_nothing_was_measured() -> None:
    result = await evaluate_site(E5(), [])

    assert result.status == "not_applicable"
    assert result.ratio is None
    assert result.findings == []
