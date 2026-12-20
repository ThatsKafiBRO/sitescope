"""Scoring profile: category and rule weights plus rule parameters, read from YAML."""

import math
from pathlib import Path
from typing import Self, get_args

import yaml
from pydantic import Field, JsonValue, model_validator

from sitescope.core.models import Category, Model

DEFAULT_PROFILE = Path(__file__).parents[1] / "profiles" / "default.yaml"

TOTAL_WEIGHT = 100  # the score scale

# The rule catalogue; a rule's category is the first letter of its id.
_RULES_PER_CATEGORY = {"A": 5, "B": 4, "C": 5, "D": 5, "E": 5}
RULE_IDS = frozenset(
    f"{category}{number}"
    for category, count in _RULES_PER_CATEGORY.items()
    for number in range(1, count + 1)
)


class RuleSettings(Model):
    weight: float = Field(ge=0)
    params: dict[str, JsonValue] = Field(default_factory=dict)


class Profile(Model):
    categories: dict[Category, float]
    rules: dict[str, RuleSettings]

    @property
    def params(self) -> dict[str, dict[str, JsonValue]]:
        """Rule parameters keyed by rule id."""
        return {rule_id: rule.params for rule_id, rule in self.rules.items()}

    @model_validator(mode="after")
    def _weights_add_up(self) -> Self:
        unknown = sorted(set(self.rules) - RULE_IDS)
        if unknown:
            raise ValueError(f"unknown rule id: {', '.join(unknown)}")

        if set(self.categories) != set(get_args(Category)):
            raise ValueError("categories must list exactly A, B, C, D and E")

        total = sum(rule.weight for rule in self.rules.values())
        if not math.isclose(total, TOTAL_WEIGHT):
            raise ValueError(f"rule weights sum to {total:g}, expected {TOTAL_WEIGHT}")

        for category, expected in self.categories.items():
            subtotal = sum(
                rule.weight
                for rule_id, rule in self.rules.items()
                if rule_id.startswith(category)
            )
            if not math.isclose(subtotal, expected):
                raise ValueError(
                    f"category {category} rule weights sum to {subtotal:g}, "
                    f"expected {expected:g}"
                )
        return self


def load_profile(path: Path = DEFAULT_PROFILE) -> Profile:
    """Read and validate a profile file; an invalid one raises ValueError."""
    return Profile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
