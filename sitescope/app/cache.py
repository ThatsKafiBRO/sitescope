"""Result cache: the same choices within one hour get the stored result back.

A result made with a wider scope also answers a narrower request, filtered down to the
requested categories; a narrow result never answers a wider request. A result made
without AI never answers an audit with AI, nor one model's result another's.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from sitescope.core.models import AuditResult, Category, RuleResult, Viewport
from sitescope.core.profile import Profile
from sitescope.core.scoring import build_scorecard

# Starting value from the architecture document.
TTL = timedelta(hours=1)


@dataclass(frozen=True)
class CacheKey:
    """Everything that decides a result.

    The engine version is part of it: a new release may judge the same pages
    differently, so its results must not be mixed with the old ones.
    """

    host: str
    pages: tuple[str, ...]
    categories: frozenset[Category]
    viewport: Viewport
    profile: str
    engine: str
    # The models that may answer the audit's AI calls; "" for an audit without AI.
    ai: str = ""

    @classmethod
    def of(cls, result: AuditResult, ai: str = "") -> "CacheKey":
        return cls(
            host=result.site.host,
            pages=tuple(result.plan.pages),
            categories=frozenset(result.request.categories),
            viewport=result.request.viewport,
            profile=result.versions["profile"],
            engine=result.versions["engine"],
            ai=ai,
        )


@dataclass(frozen=True)
class _Entry:
    stored_at: datetime
    result: AuditResult
    rule_results: Sequence[RuleResult]


def _now() -> datetime:
    return datetime.now(UTC)


class AuditCache:
    # shortcut: entries live in this process and are lost on a restart; move them to
    # the audits table once the storage port can search by key.
    def __init__(
        self,
        profile: Profile,
        *,
        ttl: timedelta = TTL,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._profile = profile
        self._ttl = ttl
        self._clock = clock
        self._entries: dict[CacheKey, _Entry] = {}

    def put(
        self, result: AuditResult, rule_results: Sequence[RuleResult], ai: str = ""
    ) -> None:
        """Store a finished audit with the rule results its score card was built from;
        ``ai`` as in the key."""
        now = self._clock()
        self._entries = {k: e for k, e in self._entries.items() if self._fresh(e, now)}
        self._entries[CacheKey.of(result, ai)] = _Entry(now, result, rule_results)

    def get(self, key: CacheKey) -> AuditResult | None:
        """A fresh result for the key, cut down to its categories; None to audit anew."""
        now = self._clock()
        for stored, entry in self._entries.items():
            if (
                replace(stored, categories=key.categories) == key
                and key.categories <= stored.categories
                and self._fresh(entry, now)
            ):
                return self._narrowed(entry, key.categories)
        return None

    def _fresh(self, entry: _Entry, now: datetime) -> bool:
        return now - entry.stored_at < self._ttl

    def _narrowed(self, entry: _Entry, wanted: frozenset[Category]) -> AuditResult:
        result = entry.result
        if wanted == frozenset(result.request.categories):
            return result
        # A catalogue rule id starts with its category letter.
        kept = [r for r in entry.rule_results if r.rule_id[0] in wanted]
        chosen = [c for c in result.request.categories if c in wanted]
        # shortcut: AI outputs pass through whole because they carry no category yet;
        # filter them here once they do.
        return result.model_copy(
            update={
                "request": result.request.model_copy(update={"categories": chosen}),
                "scorecard": build_scorecard(
                    kept, self._profile, result.site.start_url
                ),
                "findings": [f for r in kept for f in r.findings],
                "explanations": [
                    e for e in result.explanations if e.rule_id[0] in wanted
                ],
            }
        )
