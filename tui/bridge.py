from __future__ import annotations

from collections import deque


class EventBridge:
    """Thread-safe event queue for worker→TUI communication.

    Same pattern as war-games TUI bridge — push events from any thread,
    drain them in the Textual event loop.
    """

    def __init__(self, maxlen: int = 1000):
        self._queue: deque[tuple[str, dict]] = deque(maxlen=maxlen)

    def push(self, event_type: str, data: dict) -> None:
        self._queue.append((event_type, data))

    async def async_push(self, event_type: str, data: dict) -> None:
        self._queue.append((event_type, data))

    def drain(self) -> list[tuple[str, dict]]:
        events = list(self._queue)
        self._queue.clear()
        return events
