"""Collect the reference set: paragraphs and image text alternatives from the listed pages.

    python eval/collect.py

Reads eval/reference/sources.txt (one page per line: address, then its licence note) and writes
paragraphs.jsonl and alt_texts.jsonl next to it, with empty score fields for the two raters.
Pages are fetched one at a time and only where robots.txt allows it.
"""

import asyncio
from collections.abc import Iterable, Sequence
from itertools import zip_longest
from pathlib import Path, PurePosixPath
from typing import Literal
from urllib.parse import unquote, urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser, LexborNode

from sitescope.adapters.http.client import HttpxClient
from sitescope.config import Settings
from sitescope.core.crawl import robots_allows
from sitescope.core.models import Model
from sitescope.ports.http import Http

REFERENCE_DIR = Path(__file__).parent / "reference"
LIMIT = 50  # records of each kind, from the architecture document
# Tool settings, not measurements: skip menu-sized paragraphs, keep the context readable.
MIN_PARAGRAPH_CHARS = 200
MAX_CONTEXT_CHARS = 300
_MAX_PAGE_BYTES = 5_000_000


class Source(Model):
    url: str
    license: str


class _Record(Model):
    id: str
    source_url: str
    license: str


class ParagraphRecord(_Record):
    text: str
    # Readability, 0 (worst) to 3 (best); empty until a person rates it.
    score_melih: Literal[0, 1, 2, 3] | None = None
    score_yilmaz: Literal[0, 1, 2, 3] | None = None
    score_agreed: Literal[0, 1, 2, 3] | None = None


class AltTextRecord(_Record):
    alt: str
    context: str  # text around the image
    file_name: str
    # Is the text alternative adequate; empty until a person rates it.
    score_melih: bool | None = None
    score_yilmaz: bool | None = None
    score_agreed: bool | None = None


def read_sources(text: str) -> list[Source]:
    """One source per line: address, white space, licence note. A line starting with # is a comment."""
    sources = []
    for number, line in enumerate(text.splitlines(), start=1):
        parts = line.split(maxsplit=1)
        if not parts or parts[0].startswith("#"):
            continue
        if len(parts) < 2:
            raise ValueError(f"line {number}: no licence note after {parts[0]}")
        sources.append(Source(url=parts[0], license=parts[1].strip()))
    return sources


def _clean(text: str) -> str:
    return " ".join(text.split())


def extract_paragraphs(html: str, min_chars: int) -> list[str]:
    """Distinct paragraph texts of at least min_chars, in document order."""
    texts = (_clean(p.text()) for p in LexborHTMLParser(html).css("p"))
    return list(dict.fromkeys(text for text in texts if len(text) >= min_chars))


def _context(image: LexborNode) -> str:
    """Text of the nearest element around the image that has any; empty at the page level."""
    node = image.parent
    while node is not None and node.tag not in ("body", "html"):
        if text := _clean(node.text()):
            return text[:MAX_CONTEXT_CHARS]
        node = node.parent
    return ""


def extract_images(html: str) -> list[tuple[str, str, str]]:
    """Distinct (alt, context, file name) of images that have a text alternative to rate."""
    found = []
    for image in LexborHTMLParser(html).css("img[alt]"):
        alt = _clean(image.attributes.get("alt") or "")
        if alt:  # an empty alt marks a decorative image: nothing to rate
            path = urlsplit(image.attributes.get("src") or "").path
            found.append((alt, _context(image), PurePosixPath(unquote(path)).name))
    return list(dict.fromkeys(found))


def _in_turns[T](groups: Iterable[list[T]], limit: int) -> list[T]:
    """One item from each source in turn, so no single page fills the set."""
    turns = zip_longest(*groups)
    return [item for turn in turns for item in turn if item is not None][:limit]


async def collect(
    http: Http, sources: Sequence[Source], limit: int, min_chars: int
) -> tuple[list[ParagraphRecord], list[AltTextRecord], list[tuple[str, str]]]:
    """Paragraph records, alt text records and the (address, reason) of every skipped source."""
    paragraphs: list[list[tuple[Source, str]]] = []
    images: list[list[tuple[Source, tuple[str, str, str]]]] = []
    skipped: list[tuple[str, str]] = []
    for source in sources:  # one request at a time
        robots = await http.get_text(
            urljoin(source.url, "/robots.txt"), _MAX_PAGE_BYTES
        )
        robots_txt = robots.text if robots and robots.status == 200 else None
        if not robots_allows(robots_txt, source.url):
            skipped.append((source.url, "robots.txt does not allow it"))
            continue
        page = await http.get_text(source.url, _MAX_PAGE_BYTES)
        if page is None or page.status != 200:
            skipped.append((source.url, "no page (refused, unreachable or not 200)"))
            continue
        if urlsplit(page.final_url).netloc != urlsplit(source.url).netloc:
            # Its robots.txt was not read; the final address can be listed instead.
            skipped.append((source.url, f"redirects to another host: {page.final_url}"))
            continue
        paragraphs.append(
            [(source, text) for text in extract_paragraphs(page.text, min_chars)]
        )
        images.append([(source, image) for image in extract_images(page.text)])
    paragraph_records = [
        ParagraphRecord(
            id=f"p{number:02}", source_url=source.url, license=source.license, text=text
        )
        for number, (source, text) in enumerate(_in_turns(paragraphs, limit), start=1)
    ]
    alt_records = [
        AltTextRecord(
            id=f"a{number:02}",
            source_url=source.url,
            license=source.license,
            alt=alt,
            context=context,
            file_name=file_name,
        )
        for number, (source, (alt, context, file_name)) in enumerate(
            _in_turns(images, limit), start=1
        )
    ]
    return paragraph_records, alt_records, skipped


def write_jsonl(path: Path, records: Iterable[Model]) -> None:
    """One JSON object per line; an existing file may hold human scores and is never replaced."""
    with path.open("x", encoding="utf-8", newline="\n") as file:
        file.writelines(record.model_dump_json() + "\n" for record in records)


def main() -> None:
    sources_file = REFERENCE_DIR / "sources.txt"
    sources = read_sources(sources_file.read_text(encoding="utf-8"))
    if not sources:
        raise SystemExit(f"{sources_file} lists no pages yet")
    targets = [REFERENCE_DIR / "paragraphs.jsonl", REFERENCE_DIR / "alt_texts.jsonl"]
    if existing := [str(path) for path in targets if path.exists()]:
        raise SystemExit(f"not overwriting (may hold scores): {', '.join(existing)}")
    http = HttpxClient(Settings().page_timeout_seconds)
    paragraphs, alt_texts, skipped = asyncio.run(
        collect(http, sources, LIMIT, MIN_PARAGRAPH_CHARS)
    )
    for url, reason in skipped:
        print(f"skipped: {url} ({reason})")
    write_jsonl(targets[0], paragraphs)
    write_jsonl(targets[1], alt_texts)
    print(f"paragraphs: {len(paragraphs)} of {LIMIT}")
    print(f"alt_texts: {len(alt_texts)} of {LIMIT}")
    if len(paragraphs) < LIMIT or len(alt_texts) < LIMIT:
        print("not full: add pages to sources.txt, delete both files and run again")


if __name__ == "__main__":
    main()
