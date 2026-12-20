"""What every rule looks like: its declared needs, its input and its contract."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Literal, Protocol

from pydantic import JsonValue

from sitescope.core.models import Category, PageSnapshot, RuleResult, SiteSnapshot

Scope = Literal["page", "site"]


class Need(Enum):
    """Collected data a rule reads; the selected scope narrows collection by it."""

    DOM = "dom"
    HEADERS = "headers"
    AXE = "axe"
    PERF = "perf"
    RESOURCES = "resources"
    LINKS = "links"
    PROBES = "probes"
    LLM = "llm"


@dataclass(frozen=True)
class RuleContext:
    """Snapshots only: a rule never reaches the network."""

    site: SiteSnapshot
    page: PageSnapshot | None  # None for site-scoped rules
    params: Mapping[str, JsonValue]  # this rule's parameters from the profile
    # This page's AI answers keyed by task name, asked before the rule runs; None
    # or a missing task means there is no answer and its rules are not applicable.
    ai: Mapping[str, JsonValue] | None = None


class Rule(Protocol):
    id: str
    title: str
    category: Category
    scope: Scope
    needs: frozenset[Need]

    async def evaluate(self, ctx: RuleContext) -> RuleResult: ...
