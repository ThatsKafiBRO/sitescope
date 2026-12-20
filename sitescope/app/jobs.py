"""In-process job queue: the browser runs one audit at a time, the others wait in line.

| Status | Meaning |
|---|---|
| queued | waiting; ``position`` is its queue number |
| running | the single audit the browser is working on |
| done | finished |
| failed | stopped; ``error`` holds the explanation when there is one to show |
| interrupted | the process ended before the job did; it can be submitted again |

Between two pages the running audit calls ``give_way``: a waiting job that asked for
fewer pages runs first, whole, and the audit goes on after it. Jobs of the same
length keep their order, so the sites of a batch never open one inside another.

Jobs live in memory. ``on_change`` is where the caller stores each status change, and
``restore`` takes the stored jobs back at startup.
"""

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Literal

from sitescope.app.pipeline import AuditFailed

logger = logging.getLogger(__name__)

JobStatus = Literal["queued", "running", "done", "failed", "interrupted"]
Work = Callable[[], Awaitable[object]]

_ACTIVE: tuple[JobStatus, ...] = ("queued", "running")


@dataclass
class Job:
    id: str
    status: JobStatus = "queued"
    error: str | None = None  # shown to the user
    pages: int = 1  # the length that was asked for; a shorter job may go first


OnChange = Callable[[Job], Awaitable[None]]


class JobManager:
    def __init__(self, on_change: OnChange | None = None) -> None:
        self._on_change = on_change
        self._jobs: dict[str, Job] = {}
        self._waiting: deque[tuple[Job, Work]] = deque()
        self._worker: asyncio.Task[None] | None = None
        self._running: Job | None = None  # the one that holds the browser now

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def position(self, job_id: str) -> int | None:
        """Queue number: 0 while running, 1 for the next in line; None when not active."""
        job = self._jobs.get(job_id)
        if job is None or job.status not in _ACTIVE:
            return None
        if job.status == "running":
            return 0
        return 1 + [waiting.id for waiting, _ in self._waiting].index(job_id)

    async def submit(self, job_id: str, work: Work, *, pages: int = 1) -> Job:
        """Put the work in line; also how a finished or interrupted job starts again.

        ``pages`` is how long the job is: the page count of an audit.
        ValueError when a job with this id is already waiting or running.
        """
        current = self._jobs.get(job_id)
        if current is not None and current.status in _ACTIVE:
            raise ValueError(f"job {job_id} is already {current.status}")
        job = self._jobs[job_id] = Job(id=job_id, pages=pages)
        self._waiting.append((job, work))
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._drain())
        await self._changed(job)
        return job

    async def restore(self, jobs: Iterable[Job]) -> None:
        """Take the stored jobs back at startup.

        A job left running was cut short by the restart and becomes interrupted. So does
        a queued one: its work was lost with the process.
        """
        for job in jobs:
            self._jobs[job.id] = job
            if job.status in _ACTIVE:
                job.status = "interrupted"
                await self._changed(job)

    async def give_way(self) -> None:
        """Called by the running work between two pages: the waiting jobs shorter
        than the caller run now, shortest first, each to its end, before this returns.

        The caller stays ``running`` at place 0 meanwhile; it only does not touch
        the browser. A job let in may give way in turn.
        """
        # shortcut: an endless run of short jobs would hold a long audit back for
        # good; count how often a job gave way once the site limits stop being
        # enough to prevent that.
        running = self._running
        while shorter := [
            entry
            for entry in self._waiting
            if running is not None and entry[0].pages < running.pages
        ]:
            entry = min(
                shorter, key=lambda waiting: waiting[0].pages
            )  # first of equals
            self._waiting.remove(entry)
            await self._run(*entry)

    async def _drain(self) -> None:
        # A single worker is the whole lock: one job holds the browser at a time.
        while self._waiting:
            await self._run(*self._waiting.popleft())

    async def _run(self, job: Job, work: Work) -> None:
        outer, self._running = self._running, job
        job.status = "running"
        await self._changed(job)
        try:
            await work()
        except AuditFailed as error:
            job.status, job.error = "failed", str(error)
        except Exception as error:  # noqa: BLE001 - one broken job must not stop the queue
            # Type only: the message may quote page text.
            logger.error("job %s failed with %s", job.id, type(error).__name__)
            job.status = "failed"
        else:
            job.status = "done"
        finally:
            self._running = outer
        await self._changed(job)

    async def _changed(self, job: Job) -> None:
        if self._on_change is None:
            return
        try:
            await self._on_change(job)
        except Exception as error:  # noqa: BLE001 - a listener must not stop the queue
            logger.error(
                "job %s change was not reported: %s", job.id, type(error).__name__
            )
