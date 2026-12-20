"""In-memory storage for tests and for runs that keep nothing."""

from datetime import datetime

from sitescope.core.models import AuditRequest, AuditResult
from sitescope.ports.storage import Session, User


class MemoryStorage:
    def __init__(self) -> None:
        self._users: dict[str, User] = {}
        self._sessions: dict[str, Session] = {}
        self._audits: dict[str, AuditResult] = {}
        self._owners: dict[str, str | None] = {}
        self._unfinished: dict[str, str] = {}  # audit id -> status
        self._sites: dict[tuple[str, str], datetime] = {}
        self._pages: dict[tuple[str, str], list[str]] = {}

    async def save_user(self, user: User) -> None:
        self._users[user.id] = user

    async def get_user(self, user_id: str) -> User | None:
        return self._users.get(user_id)

    async def get_user_by_email(self, email: str) -> User | None:
        return next((u for u in self._users.values() if u.email == email), None)

    async def save_session(self, session: Session) -> None:
        self._sessions[session.id] = session

    async def get_session(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    async def delete_session(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    async def save_audit(
        self, audit_id: str, user_id: str | None, result: AuditResult
    ) -> None:
        self._audits[audit_id] = result
        self._owners[audit_id] = user_id
        self._unfinished.pop(audit_id, None)

    async def get_audit(self, audit_id: str) -> AuditResult | None:
        return self._audits.get(audit_id)

    async def delete_audit(self, audit_id: str) -> None:
        self._audits.pop(audit_id, None)
        self._owners.pop(audit_id, None)
        self._unfinished.pop(audit_id, None)

    async def begin_audit(
        self, audit_id: str, user_id: str | None, request: AuditRequest
    ) -> None:
        self._unfinished[audit_id] = "queued"

    async def set_audit_status(self, audit_id: str, status: str) -> None:
        if audit_id in self._unfinished:
            self._unfinished[audit_id] = status

    async def unfinished_audits(self) -> list[str]:
        return [a for a, status in self._unfinished.items() if status != "failed"]

    async def audits_of(self, user_id: str) -> list[str]:
        return [a for a, owner in self._owners.items() if owner == user_id]

    async def record_site(self, user_id: str, host: str, at: datetime) -> None:
        key = (user_id, host)
        self._sites[key] = max(at, self._sites.get(key, at))

    async def save_site_pages(
        self, user_id: str, host: str, pages: list[str], at: datetime
    ) -> None:
        self._sites.setdefault((user_id, host), at)
        self._pages[user_id, host] = list(pages)

    async def site_pages(self, user_id: str, host: str) -> list[str] | None:
        return self._pages.get((user_id, host))

    async def sites_since(self, user_id: str, since: datetime) -> set[str]:
        return {
            host
            for (user, host), at in self._sites.items()
            if user == user_id and at >= since
        }
