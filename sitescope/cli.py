"""Command line entry: `sitescope audit <address>`."""

import asyncio
import sys
from typing import Annotated, get_args

import typer

from sitescope.core.models import AuditRequest, AuditResult, Category
from sitescope.core.rules import registry
from sitescope.main import StartPageUnavailable, build_engine

app = typer.Typer(help="Bir web sitesini denetler ve puan kartı üretir.")


@app.callback()
def main() -> None:
    # A callback keeps `audit` a subcommand while it is the only command.
    for stream in (sys.stdout, sys.stderr):
        # Turkish text must survive a pipe on a console with another code page.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


@app.command()
def audit(
    url: Annotated[str, typer.Argument(help="Denetlenecek adres (http ya da https).")],
    pages: Annotated[
        int, typer.Option("--pages", min=1, help="Denetlenecek sayfa sayısı.")
    ] = 1,
    as_json: Annotated[
        bool, typer.Option("--json", help="Sonucu JSON olarak yazar.")
    ] = False,
) -> None:
    """Adresi denetler ve puan kartını yazdırır."""
    if pages > 1:
        typer.echo("Not: bu sürüm yalnızca başlangıç sayfasını denetler.", err=True)
    request = AuditRequest(
        url=url, categories=list(get_args(Category)), viewport="mobile"
    )
    try:
        result = asyncio.run(build_engine().audit(request))
    except ValueError as error:
        typer.echo(f"Geçersiz adres: {error}", err=True)
        raise typer.Exit(2) from error
    except StartPageUnavailable as error:
        typer.echo(
            f"Başlangıç sayfası açılamadı ya da adres reddedildi: {error}", err=True
        )
        raise typer.Exit(1) from error
    typer.echo(result.model_dump_json(indent=2) if as_json else _table(result))


def _table(result: AuditResult) -> str:
    card = result.scorecard
    titles = {rule.id: rule.title for rule in registry.select()}
    lines = [
        f"SiteScope: {result.site.start_url}",
        f"Puan: {card.score:.1f} / {card.max_score:.1f}",
        "",
        f"{'Kural':<6}{'Başlık':<24}{'Durum':<16}{'Oran':>6}{'Puan':>7}{'Ağırlık':>9}",
    ]
    for rule in card.rules:
        ratio = "-" if rule.ratio is None else f"{rule.ratio:.2f}"
        lines.append(
            f"{rule.rule_id:<6}{titles.get(rule.rule_id, ''):<24}{rule.status:<16}"
            f"{ratio:>6}{rule.score:>7.1f}{rule.weight:>9.1f}"
        )
    if result.findings:
        lines += ["", "Bulgular:"]
    for finding in result.findings:
        evidence = finding.selector or finding.header or finding.resource_url
        lines.append(
            f"  [{finding.rule_id}] {finding.severity}: {finding.message} ({evidence})"
        )
    return "\n".join(lines)
