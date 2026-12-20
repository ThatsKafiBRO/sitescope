"""Storage port: users, sessions, audits and the per-user site quota.

Minimal on purpose; grows with the SQL and in-memory adapters.
"""

from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from sitescope.core.models import AuditResult, Model

AccessLevel = Literal["standard", "privileged"]


class User(Model):
    id: str
    email: str
    display_name: str
    password_hash: str | None = None  # None: signed up through a provider
    email_verified: bool = False
    access: AccessLevel = "standard"


class Session(Model):
    id: str
    user_id: str
    expires_at: datetime


@runtime_checkable
class Storage(Protocol):
    async def save_user(self, user: User) -> None:
        """Insert the user, or replace the one with the same id."""
        ...

    async def get_user(self, user_id: str) -> User | None: ...

    async def get_user_by_email(self, email: str) -> User | None: ...

    async def save_session(self, session: Session) -> None: ...

    async def get_session(self, session_id: str) -> Session | None: ...

    async def delete_session(self, session_id: str) -> None: ...

    async def save_audit(
        self, audit_id: str, user_id: str | None, result: AuditResult
    ) -> None:
        """Store a finished audit; user_id is None for an anonymous request."""
        ...

    async def get_audit(self, audit_id: str) -> AuditResult | None: ...

    async def delete_audit(self, audit_id: str) -> None: ...

    async def audits_of(self, user_id: str) -> list[str]:
        """Ids of the stored audits the user started, oldest first."""
        ...

    async def record_site(self, user_id: str, host: str, at: datetime) -> None:
        """Note that the user audited this site at the given time."""
        ...

    async def sites_since(self, user_id: str, since: datetime) -> set[str]:
        """Distinct sites the user audited since the given time; quotas count these."""
        ...
