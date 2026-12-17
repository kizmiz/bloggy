from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient


def test_ping_appends_event(app_client: TestClient, auth: dict[str, str]) -> None:
    first = app_client.post("/api/v1/ping", headers=auth, json={"message": "one"})
    second = app_client.post("/api/v1/ping", headers=auth, json={"message": "two"})
    assert first.status_code == 200
    assert first.json()["id"] < second.json()["id"]

    events = app_client.get("/api/v1/events/recent?after=0", headers=auth).json()["events"]
    assert [event["payload"]["message"] for event in events] == ["one", "two"]

    after = app_client.get(
        f"/api/v1/events/recent?after={first.json()['id']}", headers=auth
    ).json()["events"]
    assert [event["payload"]["message"] for event in after] == ["two"]


def test_sse_stream_delivers_events(app_client: TestClient, auth: dict[str, str]) -> None:
    app_client.post("/api/v1/ping", headers=auth, json={"message": "streamed"})

    with app_client.stream("GET", "/api/v1/events?after=0", headers=auth) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            if line.startswith("data: "):
                assert '"streamed"' in line
                break


def test_sse_requires_token(app_client: TestClient) -> None:
    response = app_client.get("/api/v1/events")
    assert response.status_code == 401


def test_sse_resumes_from_last_event_id(app_client: TestClient, auth: dict[str, str]) -> None:
    first = app_client.post("/api/v1/ping", headers=auth, json={"message": "one"}).json()
    app_client.post("/api/v1/ping", headers=auth, json={"message": "two"})

    headers = {**auth, "Last-Event-ID": str(first["id"])}
    with app_client.stream("GET", "/api/v1/events", headers=headers) as response:
        assert response.status_code == 200
        seen: list[str] = []
        for line in response.iter_lines():
            if line.startswith("data: "):
                seen.append(line)
                break
        assert len(seen) == 1
        assert '"two"' in seen[0]
        assert '"one"' not in seen[0]


@pytest.mark.asyncio
async def test_event_hub_fans_out_with_one_poll() -> None:
    from bloggy.api.events import EventHub

    events = [{"id": 1, "type": "ping"}]
    calls: list[tuple[int, str]] = []

    def fetch(after: int, tenant: str) -> list[dict]:
        calls.append((after, tenant))
        return [event for event in events if event["id"] > after]

    hub = EventHub(fetch, poll_interval=0.05)
    first = await hub.subscribe("local", 0)
    second = await hub.subscribe("local", 0)
    assert (await first.get())["id"] == 1
    assert (await second.get())["id"] == 1

    events.append({"id": 2, "type": "ping"})

    async def wait_for_two(queue: asyncio.Queue) -> dict:
        while True:
            event = await asyncio.wait_for(queue.get(), timeout=2)
            if event["id"] == 2:
                return event

    assert (await wait_for_two(first))["type"] == "ping"
    assert (await wait_for_two(second))["type"] == "ping"
    # Catch-up fetches per subscriber, then one shared poller for both queues.
    assert len(calls) >= 3
    assert any(call[0] == 0 for call in calls)
    hub.unsubscribe("local", first)
    hub.unsubscribe("local", second)


@pytest.mark.asyncio
async def test_event_hub_subscribe_does_not_advance_shared_cursor() -> None:
    from bloggy.api.events import EventHub

    def fetch(after: int, tenant: str) -> list[dict]:
        return [{"id": 5, "type": "ping"}] if after < 5 else []

    hub = EventHub(fetch, poll_interval=0.05)
    queue = await hub.subscribe("local", 0)
    assert (await queue.get())["id"] == 5
    assert hub._last_ids["local"] == 0
    hub.unsubscribe("local", queue)


def test_recent_events_latest_returns_newest(app_client: TestClient, auth: dict[str, str]) -> None:
    for index in range(3):
        app_client.post("/api/v1/ping", headers=auth, json={"message": f"m{index}"})
    latest = app_client.get("/api/v1/events/recent?latest=1&limit=2", headers=auth).json()
    messages = [event["payload"]["message"] for event in latest["events"]]
    assert messages == ["m1", "m2"]
