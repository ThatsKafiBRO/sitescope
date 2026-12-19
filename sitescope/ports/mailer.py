"""Mailer port: verification and password reset e-mails."""

from typing import Protocol, runtime_checkable


@runtime_checkable
class Mailer(Protocol):
    async def send(self, to: str, subject: str, body: str) -> None: ...
