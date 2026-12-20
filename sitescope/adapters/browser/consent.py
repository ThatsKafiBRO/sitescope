"""Dismissing a cookie consent dialog, so the page is collected the way a visitor sees it."""

# The note a snapshot carries when a consent dialog was found and stayed open.
NOT_DISMISSED = "consent dialog not dismissed"

# Accept buttons of widespread consent tools, tried first, in this order.
_SELECTORS = [
    "#onetrust-accept-btn-handler",  # OneTrust
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",  # Cookiebot
    "#didomi-notice-agree-button",  # Didomi
    "#truste-consent-button",  # TrustArc
    ".fc-cta-consent",  # Google consent messages
    ".cky-btn-accept",  # CookieYes
    "#cookie_action_close_header",  # GDPR Cookie Consent (WordPress)
    ".cc-allow",  # Osano Cookie Consent
    ".cc-dismiss",
]
# Button texts tried next, in this order, on buttons inside the dialog only: the same
# words on a button elsewhere on the page may submit a form.
_LABELS = [
    "Tümünü kabul et",
    "Hepsini kabul et",
    "Tüm çerezleri kabul et",
    "Çerezleri kabul et",
    "Kabul et",
    "Kabul ediyorum",
    "Anladım",
    "Tamam",
    "Accept all",
    "Accept all cookies",
    "Allow all",
    "Allow all cookies",
    "Accept cookies",
    "Accept",
    "I accept",
    "I agree",
    "Agree",
    "Got it",
    "OK",
]
# Time a dialog gets to close after a click before the next button is tried.
_CLOSE_PAUSE_MS = 300

DISMISS_ARGS = {"selectors": _SELECTORS, "labels": _LABELS, "pauseMs": _CLOSE_PAUSE_MS}

# Returns "none" when no dialog is shown, "dismissed" when a click closed it and "stuck"
# when it is still there. A dialog is a visible element named after cookies or consent
# that floats over the page; a footer link to the cookie policy is not one.
# shortcut: only the page's own document is searched, so a dialog whose buttons sit in a
# frame or a closed shadow root stays "stuck"; search frames when real audits show many.
DISMISS_CONSENT = """
async ({ selectors, labels, pauseMs }) => {
  const NAMED = /cookie|consent|gdpr|kvkk|çerez|cerez/i;
  const floats = (el) => {
    for (let node = el; node; node = node.parentElement) {
      if (node.matches("dialog, [role=dialog], [role=alertdialog]")) return true;
      if (["fixed", "sticky"].includes(getComputedStyle(node).position)) return true;
    }
    return false;
  };
  const shown = (el) => {
    const box = el.getBoundingClientRect();
    return (
      el.checkVisibility({ visibilityProperty: true, opacityProperty: true }) &&
      box.width > 0 && box.height > 0 && box.bottom > 0 && box.top < innerHeight
    );
  };
  const dialogs = () =>
    [...document.querySelectorAll("[id], [class], [aria-label]")].filter(
      (el) =>
        NAMED.test(
          [el.id, el.getAttribute("class"), el.getAttribute("aria-label")].join(" ")
        ) && shown(el) && floats(el)
    );
  // Upper and lower case of the Turkish i differ from the English ones; both fold to "i".
  const fold = (text) =>
    text.toLowerCase().replace(/\\u0307/g, "").replace(/ı/g, "i").replace(/\\s+/g, " ").trim();

  const open = dialogs();
  if (!open.length) return "none";
  const buttons = open.flatMap((dialog) => [
    ...dialog.querySelectorAll("button, [role=button], a, input[type=button], input[type=submit]"),
  ]);
  // textContent, not innerText: a style sheet may show the text in capitals.
  const text = (button) => fold(button.textContent || button.value || "");
  const candidates = [
    ...selectors.map((selector) => document.querySelector(selector)),
    ...labels.flatMap((label) => buttons.filter((button) => text(button) === fold(label))),
  ].filter((button) => button && shown(button));
  for (const button of new Set(candidates)) {
    button.click();
    await new Promise((resolve) => setTimeout(resolve, pauseMs));
    if (!dialogs().length) return "dismissed";
  }
  return "stuck";
}
"""
