"""Telling a bot protection page from the site's own page.

Such a page is only recognised, never worked around: a site that asks for proof of a
human visitor has said no to automated audits, and the audit stops there.
"""

import re
from collections.abc import Mapping

# What the audit says when it stops on such a page.
NOT_ALLOWED = "Bu site otomatik denetime izin vermiyor."

# Signs that only a challenge or block page carries; they count with any status code.
# shortcut: the lists come from the vendors' public pages and were not checked against
# live sites (tests never call real sites); extend them when a real audit shows a miss.
_HEADERS = {
    "cf-mitigated": {"challenge"},  # Cloudflare
    "x-amzn-waf-action": {"challenge", "captcha"},  # AWS WAF
}
_TITLES = {
    "just a moment...",  # Cloudflare
    "attention required! | cloudflare",
    "access to this page has been denied",  # HUMAN (PerimeterX)
    "sucuri website firewall - access denied",
}
_BODY_MARKERS = (
    "_cf_chl_opt",  # Cloudflare
    "px-captcha",  # HUMAN (PerimeterX)
    "captcha-delivery.com",  # DataDome
    "Incapsula incident ID",  # Imperva
)

# Protected sites send these on the pages they let through as well, so they count only
# together with a status code that refuses the visit.
_REFUSING_STATUSES = {403, 503}
_REFUSING_TITLES = {"access denied"}  # Akamai
_SCRIPT_MARKERS = ("/cdn-cgi/challenge-platform/", "_Incapsula_Resource")
_COOKIE_PREFIXES = (
    "__cf_bm",  # Cloudflare
    "cf_chl_",
    "_abck",  # Akamai
    "bm_sz",
    "datadome",
    "incap_ses_",  # Imperva
    "visid_incap_",
    "_px",  # HUMAN (PerimeterX)
)

_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def is_bot_challenge(status: int, headers: Mapping[str, str], html: str) -> bool:
    """Whether the main document is a bot protection page instead of the site's own."""
    sent = {name.lower(): value for name, value in headers.items()}
    found = _TITLE.search(html)
    title = " ".join(found.group(1).split()).lower() if found else ""
    if (
        any(sent.get(name, "").lower() in values for name, values in _HEADERS.items())
        or title in _TITLES
        or any(marker in html for marker in _BODY_MARKERS)
    ):
        return True
    if status not in _REFUSING_STATUSES:
        return False
    # Several Set-Cookie headers arrive joined, one per line.
    cookies = [
        line.split("=")[0].strip() for line in sent.get("set-cookie", "").splitlines()
    ]
    return (
        title in _REFUSING_TITLES
        or any(marker in html for marker in _SCRIPT_MARKERS)
        or any(name.startswith(_COOKIE_PREFIXES) for name in cookies)
    )
