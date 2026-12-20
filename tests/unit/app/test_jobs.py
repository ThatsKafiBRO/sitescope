"""The job queue: one audit at a time, queue numbers, and jobs cut short by a restart."""

import asyncio

import pytest

from sitescope.app.jobs import Job, JobManager, Work
from sitescope.app.pipeline import AuditFailed


async def _nothing() -> None:
    return None


async def _finished(manager: JobManager, job_id: str) -> Job:
    """Let the worker run until the job leaves the queue."""
    for _ in range(100):
        job = manager.get(job_id)
        assert job is not None
        if job.status not in ("queued", "running"):
            return job
        await asyncio.sleep(0)
    raise AssertionError(f"job {job_id} did not finish")


async def test_second_audit_waits_with_queue_number_one() -> None:
    manager = JobManager()
    release = asyncio.Event()
    started: list[str] = []

    def work(name: str) -> Work:
        async def run() -> None:
            started.append(name)
            await release.wait()

        return run

    first = await manager.submit("first", work("first"))
    second = await manager.submit("second", work("second"))
    third = await manager.submit("third", work("third"))
    await asyncio.sleep(0)

    assert (first.status, second.status, third.status) == (
        "running",
        "queued",
        "queued",
    )
    assert started == ["first"]  # the browser runs a single audit
    assert manager.position("first") == 0
    assert manager.position("second") == 1
    assert manager.position("third") == 2

    release.set()
    assert (await _finished(manager, "third")).status == "done"
    assert started == ["first", "second", "third"]
    assert first.status == second.status == "done"
    assert manager.position("second") is None


async def test_queue_number_moves_up_when_the_running_audit_ends() -> None:
    manager = JobManager()
    gates = {name: asyncio.Event() for name in ("first", "second")}
    for name, gate in gates.items():
        await manager.submit(name, gate.wait)
    await manager.submit("third", _nothing)
    await asyncio.sleep(0)
    assert manager.position("third") == 2

    gates["first"].set()
    await _finished(manager, "first")
    await asyncio.sleep(0)

    assert manager.position("second") == 0
    assert manager.position("third") == 1
    gates["second"].set()
    await _finished(manager, "third")


async def test_failed_audit_keeps_its_explanation_and_the_queue_goes_on() -> None:
    manager = JobManager()

    async def stopped() -> None:
        raise AuditFailed("Başlangıç sayfası açılamadı.")

    async def broken() -> None:
        raise RuntimeError("text quoted from the page")

    await manager.submit("stopped", stopped)
    await manager.submit("broken", broken)
    await manager.submit("fine", _nothing)

    assert (await _finished(manager, "fine")).status == "done"
    stopped_job, broken_job = manager.get("stopped"), manager.get("broken")
    assert stopped_job is not None and broken_job is not None
    assert (stopped_job.status, stopped_job.error) == (
        "failed",
        "Başlangıç sayfası açılamadı.",
    )
    # An unexpected error may quote page text: it is not shown.
    assert (broken_job.status, broken_job.error) == ("failed", None)


async def test_jobs_left_running_are_marked_interrupted_at_startup() -> None:
    manager = JobManager()

    await manager.restore(
        [
            Job(id="half", status="running"),
            Job(id="waiting", status="queued"),
            Job(id="old", status="done"),
            Job(id="bad", status="failed", error="Site denetime izin vermiyor."),
        ]
    )

    statuses = {
        name: job.status
        for name in ("half", "waiting", "old", "bad")
        if (job := manager.get(name))
    }
    assert statuses == {
        "half": "interrupted",
        "waiting": "interrupted",  # its work was lost with the process too
        "old": "done",
        "bad": "failed",
    }
    assert manager.position("half") is None


async def test_interrupted_job_can_be_started_again() -> None:
    manager = JobManager()
    await manager.restore([Job(id="half", status="running")])

    again = await manager.submit("half", _nothing)

    assert again.status == "queued"
    assert (await _finished(manager, "half")).status == "done"


async def test_job_that_is_waiting_or_running_cannot_be_submitted_twice() -> None:
    manager = JobManager()
    release = asyncio.Event()
    await manager.submit("first", release.wait)
    await manager.submit("second", _nothing)
    await asyncio.sleep(0)

    for active in ("first", "second"):
        with pytest.raises(ValueError):
            await manager.submit(active, _nothing)

    release.set()
    await _finished(manager, "second")


async def test_every_status_change_is_reported_in_order() -> None:
    seen: list[tuple[str, str]] = []

    async def on_change(job: Job) -> None:
        seen.append((job.id, job.status))

    manager = JobManager(on_change=on_change)
    await manager.restore([Job(id="half", status="running")])
    await manager.submit("new", _nothing)
    await _finished(manager, "new")

    assert seen == [
        ("half", "interrupted"),
        ("new", "queued"),
        ("new", "running"),
        ("new", "done"),
    ]


async def test_failing_change_listener_does_not_stop_the_queue() -> None:
    async def on_change(job: Job) -> None:
        raise OSError("storage is away")

    manager = JobManager(on_change=on_change)
    await manager.submit("first", _nothing)
    await manager.submit("second", _nothing)

    assert (await _finished(manager, "second")).status == "done"
