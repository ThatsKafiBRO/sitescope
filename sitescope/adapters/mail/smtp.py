"""Mailer over SMTP with STARTTLS; made for Gmail with an app password."""

from dataclasses import dataclass, field
from email.message import EmailMessage

import aiosmtplib


@dataclass(frozen=True)
class SmtpMailer:
    host: str
    port: int
    username: str
    password: str = field(repr=False)
    sender: str  # the From header, e.g. "SiteScope <account@gmail.com>"

    async def send(self, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        await aiosmtplib.send(
            message,
            hostname=self.host,
            port=self.port,
            start_tls=True,
            username=self.username,
            password=self.password,
        )
