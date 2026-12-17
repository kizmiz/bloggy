"""Shared SSE event fan-out: one DB poll per tenant, many subscribers."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.concurrency import run_in_threadpool

log = logging.getLogger("bloggy.events")

Fetcher = Callable[[int, str], Awaitable[list[dict[str, Any]]] | list[dict[str, Any]]]


class EventHub:
    def __init__(
        self,
        fetch: Fetcher,
        *,
        poll_interval: float = 0.4,
        queue_size: int = 1000,
    ) -> None:
        self._fetch = fetch
        self._poll_interval = poll_interval
        self._queue_size = queue_size
        self._subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._tasks: dict[str, asyncio.Task] = {}
        self._last_ids: dict[str, int] = {}

    async def subscribe(self, tenant: str, after: int) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=self._queue_size)
        self._subscribers[tenant].add(queue)
        if tenant not in self._tasks:
            self._last_ids.setdefault(tenant, after)
            self._tasks[tenant] = asyncio.create_task(self._poll(tenant))
        cursor = after
        for _ in range(1000):
            events = await run_in_threadpool(self._fetch, cursor, tenant)
            if not events:
                break
            for event in events:
                self._offer(queue, event)
            newest = int(events[-1]["id"])
            if newest <= cursor:
                break
            cursor = newest
            if len(events) < 200:
                break
        return queue

    def unsubscribe(self, tenant: str, queue: asyncio.Queue) -> None:
        subscribers = self._subscribers.get(tenant)
        if not subscribers:
            return
        subscribers.discard(queue)
        if not subscribers:
            task = self._tasks.pop(tenant, None)
            if task is not None:
                task.cancel()
            self._subscribers.pop(tenant, None)

    def _offer(self, queue: asyncio.Queue, event: dict[str, Any]) -> None:
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def _poll(self, tenant: str) -> None:
        while True:
            await asyncio.sleep(self._poll_interval)
            try:
                after = self._last_ids.get(tenant, 0)
                events = await run_in_threadpool(self._fetch, after, tenant)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - a bad poll must not kill fan-out
                log.exception("Event poll failed for tenant %s", tenant)
                continue
            if not events:
                continue
            self._last_ids[tenant] = max(
                self._last_ids.get(tenant, 0), int(events[-1]["id"])
            )
            for queue in list(self._subscribers.get(tenant, ())):
                for event in events:
                    self._offer(queue, event)
