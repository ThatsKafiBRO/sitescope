"""Data model shared by collection, rules, scoring and the result views."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

Category = Literal["A", "B", "C", "D", "E"]
Viewport = Literal["mobile", "desktop"]
Severity = Literal["critical", "serious", "moderate", "minor"]
RuleStatus = Literal["scored", "not_applicable", "error"]
# What went short while a page was collected; the page is still scored.
CollectionNote = Literal["partial_load", "consent_not_dismissed"]


class Model(BaseModel):
    # Unknown keys are a contract break between roles, not something to drop silently.
    model_config = ConfigDict(extra="forbid")


class SiteRef(Model):
    """Normalised host (lower case, no leading www.) and the start address."""

    host: str
    start_url: str


class CrawlPlan(Model):
    """Pages to audit, in visiting order, and the robots rules they obey."""

    pages: list[str]
    robots_txt: str | None = None


class AxeViolation(Model):
    rule: str
    impact: Severity | None = None
    selector: str
    snippet: str | None = None


class PerfMetrics(Model):
    lcp_ms: float | None = None
    cls: float | None = None
    tbt_ms: float | None = None


class Resource(Model):
    url: str
    type: str
    size_bytes: int | None = None
    headers: dict[str, str] = {}


class Cookie(Model):
    name: str
    secure: bool
    http_only: bool
    same_site: str | None = None


class TapTarget(Model):
    """A link, button or form field as the page shows it, in CSS pixels."""

    selector: str
    width: float
    height: float


class ShownImage(Model):
    """An img element as the page shows it."""

    url: str  # the file the browser chose for it
    natural_width: float  # of the file, in CSS pixels; 0 when it did not load
    shown_width: float  # in CSS pixels; 0 when the element is not shown
    below_first_screen: bool
    lazy: bool  # loading="lazy"


class FocusCheck(Model):
    """An element the Tab key reached, and whether it then looked different: its
    outline, shadow, border or background changed."""

    selector: str
    indicator: bool


class PageSnapshot(Model):
    """Everything collected for one page.

    Fields a plain HTTP fetch can fill are required. Browser-only fields stay
    None until a browser collected them; an empty list means "collected, none".
    """

    url: str
    final_url: str
    status: int
    redirect_chain: list[str]
    headers: dict[str, str]
    html: str

    axe_violations: list[AxeViolation] | None = None
    perf: PerfMetrics | None = None
    resources: list[Resource] | None = None
    cookies: list[Cookie] | None = None
    console_errors: list[str] | None = None
    # How far the page is wider than the screen, in CSS pixels; 0 when it fits.
    overflow_px: float | None = None
    # The visible links, buttons and form fields; links inside a text are left out.
    tap_targets: list[TapTarget] | None = None
    # The img elements that show a file from the network; CSS backgrounds are not
    # among them.
    images: list[ShownImage] | None = None
    # The first elements the Tab key reached, in that order; empty when it reached
    # none.
    focus_checks: list[FocusCheck] | None = None
    notes: list[CollectionNote] = []


class LinkCheck(Model):
    url: str
    status: int | None  # None: no response


class Probes(Model):
    """Site-wide plain HTTP probes; None means the probe did not run."""

    https_redirect: bool | None = None
    certificate_valid: bool | None = None
    custom_404: bool | None = None


class SiteSnapshot(Model):
    """The page snapshots plus what is collected once per site."""

    site: SiteRef
    pages: list[PageSnapshot]
    sitemap_urls: list[str] | None = None
    robots_txt_found: bool | None = None  # None: the request got no response
    link_checks: list[LinkCheck] | None = None
    probes: Probes | None = None
    pagespeed: dict[str, PerfMetrics] = {}  # keyed by page url


class Finding(Model):
    rule_id: str
    severity: Severity
    page_url: str
    message: str
    selector: str | None = None
    header: str | None = None
    resource_url: str | None = None
    snippet: str | None = None

    @model_validator(mode="after")
    def _require_evidence(self) -> Self:
        evidence = (self.selector, self.header, self.resource_url)
        if not any(e and e.strip() for e in evidence):
            raise ValueError(
                "a finding needs evidence: a selector, a header or a resource url"
            )
        return self


class RuleResult(Model):
    rule_id: str
    page_url: str | None  # None for site-scoped rules
    status: RuleStatus
    ratio: float | None = Field(ge=0.0, le=1.0)
    measured: dict[str, float]
    explanation: str
    findings: list[Finding]

    @model_validator(mode="after")
    def _ratio_matches_status(self) -> Self:
        if (self.status == "scored") != (self.ratio is not None):
            raise ValueError("ratio is required when scored and must be None otherwise")
        return self


class RuleExplanation(Model):
    """How one rule result was worked out, in the rule's own words."""

    rule_id: str
    page_url: str | None  # None for site-scoped rules
    explanation: str


class RuleScore(Model):
    rule_id: str
    status: RuleStatus
    ratio: float | None = Field(ge=0.0, le=1.0)
    weight: float
    score: float


class CategoryScore(Model):
    category: Category
    score: float
    max_score: float


class PageScore(Model):
    url: str
    score: float
    max_score: float


class ScoreCard(Model):
    score: float
    max_score: float  # highest measurable score: not-applicable weights removed
    categories: list[CategoryScore]
    rules: list[RuleScore]
    pages: list[PageScore]


class AuditRequest(Model):
    url: str
    categories: list[Category]
    viewport: Viewport
    group_id: str | None = None  # shared by the two linked audits of both views


class AuditResult(Model):
    request: AuditRequest
    site: SiteRef
    plan: CrawlPlan
    scorecard: ScoreCard
    findings: list[Finding]
    # Empty in results stored before the field existed.
    explanations: list[RuleExplanation] = []
    # Keyed by page url: why a planned page was skipped, or what went short while
    # it was collected. Empty in results stored before the field existed.
    page_notes: dict[str, list[str]] = {}
    ai_outputs: dict[str, JsonValue] = {}  # keyed by AI task name
    versions: dict[str, str]  # engine, profile, prompt versions
