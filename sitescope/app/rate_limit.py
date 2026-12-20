"""Site rate limit: one crawl per site in ten minutes, whatever the choices are.

The count lives in storage, so a restart does not forget it. A request inside the
window gets the cached result when there is one and a clear explanation otherwise.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sitescope.app.cache import AuditCache, CacheKey
from sitescope.app.pipeline import AuditFailed
from sitescope.core.models import AuditResult
from sitescope.ports.storage import Storage, User

# Starting value from the architecture document.
WINDOW = timedelta(minutes=10)

# shortcut: the storage port records sites per user only, so the crawls of everyone
# are kept under this account that nobody can sign in to; give them their own table
# once the port grows one. Its address is not an e-mail address on purpose: nobody
# can register it or get it from a sign-in provider, so the row stays ours.
_CRAWLS = User(id="site-crawls", email="site-crawls", display_name="SiteScope")


def _now() -> datetime:
    return datetime.now(UTC)


class SiteRateLimit:
    def __init__(
        self,
        storage: Storage,
        *,
        window: timedelta = WINDOW,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._storage = storage
        self._window = window
        self._clock = clock

    async def start(self, host: str) -> None:
        """Note that a crawl of the site starts now.

        AuditFailed, with the explanation to show, when the site was crawled inside the
        window; a refused crawl is not noted, so it does not extend the wait.
        """
        # Check and note are two steps: safe because the job queue runs one audit at a
        # time in a single process.
        now = self._clock()
        if host in await self._storage.sites_since(_CRAWLS.id, now - self._window):
            minutes = int(self._window.total_seconds() // 60)
            raise AuditFailed(
                f"Bu site son {minutes} dakika içinde tarandı. Siteyi yormamak için "
                "biraz sonra yeniden deneyin."
            )
        await self._storage.save_user(_CRAWLS)  # the site rows belong to a user row
        await self._storage.record_site(_CRAWLS.id, host, now)


async def cached_or_crawl(
    key: CacheKey, *, cache: AuditCache, limit: SiteRateLimit
) -> AuditResult | None:
    """The cached result when there is one; None when the crawl may start, now noted.

    AuditFailed when nothing is cached and the site was crawled inside the window.
    """
    cached = cache.get(key)
    if cached is None:
        await limit.start(key.host)
    return cached
