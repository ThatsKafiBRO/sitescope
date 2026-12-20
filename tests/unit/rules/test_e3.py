"""E3: link and button texts that say where they lead, as the share that does."""

import pytest
from rule_pages import URL, evaluate_page, site_page

from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.e3 import E3


def test_e3_registers_as_a_page_rule_of_the_content_category() -> None:
    registry.load_rules()

    assert "E3" in [rule.id for rule in registry.select(["E"], "page")]
    assert E3.needs == frozenset({Need.DOM})


async def test_good_page_has_only_descriptive_link_texts() -> None:
    result = await evaluate_page(E3(), site_page("good"), None)

    assert result.rule_id == "E3"
    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.measured == {"total": 4, "failed": 0, "share": 1.0}
    assert result.findings == []


async def test_flawed_page_has_a_link_text_without_context() -> None:
    html = (
        '<a href="/a">Ürün kataloğu</a><a href="/b">Sipariş formu</a>'
        '<a href="/c">İletişim bilgileri</a><a href="/d">Hakkımızda</a>'
        '<a id="more" href="/e">Tıklayın</a>'
    )

    result = await evaluate_page(E3(), html, None)

    # 4 of 5 are fine: (0.8 - 0.7) / (1.0 - 0.7)
    assert result.ratio == pytest.approx(1 / 3)
    assert result.measured == {"total": 5, "failed": 1, "share": 0.8}
    assert [(f.selector, f.snippet) for f in result.findings] == [
        ("a#more", '<a id="more" href="/e">Tıklayın</a>')
    ]
    assert "Tıklayın" in result.findings[0].message
    assert "5 bağlantı ve düğme metninden 1 tanesinde" in result.explanation
    assert "%70 ve altı sıfır" in result.explanation
    assert "oran 0.33" in result.explanation


@pytest.mark.parametrize(
    ("element", "vague"),
    [
        ('<a href="/x">click here</a>', True),
        ('<a href="/x">Read more</a>', True),
        ('<a href="/x">buraya</a>', True),
        ('<a href="/x">Devamı</a>', True),
        ('<a href="/x">TIKLAYIN</a>', True),  # Turkish capitals fold to the same text
        ('<a href="/x">  Devamı  »</a>', True),  # spaces and end marks do not count
        ('<a href="/x">Read\n   more...</a>', True),
        ("<button>Tıklayın</button>", True),
        ('<span role="button">click here</span>', True),
        ('<a href="/x" aria-label="Devamı">Meşe masa</a>', True),  # label is the name
        ('<a href="/x">Meşe masanın devamı</a>', False),  # the phrase has context
        ('<a href="/x" aria-label="Meşe masa: devamını oku">Devamı</a>', False),
        ('<a href="/x"><img src="/i.png" alt="click here"></a>', True),
        ("<a>Tıklayın</a>", False),  # an anchor without an address is not a link
    ],
)
async def test_text_counts_as_vague_only_when_it_is_the_whole_name(
    element: str, vague: bool
) -> None:
    result = await evaluate_page(E3(), element, None)

    assert (len(result.findings) == 1) is vague


@pytest.mark.parametrize(
    ("link", "named"),
    [
        ('<a href="/x"><svg></svg></a>', False),
        ('<a href="/x"><img src="/i.png"></a>', False),
        ('<a href="/x"><img src="/i.png" alt=""></a>', False),
        ('<a href="/x"><img src="/i.png" alt="Çınar Atölyesi ana sayfası"></a>', True),
        ('<a href="/x" aria-label="Sepeti aç"><svg></svg></a>', True),
        ('<a href="/x" title="Sepeti aç"><svg></svg></a>', True),
        (
            '<a href="/x" aria-labelledby="t"><svg></svg></a><p id="t">Sepeti aç</p>',
            True,
        ),
        ('<a href="/x" aria-labelledby="yok"><svg></svg></a>', False),
    ],
)
async def test_icon_link_needs_an_accessible_name(link: str, named: bool) -> None:
    result = await evaluate_page(E3(), link, None)

    assert result.measured["total"] == 1
    assert (result.findings == []) is named
    if not named:
        assert result.findings[0].severity == "serious"
        assert "erişilebilir ad" in result.findings[0].message


async def test_button_without_a_name_is_left_to_the_text_alternative_rule() -> None:
    result = await evaluate_page(E3(), "<button><svg></svg></button>", None)

    assert result.measured == {"total": 0, "failed": 0}
    assert result.ratio == 1.0


async def test_long_element_is_shown_as_a_shortened_snippet() -> None:
    html = f'<a href="/{"x" * 500}">here</a>'

    result = await evaluate_page(E3(), html, None)

    snippet = result.findings[0].snippet
    assert snippet is not None
    assert len(snippet) == 200
    assert html.startswith(snippet)


async def test_page_without_links_scores_full() -> None:
    result = await evaluate_page(E3(), "<p>Merhaba</p>", None)

    assert result.ratio == 1.0
    assert result.findings == []
