"""Score the reference set with Gemini and Claude and measure agreement with the human scores.

    python eval/run.py                  # both models
    python eval/run.py --model gemini --pause 10

Makes real calls (Claude is paid); the keys and model names come from .env. Reads
eval/reference/paragraphs.jsonl and alt_texts.jsonl, compares each model score with
the agreed human score and writes eval/results/<model>-<date>.jsonl, one record a line.
The calls are the audit's own: the same prompts, group size and answer validation.
"""

import argparse
import asyncio
import json
from collections.abc import Sequence
from datetime import date
from itertools import batched
from pathlib import Path
from typing import Any, Literal

from agreement import agreement
from collect import REFERENCE_DIR, AltTextRecord, ParagraphRecord

from sitescope.app.tasks import alt_review, content_review
from sitescope.config import Settings
from sitescope.main import _CONTENT_REVIEW_GROUP_PAGES as GROUP  # records in one call
from sitescope.main import build_llm
from sitescope.ports.llm import LLMClient, LLMUnavailable

RESULTS_DIR = Path(__file__).parent / "results"
TARGET = 0.70  # exact agreement, from the architecture document

Kind = Literal["paragraph", "alt_text"]
_PROMPT_VERSIONS = {
    "paragraph": content_review.PROMPT_VERSION,
    "alt_text": alt_review.PROMPT_VERSION,
}


def read_reference[R: (ParagraphRecord, AltTextRecord)](
    path: Path, record: type[R]
) -> list[R]:
    """The records of a reference file; one without an agreed score is an error."""
    lines = path.read_text(encoding="utf-8").splitlines()
    records = [record.model_validate_json(line) for line in lines if line.strip()]
    if not records:
        raise ValueError(f"{path.name}: no records")
    if unrated := [r.id for r in records if r.score_agreed is None]:
        raise ValueError(
            f"{path.name}: records without an agreed score: {', '.join(unrated)}"
        )
    return records


async def _readability(client: LLMClient, group: Sequence[Any]) -> list[Any]:
    pages = [
        content_review.ContentReviewInput(url=record.source_url, text=record.text)
        for record in group
    ]
    task = content_review.build_group_task(
        content_review.ContentReviewGroupInput(pages=pages)
    )
    reviews = (await client.run(task)).reviews
    if len(reviews) != len(group):
        raise LLMUnavailable("not one review for each paragraph")
    return [review.readability_score for review in reviews]


async def _adequacy(client: LLMClient, group: Sequence[Any]) -> list[Any]:
    images = [
        alt_review.ImageAlt(
            file_name=record.file_name, alt=record.alt, context=record.context
        )
        for record in group
    ]
    task = alt_review.build_task(alt_review.AltReviewInput(images=images))
    reviews = (await client.run(task)).reviews
    if sorted(review.index for review in reviews) != list(range(len(group))):
        raise LLMUnavailable("not one verdict for each text alternative")
    verdicts = {review.index: review.adequate for review in reviews}
    return [verdicts[index] for index in range(len(group))]


async def score(
    client: LLMClient,
    kind: Kind,
    records: Sequence[ParagraphRecord | AltTextRecord],
    model: str,
    pause: float,
) -> list[dict[str, Any]]:
    """One row for each record: the human score and the model's, None if unanswered."""
    ask = _readability if kind == "paragraph" else _adequacy
    rows = []
    for group in batched(records, GROUP):
        try:
            scores = await ask(client, group)
        except LLMUnavailable as error:
            # The error type only: the message may quote the provider's answer.
            print(f"unanswered: {group[0].id}..{group[-1].id} ({type(error).__name__})")
            scores = [None] * len(group)
        rows += [
            {
                "id": record.id,
                "kind": kind,
                "model": model,
                "prompt_version": _PROMPT_VERSIONS[kind],
                "human": record.score_agreed,
                "model_score": model_score,
            }
            for record, model_score in zip(group, scores)
        ]
        await asyncio.sleep(pause)  # room for a per-minute limit of the provider
    return rows


def summarize(rows: Sequence[dict[str, Any]]) -> list[str]:
    """One line for each kind of record: agreement of the model with the human score."""
    lines = []
    for kind in dict.fromkeys(row["kind"] for row in rows):
        of_kind = [row for row in rows if row["kind"] == kind]
        answered = [row for row in of_kind if row["model_score"] is not None]
        line = f"{kind}: records {len(of_kind)}, answered {len(answered)}, "
        if not answered:
            lines.append(line + "not measured")
            continue
        exact, kappa = agreement(
            [row["human"] for row in answered],
            [row["model_score"] for row in answered],
        )
        lines.append(
            line + f"exact_agreement {exact:.3f}, "
            f"cohen_kappa {'undefined' if kappa is None else f'{kappa:.3f}'}, "
            f"target {TARGET:.2f} {'met' if exact >= TARGET else 'missed'}"
        )
    return lines


async def run(
    client: LLMClient,
    model: str,
    paragraphs: Sequence[ParagraphRecord],
    alt_texts: Sequence[AltTextRecord],
    results_dir: Path,
    today: date,
    pause: float,
) -> None:
    """Score both files with one model, write its result file and print the summary."""
    target = results_dir / f"{model}-{today.isoformat()}.jsonl"
    if target.exists():  # checked before any call: a measurement is never replaced
        print(f"skipped {model}: {target} is already there")
        return
    rows = await score(client, "paragraph", paragraphs, model, pause)
    rows += await score(client, "alt_text", alt_texts, model, pause)
    if all(row["model_score"] is None for row in rows):
        print(f"{model}: no record was answered; nothing written")
        return
    results_dir.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8", newline="\n") as file:
        file.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    print(f"{model}: wrote {target}")
    for line in summarize(rows):
        print(f"{model}: {line}")


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--model", choices=["gemini", "claude"], help="default: both")
    parser.add_argument(
        "--pause", type=float, default=0, help="seconds to wait after each call"
    )
    args = parser.parse_args(argv)
    try:
        paragraphs = read_reference(REFERENCE_DIR / "paragraphs.jsonl", ParagraphRecord)
        alt_texts = read_reference(REFERENCE_DIR / "alt_texts.jsonl", AltTextRecord)
    except (OSError, ValueError) as error:
        raise SystemExit(f"reference set is not ready: {error}") from error
    settings = Settings()
    providers = {
        "gemini": (settings.gemini_api_key, settings.gemini_model),
        "claude": (settings.anthropic_api_key, settings.claude_model),
    }
    for provider in [args.model] if args.model else list(providers):
        key, model = providers[provider]
        if not key.get_secret_value():
            print(f"skipped {provider}: no key in .env")
            continue
        # The application's own client of that provider, validation included.
        client = build_llm(
            settings.model_copy(update={"llm": provider}), privileged=True
        )
        asyncio.run(
            run(
                client,
                model,
                paragraphs,
                alt_texts,
                RESULTS_DIR,
                date.today(),
                args.pause,
            )
        )


if __name__ == "__main__":
    main()
