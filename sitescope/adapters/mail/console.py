"""Mailer that prints the mail instead of sending it; for development only."""


class ConsoleMailer:
    async def send(self, to: str, subject: str, body: str) -> None:
        # Printed, not logged: the body carries a token and tokens stay out of logs.
        print(f"--- mail to {to} ---\n{subject}\n\n{body}\n---", flush=True)
