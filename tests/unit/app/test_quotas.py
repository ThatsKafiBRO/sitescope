"""Quota limits of the three account levels, on a fake clock."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI

from sitescope.adapters.storage import MemoryStorage, SqlStorage
from sitescope.app.pipeline import AuditFailed
from sitescope.app.quotas import _VISITORS, QuotaExceeded, Quotas, SitesLeft
from sitescope.ports.storage import User
from sitescope.web.auth import add_auth

START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
IP = "203.0.113.7"
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)
LISTED = User(
    id="u2", email="Hoca@Example.test", display_name="Hoca", email_verified=True
)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def quotas(storage: MemoryStorage, clock: Clock) -> Quotas:
    return Quotas(storage, allowlist=["hoca@example.test"], clock=clock)


# Visitors who have not signed in


async def test_a_visitor_starts_three_audits_an_hour_and_not_a_fourth(
    quotas: Quotas, clock: Clock
) -> None:
    for _ in range(3):
        await quotas.start(None, "example.com", ip=IP)
        clock.now += timedelta(minutes=1)

    with pytest.raises(QuotaExceeded, match="saatte en fazla 3 denetim"):
        await quotas.start(None, "example.com", ip=IP)


async def test_a_visitor_gets_a_place_back_an_hour_after_each_audit(
    quotas: Quotas, clock: Clock
) -> None:
    for _ in range(3):
        await quotas.start(None, "example.com", ip=IP)
        clock.now += timedelta(minutes=10)

    clock.now = START + timedelta(hours=1, seconds=1)  # only the first one is over
    await quotas.start(None, "example.com", ip=IP)
    with pytest.raises(QuotaExceeded):
        await quotas.start(None, "example.com", ip=IP)


async def test_a_refused_visitor_audit_is_not_counted(
    quotas: Quotas, clock: Clock
) -> None:
    for _ in range(3):
        await quotas.start(None, "example.com", ip=IP)
    clock.now += timedelta(minutes=59)
    with pytest.raises(QuotaExceeded):
        await quotas.start(None, "example.com", ip=IP)

    clock.now += timedelta(minutes=2)
    await quotas.start(None, "example.com", ip=IP)


async def test_visitors_are_counted_per_address(quotas: Quotas) -> None:
    for _ in range(3):
        await quotas.start(None, "example.com", ip=IP)

    await quotas.start(None, "example.com", ip="198.51.100.9")


async def test_the_visitor_address_is_not_stored_in_the_clear(
    quotas: Quotas, storage: MemoryStorage
) -> None:
    await quotas.start(None, "example.com", ip=IP)

    assert not any(IP in host for _, host in storage._sites)


async def test_nobody_can_register_the_address_the_visitor_counts_are_kept_under(
    tmp_path: Path, clock: Clock
) -> None:
    # SQL storage: it is the one that refuses a second account with the same address.
    url = f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"
    config = Config(Path(__file__).parents[3] / "alembic.ini")
    config.attributes["url"] = url
    # Alembic runs its own event loop, so it needs a thread without one.
    await asyncio.to_thread(command.upgrade, config, "head")
    storage = SqlStorage(url)
    app = FastAPI()
    add_auth(app, storage)
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="https://testserver"
        ) as client:
            response = await client.post(
                "/auth/register",
                json={"email": _VISITORS.email, "password": "long enough password"},
            )
        assert response.status_code == 422

        await Quotas(storage, clock=clock).start(None, "example.com", ip=IP)
    finally:
        await storage.close()


# Standard members


async def test_a_member_audits_two_sites_a_day_and_not_a_third(quotas: Quotas) -> None:
    await quotas.start(MEMBER, "one.example", ip=IP)
    await quotas.start(MEMBER, "two.example", ip=IP)

    with pytest.raises(QuotaExceeded, match="günde en fazla 2"):
        await quotas.start(MEMBER, "three.example", ip=IP)


async def test_a_member_audits_the_same_site_again(quotas: Quotas) -> None:
    await quotas.start(MEMBER, "one.example", ip=IP)
    await quotas.start(MEMBER, "two.example", ip=IP)

    for _ in range(5):
        await quotas.start(MEMBER, "one.example", ip=IP)


async def test_the_day_limit_opens_after_a_day(quotas: Quotas, clock: Clock) -> None:
    await quotas.start(MEMBER, "one.example", ip=IP)
    await quotas.start(MEMBER, "two.example", ip=IP)

    clock.now += timedelta(hours=23, minutes=59)
    with pytest.raises(QuotaExceeded):
        await quotas.start(MEMBER, "three.example", ip=IP)
    clock.now += timedelta(minutes=2)
    await quotas.start(MEMBER, "three.example", ip=IP)


async def test_a_member_audits_four_sites_a_week_and_not_a_fifth(
    quotas: Quotas, clock: Clock
) -> None:
    for day, pair in enumerate([("one", "two"), ("three", "four")]):
        clock.now = START + timedelta(days=2 * day)
        for name in pair:
            await quotas.start(MEMBER, f"{name}.example", ip=IP)

    clock.now = START + timedelta(days=4)  # a new day, the same week
    with pytest.raises(QuotaExceeded, match="haftada en fazla 4"):
        await quotas.start(MEMBER, "five.example", ip=IP)
    await quotas.start(MEMBER, "one.example", ip=IP)  # a known site still runs


async def test_the_week_limit_opens_after_a_week(quotas: Quotas, clock: Clock) -> None:
    for day, pair in enumerate([("one", "two"), ("three", "four")]):
        clock.now = START + timedelta(days=2 * day)
        for name in pair:
            await quotas.start(MEMBER, f"{name}.example", ip=IP)

    clock.now = START + timedelta(days=7, seconds=1)  # the first two are a week old
    await quotas.start(MEMBER, "five.example", ip=IP)


async def test_a_site_of_the_week_still_needs_a_place_in_the_day(
    quotas: Quotas, clock: Clock
) -> None:
    await quotas.start(MEMBER, "old.example", ip=IP)
    clock.now += timedelta(days=2)
    await quotas.start(MEMBER, "one.example", ip=IP)
    await quotas.start(MEMBER, "two.example", ip=IP)

    with pytest.raises(QuotaExceeded, match="günde"):
        await quotas.start(MEMBER, "old.example", ip=IP)


async def test_a_refused_site_is_not_counted(quotas: Quotas, clock: Clock) -> None:
    await quotas.start(MEMBER, "one.example", ip=IP)
    await quotas.start(MEMBER, "two.example", ip=IP)
    with pytest.raises(QuotaExceeded):
        await quotas.start(MEMBER, "three.example", ip=IP)

    assert await quotas.sites_left(MEMBER) == SitesLeft(day=0, week=2)


async def test_members_are_counted_apart(quotas: Quotas) -> None:
    other = MEMBER.model_copy(update={"id": "u9", "email": "bob@example.test"})
    await quotas.start(MEMBER, "one.example", ip=IP)
    await quotas.start(MEMBER, "two.example", ip=IP)

    await quotas.start(other, "three.example", ip=IP)


async def test_a_member_is_not_held_by_the_visitor_limit(quotas: Quotas) -> None:
    for _ in range(3):
        await quotas.start(None, "example.com", ip=IP)

    await quotas.start(MEMBER, "example.com", ip=IP)


async def test_sites_left_follows_the_audits(quotas: Quotas, clock: Clock) -> None:
    assert await quotas.sites_left(MEMBER) == SitesLeft(day=2, week=4)

    await quotas.start(MEMBER, "one.example", ip=IP)
    assert await quotas.sites_left(MEMBER) == SitesLeft(day=1, week=3)

    clock.now += timedelta(days=1, seconds=1)
    assert await quotas.sites_left(MEMBER) == SitesLeft(day=2, week=3)


async def test_an_unverified_account_starts_no_audit(quotas: Quotas) -> None:
    unverified = MEMBER.model_copy(update={"email_verified": False})

    with pytest.raises(AuditFailed, match="doğrulayın"):
        await quotas.start(unverified, "one.example", ip=IP)


async def test_the_counts_live_in_storage_not_in_the_process(
    storage: MemoryStorage, clock: Clock
) -> None:
    first = Quotas(storage, clock=clock)
    await first.start(MEMBER, "one.example", ip=IP)
    await first.start(MEMBER, "two.example", ip=IP)
    for _ in range(3):
        await first.start(None, "example.com", ip=IP)

    restarted = Quotas(storage, clock=clock)
    with pytest.raises(QuotaExceeded):
        await restarted.start(MEMBER, "three.example", ip=IP)
    with pytest.raises(QuotaExceeded):
        await restarted.start(None, "example.com", ip=IP)


# Accounts with access


@pytest.mark.parametrize(
    "user",
    [LISTED, MEMBER.model_copy(update={"access": "privileged"})],
    ids=["on the allow list", "marked in storage"],
)
async def test_an_account_with_access_has_no_site_limit(
    quotas: Quotas, user: User
) -> None:
    for number in range(10):
        await quotas.start(user, f"site{number}.example", ip=IP)

    assert await quotas.sites_left(user) is None


async def test_the_allow_list_needs_a_verified_address(quotas: Quotas) -> None:
    claimed = LISTED.model_copy(update={"email_verified": False})

    assert quotas.level(claimed) == "standard"


# Page limits


def test_page_limits_of_the_three_levels(quotas: Quotas) -> None:
    assert quotas.max_pages(None) == 5
    assert quotas.max_pages(MEMBER) == 15
    assert quotas.max_pages(LISTED) is None
