"""Mailer port adapters: SMTP for real mail and a console one for development."""

from sitescope.adapters.mail.console import ConsoleMailer
from sitescope.adapters.mail.smtp import SmtpMailer

__all__ = ["ConsoleMailer", "SmtpMailer"]
