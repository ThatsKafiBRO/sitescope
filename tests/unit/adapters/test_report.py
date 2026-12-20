"""The Markdown and PDF report: scope and view first, then the score card, the
findings, the fix plan and the method; and both endpoints in the real application."""

from pathlib import Path

from fastapi.testclient import TestClient

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.report import markdown, pdf
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.core.models import AuditResult, Finding, RuleScore
from sitescope.main import build_app

FIXTURES = Path(__file__).parents[2] / "fixtures"
SAMPLE = AuditResult.model_validate_json(
    (FIXTURES / "sample_audit_result.json").read_text(encoding="utf-8")
)
SECTIONS = [
    "Kapsam ve görünüm",
    "Puan kartı",
    "Kategori bulguları",
    "Düzeltme planı",
    "Yöntem ve sınırlar",
]
PLAN = {
    "items": [
        {
            "priority": 1,
            "rule_id": "A1",
            "title": "Görsellere metin ekleyin",
            "steps": "Her görsele alt yazın.",
            "example_code": '<img src="a.png" alt="Kampanya">\n```',
        }
    ],
    "meta_descriptions": [
        {"url": "https://www.example.com/", "description": "Örnek özet."}
    ],
}


def _with(**changes: object) -> AuditResult:
    return SAMPLE.model_copy(update=changes)


def _section(report: str, title: str) -> str:
    return report.split(f"## {title}\n")[1].split("\n## ")[0]


def _c_rule(status: str) -> RuleScore:
    scored = status == "scored"
    return RuleScore(
        rule_id="C1",
        status=status,  # type: ignore[arg-type]
        ratio=1.0 if scored else None,
        weight=5,
        score=5 if scored else 0,
    )


def test_markdown_sections_come_in_order_with_scope_and_view_first() -> None:
    report = markdown.render(SAMPLE)

    titles = [line[3:] for line in report.splitlines() if line.startswith("## ")]
    assert titles == SECTIONS
    first = _section(report, "Kapsam ve görünüm")
    assert "Erişilebilirlik, SEO, Güvenlik" in first
    assert "Mobil" in first
    assert "example.com" in first
    assert "2 / 2" in first  # pages audited of those planned


def test_a_partial_audit_shows_no_site_total() -> None:
    card = _section(markdown.render(SAMPLE), "Puan kartı")
    assert "Toplam puan" not in card
    assert "2,5 / 5" in card  # a category score, with the decimal comma

    everything = SAMPLE.request.model_copy(
        update={"categories": ["A", "B", "C", "D", "E"]}
    )
    full = _section(markdown.render(_with(request=everything)), "Puan kartı")
    assert "Toplam puan: 10 / 15" in full


def test_findings_are_listed_under_their_category_with_the_evidence() -> None:
    findings = _section(markdown.render(SAMPLE), "Kategori bulguları")
    assert "### Erişilebilirlik" in findings
    assert "Ciddi" in findings
    assert "main > img:nth-of-type(2)" in findings.replace("\\", "")
    assert "### Performans" not in findings  # not in the scope


def test_page_text_cannot_write_markdown_into_the_report() -> None:
    planted = Finding(
        rule_id="A1",
        severity="minor",
        page_url="https://www.example.com/",
        message="a | b [tıkla](http://evil.test)\n## Sahte başlık",
        selector="img",
    )
    report = markdown.render(_with(findings=[planted]))

    assert "[tıkla](http://evil.test)" not in report
    assert "\n## Sahte başlık" not in report
    assert "a \\| b" in report


def test_the_fix_plan_is_printed_with_its_code_fenced() -> None:
    plan = _section(
        markdown.render(_with(ai_outputs={"fix_plan": PLAN})), "Düzeltme planı"
    )
    assert "### 1. Görsellere metin ekleyin" in plan
    assert "Her görsele alt yazın" in plan
    # The fence is longer than the backticks inside the code.
    assert '````\n<img src="a.png" alt="Kampanya">\n```\n````' in plan
    assert "Örnek özet" in plan

    none = _section(markdown.render(SAMPLE), "Düzeltme planı")
    assert "üretilmedi" in none


def test_the_method_names_the_limits_the_model_and_pagespeed() -> None:
    usage = {"usage": {"models": ["gemini-x"], "calls": 2}}
    method = _section(markdown.render(_with(ai_outputs=usage)), "Yöntem ve sınırlar")

    assert "açılış hâli" in method
    assert "Tıklamayla" in method
    assert "gemini-x" in method.replace("\\", "")
    assert "PageSpeed çağrılmadı" in method  # performance is not in the scope

    assert "kaydedilmedi" in _section(markdown.render(SAMPLE), "Yöntem ve sınırlar")


def test_the_pagespeed_line_follows_the_duration_rules() -> None:
    request = SAMPLE.request.model_copy(update={"categories": ["C"]})

    def method(status: str) -> str:
        card = SAMPLE.scorecard.model_copy(update={"rules": [_c_rule(status)]})
        report = markdown.render(_with(request=request, scorecard=card))
        return _section(report, "Yöntem ve sınırlar")

    assert "PageSpeed ölçümü alındı" in method("scored")
    assert "PageSpeed ölçümü alınamadı" in method("not_applicable")


def test_the_pdf_html_has_the_same_sections_and_escapes_page_text() -> None:
    planted = Finding(
        rule_id="A1",
        severity="minor",
        page_url="https://www.example.com/",
        message="<script>alert(1)</script>",
        selector="img",
    )
    html = pdf.html(_with(findings=[planted]))

    assert [html.index(f"<h2>{title}</h2>") for title in SECTIONS] == sorted(
        html.index(f"<h2>{title}</h2>") for title in SECTIONS
    )
    assert "<script" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert '<html lang="tr">' in html


def test_the_pdf_html_shows_fix_plan_code_as_text() -> None:
    html = pdf.html(_with(ai_outputs={"fix_plan": PLAN}))

    assert "<pre>&lt;img src=&quot;a.png&quot; alt=&quot;Kampanya&quot;&gt;" in html
    assert "<img" not in html


def test_stored_ai_outputs_in_an_unknown_shape_do_not_break_the_report() -> None:
    stored = {"fix_plan": {"items": "eski biçim"}, "usage": {"models": "gemini-x"}}
    report = markdown.render(_with(ai_outputs=stored))

    assert "üretilmedi" in _section(report, "Düzeltme planı")
    assert "kaydedilmedi" in _section(report, "Yöntem ve sınırlar")


async def test_the_pdf_is_printed_by_the_browser_from_the_report_html() -> None:
    class Printing(FakeBrowser):
        def __init__(self) -> None:
            super().__init__(FIXTURES / "snapshots")
            self.printed: list[str] = []

        async def render_pdf(self, html: str) -> bytes:
            self.printed.append(html)
            return await super().render_pdf(html)

    browser = Printing()
    document = await pdf.render(SAMPLE, browser.render_pdf)

    assert document.startswith(b"%PDF")
    assert browser.printed == [pdf.html(SAMPLE)]


class _Recording(FakeBrowser):
    def __init__(self) -> None:
        super().__init__(FIXTURES / "snapshots")
        self.printed: list[str] = []

    async def render_pdf(self, html: str) -> bytes:
        self.printed.append(html)
        return await super().render_pdf(html)


class _Broken(FakeBrowser):
    async def render_pdf(self, html: str) -> bytes:
        raise ConnectionError("the browser went away")


def _audited(client: TestClient) -> str:
    request = {
        "url": "http://flawed.test",
        "categories": ["B", "D"],
        "viewport": "desktop",
    }
    audit_id: str = client.post("/api/audits", json=request).json()["id"]
    client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
    return audit_id


def test_the_application_serves_both_reports_of_a_finished_audit() -> None:
    browser = _Recording()
    app = build_app(
        Settings(_env_file=None),
        browser=browser,
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    with TestClient(app) as client:
        audit_id = _audited(client)
        md = client.get(f"/api/audits/{audit_id}/report.md")
        printed = client.get(f"/api/audits/{audit_id}/report.pdf")
        missing = [
            client.get(f"/api/audits/yok/report.{kind}").status_code
            for kind in ("md", "pdf")
        ]

    assert md.status_code == 200
    assert md.headers["content-type"] == "text/markdown; charset=utf-8"
    # The choices of the request reach the report's first section.
    first = _section(md.text, "Kapsam ve görünüm")
    assert "SEO, Güvenlik" in first
    assert "Masaüstü" in first
    assert "flawed.test" in first

    assert printed.status_code == 200
    assert printed.headers["content-type"] == "application/pdf"
    assert printed.content.startswith(b"%PDF")
    [html] = browser.printed  # printed by the browser, through the audits' line
    assert "<h2>Kapsam ve görünüm</h2>" in html
    assert "Masaüstü" in html

    assert missing == [404, 404]


def test_a_pdf_the_browser_cannot_print_is_answered_as_unavailable() -> None:
    app = build_app(
        Settings(_env_file=None),
        browser=_Broken(FIXTURES / "snapshots"),
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        answer = client.get(f"/api/audits/{_audited(client)}/report.pdf")

    assert answer.status_code == 503
    assert answer.json()["detail"] == "Rapor şu anda üretilemiyor."
