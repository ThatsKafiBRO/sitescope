"""Rule registry: a rule module registers itself, nothing else lists the rules."""

import importlib
import pkgutil
from collections.abc import Iterable

import sitescope.core.rules as rules_package
from sitescope.core.models import Category
from sitescope.core.rules.base import Need, Rule, Scope

# Keyed by id and scope: B1 is one page rule and one site rule under the same id.
_rules: dict[tuple[str, Scope], Rule] = {}


def register[R: Rule](cls: type[R]) -> type[R]:
    """Class decorator: instantiate the rule and store it under its id and scope."""
    rule = cls()
    key = (rule.id, rule.scope)
    if key in _rules:
        raise ValueError(f"rule id {rule.id!r} is already registered")
    _rules[key] = rule
    return cls


def load_rules() -> None:
    """Import every module of the rules package so its rules register."""
    for module in pkgutil.iter_modules(rules_package.__path__):
        importlib.import_module(f"{rules_package.__name__}.{module.name}")


def select(
    categories: Iterable[Category] | None = None, scope: Scope | None = None
) -> list[Rule]:
    """Registered rules in registration order; None means no filter."""
    wanted = None if categories is None else set(categories)
    return [
        rule
        for rule in _rules.values()
        if (wanted is None or rule.category in wanted)
        and (scope is None or rule.scope == scope)
    ]


def needs_for(categories: Iterable[Category]) -> frozenset[Need]:
    """Everything the rules of the selected categories need collected."""
    return frozenset().union(*(rule.needs for rule in select(categories)))
