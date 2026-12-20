"""Audit quotas of the three account levels.

A visitor who has not signed in is counted per address and hour; a standard member
per distinct site in a day and in a week, so auditing a known site again is free;
an account with access has no limit. The counts live in storage, so a restart does
not forget them.
"""

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sitescope.app.pipeline import AuditFailed
from sitescope.ports.storage import Storage, User

Level = Literal["anonymous", "standard", "privileged"]

HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
WEEK = timedelta(days=7)

# shortcut: the storage port records sites per user only, so the audits of visitors
# are kept under this account that nobody can sign in to; give them their own table
# once the port grows one. Its address is not an e-mail address on purpose: nobody
# can register it or get it from a sign-in provider, so the row stays ours.
_VISITORS = User(
    id="visitor-audits",
    email="visitor-audits",
    display_name="SiteScope",
)


class QuotaExceeded(AuditFailed):
    """The account level's limit is used up; the message says which one."""


@dataclass(frozen=True)
class QuotaLimits:
    """Starting values from the architecture document."""

    visitor_audits_per_hour: int = 3
    member_sites_per_day: int = 2
    member_sites_per_week: int = 4
    max_pages_anonymous: int = 5
    max_pages_member: int = 15


@dataclass(frozen=True)
class SitesLeft:
    """New sites a standard member can still audit in the day and in the week."""

    day: int
    week: int


def _now() -> datetime:
    return datetime.now(UTC)


class Quotas:
    def __init__(
        self,
        storage: Storage,
        *,
        allowlist: Iterable[str] = (),
        limits: QuotaLimits = QuotaLimits(),
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._storage = storage
        self._allowlist = frozenset(email.strip().lower() for email in allowlist)
        self._limits = limits
        self._clock = clock

    def level(self, user: User | None) -> Level:
        if user is None:
            return "anonymous"
        # An unverified address proves nothing, so it cannot claim a listed one.
        listed = user.email_verified and user.email.lower() in self._allowlist
        return "privileged" if listed or user.access == "privileged" else "standard"

    def max_pages(self, user: User | None) -> int | None:
        """Pages one audit of this account may cover; None is no limit."""
        level = self.level(user)
        if level == "anonymous":
            return self._limits.max_pages_anonymous
        return self._limits.max_pages_member if level == "standard" else None

    async def sites_left(self, user: User) -> SitesLeft | None:
        """None for an account with access: it has no site limit."""
        if self.level(user) == "privileged":
            return None
        now = self._clock()
        day = await self._storage.sites_since(user.id, now - DAY)
        week = await self._storage.sites_since(user.id, now - WEEK)
        return SitesLeft(
            day=max(0, self._limits.member_sites_per_day - len(day)),
            week=max(0, self._limits.member_sites_per_week - len(week)),
        )

    async def start(self, user: User | None, host: str, *, ip: str) -> None:
        """Count an audit of the site that starts now.

        QuotaExceeded, with the explanation to show, when the limit is used up; a
        refused audit is not counted. The two linked audits of "both" are one start.
        """
        # Check and count are two steps: safe because audits are started one at a
        # time in a single process.
        if user is None:
            await self._start_visitor(ip)
        elif not user.email_verified:
            raise AuditFailed(
                "Denetim başlatmak için önce e-posta adresinizi doğrulayın."
            )
        elif self.level(user) == "standard":
            await self._start_member(user, host)

    async def _start_visitor(self, ip: str) -> None:
        limit = self._limits.visitor_audits_per_hour
        now = self._clock()
        # The address itself is not stored, only its digest.
        who = hashlib.sha256(ip.encode()).hexdigest()[:32]
        # One row per audit of the hour: an address never has more rows than the limit.
        places = [f"{who}#{number}" for number in range(limit)]
        taken = await self._storage.sites_since(_VISITORS.id, now - HOUR)
        free = next((place for place in places if place not in taken), None)
        if free is None:
            raise QuotaExceeded(
                f"Giriş yapmadan saatte en fazla {limit} denetim başlatılabilir. "
                "Daha sonra yeniden deneyin ya da giriş yapın."
            )
        await self._storage.save_user(_VISITORS)  # the rows belong to a user row
        await self._storage.record_site(_VISITORS.id, free, now)

    async def _start_member(self, user: User, host: str) -> None:
        limits = self._limits
        now = self._clock()
        # shortcut: storage keeps the last audit of a site only, so auditing a site
        # again renews its place in the week; keep every audit time if that matters.
        day = await self._storage.sites_since(user.id, now - DAY)
        week = await self._storage.sites_since(user.id, now - WEEK)
        if host not in day and len(day) >= limits.member_sites_per_day:
            raise QuotaExceeded(
                f"Günlük sınır doldu: günde en fazla {limits.member_sites_per_day} "
                "farklı site denetlenebilir. Bugün denetlediğiniz siteleri yeniden "
                "denetleyebilirsiniz."
            )
        if host not in week and len(week) >= limits.member_sites_per_week:
            raise QuotaExceeded(
                f"Haftalık sınır doldu: haftada en fazla {limits.member_sites_per_week} "
                "farklı site denetlenebilir. Bu hafta denetlediğiniz siteleri yeniden "
                "denetleyebilirsiniz."
            )
        await self._storage.record_site(user.id, host, now)
