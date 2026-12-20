"""Every rule shows its calculation, and its thresholds come from the profile.

One flawed case for each registered rule: the explanation must carry the
measured value, the threshold and the ratio earned, and `measured` must be
filled. For each numeric threshold of the profile, changing it changes the
ratio of the same case.
"""

from dataclasses import dataclass, field

import pytest
from perf_pages import resource
from pydantic import JsonValue
from rule_pages import URL, violation

from sitescope.core.models import (
    Cookie,
    LinkCheck,
    PageSnapshot,
    PerfMetrics,
    Probes,
    RuleResult,
    SiteRef,
    SiteSnapshot,
)
from sitescope.core.profile import load_profile
from sitescope.core.rules import registry
from sitescope.core.rules.base import RuleContext, Scope

registry.load_rules()


def _page(html: str = "", url: str = URL, **collected: object) -> PageSnapshot:
    return PageSnapshot.model_validate(
        {
            "url": url,
            "final_url": url,
            "status": 200,
            "redirect_chain": [],
            "headers": {},
            "html": html,
            **collected,
        }
    )


@dataclass(frozen=True)
class Case:
    pages: list[PageSnapshot]
    shows: list[str]  # the measured value and the threshold, as the text shows them
    site: dict[str, object] = field(default_factory=dict)  # other SiteSnapshot fields
    # profile thresholds with another value that must change this case's ratio
    thresholds: dict[str, JsonValue] = field(default_factory=dict)
    ai: dict[str, JsonValue] | None = None  # the page's AI answers by task name


CANONICAL = f'<head><link rel="canonical" href="{URL}"></head>'
LINKS = "".join(f'<a href="/{n}">Sayfa {n}</a>' for n in range(3))
CACHED = {"cache_control": "max-age=3600", "content_encoding": "br"}

CASES: dict[tuple[str, Scope], Case] = {
    ("A1", "page"): Case(
        [
            _page(
                '<img src="a"><img src="b" alt="b"><img src="c" alt="c">'
                '<img src="d" alt="d">',
                axe_violations=[violation("image-alt", "img")],
            )
        ],
        ["4 öğeden 1 tanesinde", "%75", "%50 ve altı sıfır", "%100 tam puan"],
        thresholds={"zero_ratio": 0.0, "full_ratio": 0.8},
    ),
    ("A2", "page"): Case(
        [
            _page(
                "<body><p>a</p><p>b</p><p>c</p><p>d</p></body>",
                axe_violations=[violation("color-contrast", "p")],
            )
        ],
        ["4 metin öğesinden 1 tanesinde", "%75", "%70 ve altı sıfır"],
        thresholds={"zero_ratio": 0.5},
    ),
    ("A3", "page"): Case(
        [
            _page(
                '<input id="a"><input id="b"><input id="c"><input id="d">',
                axe_violations=[violation("label", "#a")],
            )
        ],
        ["4 alandan 1 tanesinde", "%75", "%50 ve altı sıfır"],
        thresholds={"zero_ratio": 0.0},
    ),
    ("A4", "page"): Case(
        [_page("<main><p>metin</p></main>", axe_violations=[])],
        ["4 maddeden 3 tanesi sağlandı", "tek ana başlık: sağlanmadı"],
    ),
    ("A5", "page"): Case(
        [
            _page(
                "<main></main>",
                axe_violations=[violation("tabindex", "a")],
                focus_checks=[
                    {"selector": f"#f{n}", "indicator": n < 5} for n in range(10)
                ],
            )
        ],
        [
            "3 maddeden 2 tanesi sağlandı",
            "klavye sırası: sağlanmadı",
            "10 öğenin 5 tanesinde var",
            "en az %40",
        ],
        thresholds={"focus_indicator_min_ratio": 0.6},
    ),
    ("B1", "page"): Case(
        [_page("<title>Kısa</title>")],
        ["başlık 4 karakter", "10–60 olmalı", "açıklama yok", "50–160 olmalı"],
        thresholds={"title_min": 3},
    ),
    ("B1", "site"): Case(
        [
            _page("<title>Aynı başlık</title>"),
            _page("<title>Aynı başlık</title>", url=URL + "b"),
        ],
        ["2 sayfanın 2 tanesinde", "hepsi benzersiz olmalı"],
    ),
    ("B2", "site"): Case(
        [_page(CANONICAL)],
        [
            "20 bağlantının 1 tanesi kırık",
            "%5",
            "%0 tam puan, %10 ve üstü sıfır",
            "durum kodu 400 ve üstü",
        ],
        site={
            "sitemap_urls": [URL],
            "link_checks": [
                LinkCheck(url=f"{URL}{n}", status=404 if n == 0 else 200)
                for n in range(20)
            ],
        },
        thresholds={"broken_links_zero_ratio": 0.2, "broken_status_from": 500},
    ),
    ("B3", "page"): Case(
        [_page('<meta property="og:title" content="Başlık">')],
        ["4 maddeden 1 tanesi sağlandı", "paylaşım görseli: sağlanmadı"],
    ),
    ("B4", "page"): Case(
        [
            _page(
                "<head></head>",
                overflow_px=0,
                tap_targets=[
                    {"selector": f"#t{n}", "width": side, "height": 30}
                    for n, side in enumerate((20, 30, 30, 30))
                ],
            )
        ],
        [
            "3 maddeden 3 tanesi ölçüldü",
            "görünüm alanı etiketi: sağlanmadı",
            "yatay taşma (0 piksel)",
            "4 hedefin 1 tanesi 24×24 pikselden küçük",
            "%75",
            "%70 ve altı sıfır",
        ],
        thresholds={"tap_targets_zero_ratio": 0.5, "tap_target_min_px": 10},
    ),
    ("C1", "page"): Case(
        [_page()],
        ["3.25 sn", "2.5 sn ve altı tam", "4 sn ve üstü sıfır"],
        site={"pagespeed": {URL: PerfMetrics(lcp_ms=3250)}},
        thresholds={"lcp_full_ms": 1000, "lcp_zero_ms": 6000},
    ),
    ("C2", "page"): Case(
        [_page()],
        [
            "düzen kayması 0.175",
            "0.1 ve altı tam, 0.25 ve üstü sıfır",
            "engelleme süresi 400 ms",
            "200 ms ve altı tam, 600 ms ve üstü sıfır",
        ],
        site={"pagespeed": {URL: PerfMetrics(cls=0.175, tbt_ms=400)}},
        thresholds={
            "cls_full": 0.05,
            "cls_zero": 0.5,
            "tbt_full_ms": 100,
            "tbt_zero_ms": 1000,
        },
    ),
    ("C3", "page"): Case(
        [_page(resources=[resource(f"{n}.js", "script", 32_500) for n in range(100)])],
        [
            "3.25 MB",
            "1.5 MB ve altı tam, 5 MB ve üstü sıfır",
            "100 istek",
            "50 istek ve altı tam, 150 istek ve üstü sıfır",
        ],
        thresholds={
            "bytes_full": 1_000_000,
            "bytes_zero": 10_000_000,
            "requests_full": 20,
            "requests_zero": 250,
        },
    ),
    ("C4", "page"): Case(
        [
            _page(
                resources=[
                    resource(f"{n}.webp", "image", content_type="image/webp")
                    for n in range(4)
                ],
                images=[
                    {
                        "url": f"{URL}{n}.webp",
                        "natural_width": 500 if n == 0 else 200,
                        "shown_width": 200,
                        "below_first_screen": False,
                        "lazy": False,
                    }
                    for n in range(4)
                ],
            )
        ],
        ["4 görselden 1 tanesinde", "%75", "%30 ve altı sıfır", "en çok 2 katı"],
        thresholds={"zero_ratio": 0.5, "oversize_factor": 3},
    ),
    ("C5", "page"): Case(
        [
            _page(
                resources=[
                    resource("a.js", "script"),
                    *(resource(f"{n}.js", "script", **CACHED) for n in range(3)),
                ]
            )
        ],
        ["4 statik dosyadan 1 tanesinde", "%75", "%50 ve altı sıfır"],
        thresholds={"zero_ratio": 0.0},
    ),
    ("D1", "site"): Case(
        [_page()],
        ["3 maddeden 2'si sağlandı", "HSTS başlığı yok"],
        site={"probes": Probes(https_redirect=True, certificate_valid=True)},
    ),
    ("D2", "page"): Case(
        [_page(headers={"X-Content-Type-Options": "nosniff"})],
        ["4 başlıktan 1'i var", "Referrer-Policy yok"],
    ),
    ("D3", "page"): Case(
        [
            _page(
                cookies=[
                    Cookie(name="a", secure=False, http_only=True, same_site="Lax"),
                    Cookie(name="b", secure=True, http_only=True, same_site="Lax"),
                ]
            )
        ],
        ["2 çerezden 1 tanesinde", "%50", "%0 ve altı sıfır", "%100 tam puan"],
        thresholds={"zero_ratio": 0.5},
    ),
    ("D4", "page"): Case(
        [_page('<img src="http://example.com/a.png">', resources=[])],
        ["1 ihlal", "0 ihlal tam, 3 ihlal ve üstü sıfır"],
        thresholds={"violations_zero": 2},
    ),
    ("D5", "site"): Case(
        [_page(headers={"Server": "nginx/1.18.0"})],
        ["Sürüm açıklayan 1 başlık", "0 başlık tam, 2 başlık ve üstü sıfır"],
        thresholds={"headers_zero": 4},
    ),
    ("E1", "page"): Case(
        [_page("<p>Kısa bir metin.</p>")],
        ["AI okunabilirlik puanı 1", "0 sıfır, 3 tam puan"],
        thresholds={"ai_score_full": 2, "ai_score_zero": 1},
        ai={"content_review": {"readability_score": 1}},
    ),
    ("E2", "page"): Case(
        [_page('<img src="/a.png" alt="Meşe masa"><img src="/b.png" alt="resim">')],
        ["2 alternatif metinden 1 tanesinde", "%50", "%40 ve altı sıfır"],
        thresholds={"zero_ratio": 0.2},
        ai={
            "alt_review": {
                "reviews": [
                    {"index": 0, "adequate": True},
                    {"index": 1, "adequate": False},
                ]
            }
        },
    ),
    ("E3", "page"): Case(
        [_page(f'{LINKS}<a href="/x">Tıklayın</a>')],
        ["4 bağlantı ve düğme metninden 1 tanesinde", "%75", "%70 ve altı sıfır"],
        thresholds={"zero_ratio": 0.5},
    ),
    ("E4", "page"): Case(
        [_page("<p>" + "masa " * 399 + "hta</p>")],
        ["400 kelimede 1 yazım ya da dil hatası", "1.000 kelimede 2.5", "10 ve üstü"],
        thresholds={
            "errors_per_1000_words_full": 2,
            "errors_per_1000_words_zero": 5,
        },
        ai={
            "content_review": {"language_issues": [{"kind": "spelling", "text": "hta"}]}
        },
    ),
    ("E5", "site"): Case(
        [_page('<a href="/iletisim">İletişim</a>')],
        ["3 maddeden 1'i sağlandı", "özel 404 sayfası yok"],
        site={"probes": Probes(custom_404=False)},
    ),
}
KEYS = sorted(CASES)


async def _evaluate(
    key: tuple[str, Scope], overrides: dict[str, JsonValue] | None = None
) -> RuleResult:
    rule_id, scope = key
    (rule,) = [r for r in registry.select(scope=scope) if r.id == rule_id]
    case = CASES[key]
    site = SiteSnapshot(
        site=SiteRef(host="example.com", start_url=URL), pages=case.pages, **case.site
    )
    params = {**load_profile().params[rule_id], **(overrides or {})}
    page = case.pages[0] if scope == "page" else None
    return await rule.evaluate(
        RuleContext(site=site, page=page, params=params, ai=case.ai)
    )


def test_every_registered_rule_has_a_case() -> None:
    registered = {
        (rule.id, rule.scope)
        for rule in registry.select()
        if type(rule).__module__.startswith("sitescope.core.rules.")
    }

    assert registered == set(CASES)


@pytest.mark.parametrize("key", KEYS, ids=lambda key: "-".join(key))
async def test_explanation_shows_the_measured_value_the_threshold_and_the_ratio(
    key: tuple[str, Scope],
) -> None:
    result = await _evaluate(key)

    assert result.status == "scored"
    assert result.ratio is not None
    assert result.measured
    for text in CASES[key].shows:
        assert text in result.explanation
    assert f"oran {result.ratio:.2f}" in result.explanation


def test_every_numeric_profile_threshold_is_exercised() -> None:
    """A threshold added to the profile needs a case that proves the rule reads it."""
    profile = {
        (rule_id, name)
        for rule_id, params in load_profile().params.items()
        for name, value in params.items()
        if isinstance(value, int | float)
    }
    exercised = {
        (rule_id, name)
        for (rule_id, _), case in CASES.items()
        for name in case.thresholds
    }
    # Not exercised here: the other end of a scale one case already moves, B1's
    # remaining length limits.
    waived = {
        ("A2", "full_ratio"),
        ("A3", "full_ratio"),
        ("C4", "full_ratio"),
        ("C5", "full_ratio"),
        ("D3", "full_ratio"),
        ("E2", "full_ratio"),
        ("E3", "full_ratio"),
        ("B1", "title_max"),
        ("B1", "description_min"),
        ("B1", "description_max"),
        ("B2", "broken_links_full_ratio"),
        ("B4", "tap_targets_full_ratio"),
        ("D4", "violations_full"),
        ("D5", "headers_full"),
    }

    assert profile - exercised == waived


@pytest.mark.parametrize(
    ("key", "name", "value"),
    [
        (key, name, value)
        for key in KEYS
        for name, value in CASES[key].thresholds.items()
    ],
    ids=lambda part: "-".join(part) if isinstance(part, tuple) else str(part),
)
async def test_changing_a_profile_threshold_changes_the_result(
    key: tuple[str, Scope], name: str, value: JsonValue
) -> None:
    assert name in load_profile().params[key[0]]
    default = await _evaluate(key)

    changed = await _evaluate(key, {name: value})

    assert changed.ratio != pytest.approx(default.ratio)
    assert changed.explanation != default.explanation
