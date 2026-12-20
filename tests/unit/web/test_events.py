"""The progress stream: events in order, resuming after a reconnect, the keep-alive line."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sitescope.web.events import AuditEvents, add_events


def _client(events: AuditEvents) -> TestClient:
    app = FastAPI()
    add_events(app, events)
    return TestClient(app)


def _finished() -> AuditEvents:
    events = AuditEvents()
    events.publish("abc", "step", {"step": "collect"})
    events.publish("abc", "page", {"number": 1})
    events.publish("abc", "done", {"score": 7.5})
    return events


def test_the_stream_sends_every_event_in_order_and_ends_after_done() -> None:
    response = _client(_finished()).get("/api/audits/abc/events")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text == (
        'id: 1\nevent: step\ndata: {"step": "collect"}\n\n'
        'id: 2\nevent: page\ndata: {"number": 1}\n\n'
        'id: 3\nevent: done\ndata: {"score": 7.5}\n\n'
    )


def test_a_reconnecting_client_continues_after_the_last_event_it_saw() -> None:
    response = _client(_finished()).get(
        "/api/audits/abc/events", headers={"Last-Event-ID": "2"}
    )

    assert response.text == 'id: 3\nevent: done\ndata: {"score": 7.5}\n\n'


def test_a_client_that_saw_the_end_gets_a_closed_stream() -> None:
    response = _client(_finished()).get(
        "/api/audits/abc/events", headers={"Last-Event-ID": "3"}
    )

    assert response.status_code == 200
    assert response.text == ""


def test_an_unreadable_last_event_id_starts_from_the_beginning() -> None:
    response = _client(_finished()).get(
        "/api/audits/abc/events", headers={"Last-Event-ID": "x"}
    )

    assert response.text.startswith("id: 1\n")


def test_an_overlong_last_event_id_starts_from_the_beginning() -> None:
    response = _client(_finished()).get(
        "/api/audits/abc/events", headers={"Last-Event-ID": "9" * 5000}
    )

    assert response.status_code == 200
    assert response.text.startswith("id: 1\n")


def test_the_stream_also_ends_after_an_error_event() -> None:
    events = AuditEvents()
    events.publish("abc", "error", {"message": "Başlangıç sayfası açılamadı."})

    text = _client(events).get("/api/audits/abc/events").text

    assert text.startswith("id: 1\nevent: error\n")
    assert "Başlangıç sayfası açılamadı." in text


def test_an_unknown_audit_has_no_stream() -> None:
    assert _client(AuditEvents()).get("/api/audits/nope/events").status_code == 404


def test_a_forgotten_audit_has_no_stream() -> None:
    events = _finished()

    events.forget("abc")

    assert not events.known("abc")
    assert _client(events).get("/api/audits/abc/events").status_code == 404


async def test_a_quiet_stream_sends_a_blank_comment_line_until_news_arrives() -> None:
    events = AuditEvents()
    events.publish("abc", "step", {"step": "collect"})
    stream = events.stream("abc", after=0, keepalive_seconds=0.001)

    assert (await anext(stream)).startswith("id: 1\nevent: step\n")
    assert await anext(stream) == ":\n\n"  # nothing happened for a keep-alive period
    events.publish("abc", "done", {})
    assert (await anext(stream)).startswith("id: 2\nevent: done\n")
    assert [chunk async for chunk in stream] == []


async def test_events_published_while_the_stream_is_sending_are_not_lost() -> None:
    events = AuditEvents()
    events.publish("abc", "page", {"number": 1})
    events.publish("abc", "page", {"number": 2})
    stream = events.stream("abc", after=0)

    first = await anext(stream)
    # The audit ends while the stream is still handing over the earlier events.
    events.publish("abc", "step", {"step": "save"})
    events.publish("abc", "done", {})
    rest = [chunk async for chunk in stream]

    assert first.startswith("id: 1\nevent: page\n")
    assert [chunk.split("\n")[1] for chunk in rest] == [
        "event: page",
        "event: step",
        "event: done",
    ]
