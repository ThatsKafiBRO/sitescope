"""What the report says, apart from how it is written out.

Five sections, in this order: scope and view, score card, findings by category,
fix plan, method and limits. Every string that comes from an audited page or a
model is plain text here; the two writers escape it for their own format.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from sitescope.core.models import AuditResult, Category, RuleStatus
from sitescope.core.rules import registry

CATEGORY_NAMES: dict[Category, str] = {
    "A": "Erişilebilirlik",
    "B": "SEO",
    "C": "Performans",
    "D": "Güvenlik",
    "E": "İçerik",
}
_VIEWPORT_NAMES = {"mobile": "Mobil", "desktop": "Masaüstü"}
_SEVERITY_NAMES = {
    "critical": "Kritik",
    "serious": "Ciddi",
    "moderate": "Orta",
    "minor": "Düşük",
}
_STATUS_NAMES: dict[RuleStatus, str] = {
    "scored": "Puanlandı",
    "not_applicable": "Uygulanamaz",
    "error": "Hata",
}
# The names the fix plan and the usage summary are stored under in the AI outputs.
_FIX_PLAN = "fix_plan"
_USAGE = "usage"
_PAGESPEED_RULES = ("C1", "C2")
_PERFORMANCE: Category = "C"


@dataclass(frozen=True)
class Heading:
    text: str


@dataclass(frozen=True)
class Bullets:
    items: list[str]


@dataclass(frozen=True)
class Table:
    head: tuple[str, ...]
    rows: Sequence[tuple[str, ...]]


@dataclass(frozen=True)
class Code:
    text: str


Block = str | Heading | Bullets | Table | Code  # a plain string is a paragraph


@dataclass(frozen=True)
class Section:
    title: str
    blocks: list[Block]


# The stored AI outputs, as far as the report reads them; other keys are ignored.
class _FixItem(BaseModel):
    priority: int
    rule_id: str
    title: str
    steps: str
    example_code: str = ""


class _MetaDescription(BaseModel):
    url: str
    description: str


class _FixPlan(BaseModel):
    items: list[_FixItem] = []
    meta_descriptions: list[_MetaDescription] = []


class _Usage(BaseModel):
    models: list[str] = []


def number(value: float) -> str:
    """Turkish decimal comma, one decimal at most, no trailing zero."""
    return f"{round(value, 1):g}".replace(".", ",")


def _out_of(score: float, max_score: float) -> str:
    return f"{number(score)} / {number(max_score)}"


def title(result: AuditResult) -> str:
    return f"SiteScope denetim raporu: {result.site.host}"


def sections(result: AuditResult) -> list[Section]:
    return [
        Section("Kapsam ve görünüm", _scope(result)),
        Section("Puan kartı", _score_card(result)),
        Section("Kategori bulguları", _findings(result)),
        Section("Düzeltme planı", _fix_plan(result)),
        Section("Yöntem ve sınırlar", _method(result)),
    ]


def _is_partial(result: AuditResult) -> bool:
    return set(result.request.categories) != set(CATEGORY_NAMES)


def _scope(result: AuditResult) -> list[Block]:
    chosen = ", ".join(CATEGORY_NAMES[c] for c in result.request.categories)
    kind = "kısmi denetim" if _is_partial(result) else "tam denetim"
    audited = len(result.scorecard.pages)
    return [
        Bullets(
            [
                f"Site: {result.site.host}",
                f"Başlangıç adresi: {result.site.start_url}",
                f"Kapsam: {chosen} ({kind})",
                f"Görünüm: {_VIEWPORT_NAMES[result.request.viewport]}",
                f"Denetlenen sayfa: {audited} / {len(result.plan.pages)}",
            ]
        )
    ]


def _score_card(result: AuditResult) -> list[Block]:
    card = result.scorecard
    # A partial audit is not a site score: only the category scores are shown.
    total = (
        "Kısmi denetim site puanı olarak gösterilmez; "
        "yalnızca seçilen kategorilerin puanları verilir."
        if _is_partial(result)
        else f"Toplam puan: {_out_of(card.score, card.max_score)}"
    )
    scores = {page.url: page for page in card.pages}
    pages = []
    for url in result.plan.pages:
        page = scores.get(url)
        pages.append(
            (
                url,
                _out_of(page.score, page.max_score) if page else "Atlandı",
                " ".join(result.page_notes.get(url, [])),
            )
        )
    return [
        total,
        Table(
            ("Kategori", "Puan"),
            [
                (CATEGORY_NAMES[c.category], _out_of(c.score, c.max_score))
                for c in card.categories
            ],
        ),
        Table(("Sayfa", "Puan", "Not"), pages),
    ]


def _findings(result: AuditResult) -> list[Block]:
    registry.load_rules()
    titles = {rule.id: rule.title for rule in registry.select()}
    blocks: list[Block] = []
    for category in result.request.categories:
        # A catalogue rule id starts with its category letter.
        rules = [r for r in result.scorecard.rules if r.rule_id[0] == category]
        found = [f for f in result.findings if f.rule_id[0] == category]
        blocks.append(Heading(CATEGORY_NAMES[category]))
        blocks.append(
            Table(
                ("Kural", "Durum", "Puan"),
                [
                    (
                        f"{r.rule_id} {titles.get(r.rule_id, '')}".strip(),
                        _STATUS_NAMES[r.status],
                        _out_of(r.score, r.weight) if r.status == "scored" else "–",
                    )
                    for r in rules
                ],
            )
        )
        if not found:
            blocks.append("Bu kategoride bulgu yok.")
            continue
        blocks.append(
            Table(
                ("Kural", "Önem", "Sayfa", "Bulgu", "Kanıt", "Kod"),
                [
                    (
                        f.rule_id,
                        _SEVERITY_NAMES[f.severity],
                        f.page_url,
                        f.message,
                        f.selector or f.header or f.resource_url or "",
                        f.snippet or "",
                    )
                    for f in found
                ],
            )
        )
    return blocks


def _fix_plan(result: AuditResult) -> list[Block]:
    try:
        plan = _FixPlan.model_validate(result.ai_outputs.get(_FIX_PLAN) or {})
    except ValidationError:  # stored in a shape this version does not read
        plan = _FixPlan()
    if not plan.items and not plan.meta_descriptions:
        return ["Bu denetimde düzeltme planı üretilmedi."]
    gains = {r.rule_id: r.weight - r.score for r in result.scorecard.rules}
    blocks: list[Block] = [
        "Yapay zekâ önerisidir; sıra, her kuralın geri kazandırabileceği puana göredir."
    ]
    for item in plan.items:
        gain = (
            f" · Beklenen kazanç: en çok {number(gains[item.rule_id])} puan"
            if item.rule_id in gains
            else ""
        )
        blocks += [
            Heading(f"{item.priority}. {item.title}"),
            f"Kural: {item.rule_id}{gain}",
            item.steps,
        ]
        if item.example_code:
            blocks.append(Code(item.example_code))
    if plan.meta_descriptions:
        blocks += [
            Heading("Önerilen meta açıklamaları"),
            Table(
                ("Sayfa", "Açıklama"),
                [(d.url, d.description) for d in plan.meta_descriptions],
            ),
        ]
    return blocks


def _models(result: AuditResult) -> str:
    try:
        models = _Usage.model_validate(result.ai_outputs.get(_USAGE) or {}).models
    except ValidationError:
        models = []
    return ", ".join(models) or "bu denetimde kaydedilmedi"


def _pagespeed(result: AuditResult) -> str:
    if _PERFORMANCE not in result.request.categories:
        return "Performans kapsamda olmadığı için PageSpeed çağrılmadı."
    measured = any(
        rule.rule_id in _PAGESPEED_RULES and rule.status == "scored"
        for rule in result.scorecard.rules
    )
    if measured:
        return (
            "PageSpeed ölçümü alındı; C1 ve C2 yalnızca ölçülen sayfalar "
            "üzerinden puanlandı."
        )
    return "PageSpeed ölçümü alınamadı; C1 ve C2 uygulanamaz sayıldı."


def _method(result: AuditResult) -> list[Block]:
    versions = ", ".join(f"{name} {value}" for name, value in result.versions.items())
    return [
        Bullets(
            [
                "Denetim her sayfanın açılış hâlini kapsar.",
                "Tıklamayla ortaya çıkan menü, sekme ve pencereler denetlenmez.",
                "Sayfalar tarayıcıda sırayla açılır; robots.txt kurallarına uyulur.",
                "Uygulanamayan kuralların ağırlığı en yüksek puandan düşülür.",
                f"Kullanılan model: {_models(result)}",
                f"PageSpeed durumu: {_pagespeed(result)}",
                f"Sürümler: {versions}",
            ]
        )
    ]
