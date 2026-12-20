"""Agreement of two raters on the reference set: exact agreement rate and Cohen's kappa.

python eval/agreement.py eval/reference/paragraphs.jsonl
python eval/agreement.py eval/reference/alt_texts.jsonl --a score_melih --b score_yilmaz
"""

import argparse
import json
from collections import Counter
from collections.abc import Hashable, Sequence
from pathlib import Path


def agreement(
    a: Sequence[Hashable], b: Sequence[Hashable]
) -> tuple[float, float | None]:
    """(exact agreement rate, Cohen's kappa); kappa is None when chance agreement is 1."""
    if len(a) != len(b) or not a:
        raise ValueError("both raters must score the same, non-empty list of records")
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    count_a, count_b = Counter(a), Counter(b)
    by_chance = sum(count_a[label] * count_b[label] for label in count_a) / (n * n)
    if by_chance == 1:  # both used one and the same label: kappa is 0/0
        return observed, None
    return observed, (observed - by_chance) / (1 - by_chance)


def read_scores(
    path: Path, field_a: str, field_b: str
) -> tuple[list[Hashable], list[Hashable]]:
    """The two score columns of a JSON Lines file; an unrated record is an error."""
    lines = path.read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines if line.strip()]
    unrated = [
        str(record.get("id"))
        for record in records
        if record.get(field_a) is None or record.get(field_b) is None
    ]
    if unrated:
        raise ValueError(f"records without both scores: {', '.join(unrated)}")
    return [r[field_a] for r in records], [r[field_b] for r in records]


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("file", type=Path)
    parser.add_argument("--a", default="score_melih", help="first score field")
    parser.add_argument("--b", default="score_yilmaz", help="second score field")
    args = parser.parse_args(argv)
    try:
        scores_a, scores_b = read_scores(args.file, args.a, args.b)
        exact, kappa = agreement(scores_a, scores_b)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    print(f"records: {len(scores_a)}")
    print(f"exact_agreement: {exact:.3f}")
    print(f"cohen_kappa: {'undefined' if kappa is None else f'{kappa:.3f}'}")


if __name__ == "__main__":
    main()
