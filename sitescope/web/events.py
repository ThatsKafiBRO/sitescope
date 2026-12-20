"""Audit progress as server-sent events.

| Event | Sent when |
|---|---|
| step | the audit enters a step |
| page | a page was collected and scored |
| rule | a rule that is not bound to one page has its result |
| done | the result is stored; the stream ends |
| error | the audit stopped; the stream ends |

Every event of an audit is kept in order and numbered from 1. A client that reconnects
sends the number it saw last (``Last-Event-ID``) and gets what came after it; a new
client gets everything so far, which is the current state.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import JsonValue

# Fixed by the architecture document: a blank line keeps the connection open.
KEEPALIVE_SECONDS = 15.0

_LAST = ("done", "error")
_KEEPALIVE = ":\n\n"

type Event = tuple[str, dict[str, JsonValue]]


@dataclass
class _Log:
    events: list[Event] = field(default_factory=list)
    # Replaced on every publish, so a stream that kept the old one wakes up once.
    grew: asyncio.Event = field(default_factory=asyncio.Event)


class AuditEvents:
    """The events of every audit of this process, in memory."""

    # shortcut: a log lives until its audit is deleted or the process ends; drop
    # finished logs after a while if the process turns out to live for days.
    def __init__(self) -> None:
        self._logs: dict[str, _Log] = {}

    def publish(self, audit_id: str, name: str, data: dict[str, JsonValue]) -> None:
        log = self._logs.setdefault(audit_id, _Log())
        log.events.append((name, data))
        log.grew.set()
        log.grew = asyncio.Event()

    def known(self, audit_id: str) -> bool:
        return audit_id in self._logs

    def log(self, audit_id: str) -> list[Event]:
        """The events so far, oldest first; empty for an unknown audit."""
        log = self._logs.get(audit_id)
        return list(log.events) if log else []

    def forget(self, audit_id: str) -> None:
        self._logs.pop(audit_id, None)

    async def stream(
        self, audit_id: str, after: int, keepalive_seconds: float = KEEPALIVE_SECONDS
    ) -> AsyncIterator[str]:
        """The events numbered above ``after`` as they come, until done or error."""
        sent = max(after, 0)
        while (log := self._logs.get(audit_id)) is not None:
            grew = log.grew  # taken before reading, so no publish is missed
            for number in range(sent + 1, len(log.events) + 1):
                name, data = log.events[number - 1]
                payload = json.dumps(data, ensure_ascii=False)
                yield f"id: {number}\nevent: {name}\ndata: {payload}\n\n"
                sent = number
            if sent < len(log.events):  # the log grew while the events were sent
                continue
            if log.events and log.events[-1][0] in _LAST:
                return
            try:
                await asyncio.wait_for(grew.wait(), keepalive_seconds)
            except TimeoutError:
                yield _KEEPALIVE


def add_events(app: FastAPI, events: AuditEvents) -> None:
    """Add the progress stream of an audit to the application."""

    @app.get("/api/audits/{audit_id}/events")
    async def audit_events(
        audit_id: str, last_event_id: str | None = Header(default=None)
    ) -> StreamingResponse:
        if not events.known(audit_id):
            raise HTTPException(status_code=404)
        seen = last_event_id or ""
        # int() raises on very long digit strings; no event number comes near ten digits.
        after = int(seen) if seen.isdecimal() and len(seen) <= 10 else 0
        return StreamingResponse(
            events.stream(audit_id, after),
            media_type="text/event-stream",
            # The second header stops reverse proxies from holding events back.
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
