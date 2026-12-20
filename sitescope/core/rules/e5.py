"""E5: contact information, privacy policy link and custom 404, as three items.

Contact information is an address to write to or call (mailto, tel) or a link
to a contact page; the privacy policy is a link that names it. Both are looked
for in the links of every audited page. The custom 404 page is the probe's
result. An item nothing measured stays in the count as unsatisfied.
"""

from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, RuleResult
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.d1 import CheckedItem, checked_items_result
from sitescope.core.rules.e3 import fold
from sitescope.core.rules.registry import register

_CONTACT_SCHEMES = ("mailto:", "tel:")
# Looked for in the folded link text and address.
_CONTACT_WORDS = tuple(
    fold(w) for w in ("iletişim", "iletisim", "contact", "bize ulaşın")
)
_PRIVACY_WORDS = tuple(fold(w) for w in ("gizlilik", "privacy", "kvkk", "kişisel veri"))


@register
class E5:
    id = "E5"
    title = "Güven unsurları"
    category: Category = "E"
    scope: Scope = "site"
    needs = frozenset({Need.DOM, Need.PROBES})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        site = ctx.site
        contact: bool | None = None
        privacy: bool | None = None
        if site.pages:
            contact = privacy = False
            for page in site.pages:
                for link in LexborHTMLParser(page.html).css("a[href]"):
                    href = (link.attributes.get("href") or "").strip()
                    words = fold(f"{link.text()} {href}")
                    contact = (
                        contact
                        or href.lower().startswith(_CONTACT_SCHEMES)
                        or any(word in words for word in _CONTACT_WORDS)
                    )
                    privacy = privacy or any(word in words for word in _PRIVACY_WORDS)
        start_url = site.site.start_url
        items: list[CheckedItem] = [
            (
                "iletişim bilgisi",
                contact,
                "var",
                "yok",
                "moderate",
                "Sayfalarda e-posta, telefon ya da iletişim sayfası bağlantısı yok.",
                {
                    "selector": 'a[href^="mailto:"], a[href^="tel:"], '
                    'a[href*="iletisim"]'
                },
            ),
            (
                "gizlilik politikası bağlantısı",
                privacy,
                "var",
                "yok",
                "moderate",
                "Sayfalarda gizlilik politikasına giden bağlantı yok.",
                {"selector": 'a[href*="gizlilik"]'},
            ),
            (
                "özel 404 sayfası",
                site.probes.custom_404 if site.probes else None,
                "var",
                "yok",
                "minor",
                "Olmayan bir adres, yol gösteren özel bir 404 sayfasıyla yanıtlanmıyor.",
                {"resource_url": start_url},
            ),
        ]
        return checked_items_result(self.id, start_url, items)
