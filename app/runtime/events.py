from __future__ import annotations

import logging
import queue
import threading
import uuid
from collections import deque
from typing import Any

from app.runtime.models import RuntimeEvent, utc_now
from app.runtime.storage import RuntimeStore, StoreError


class EventSubscription:
    def __init__(
        self,
        bus: EventBus,
        identifier: int,
        event_queue: queue.Queue[RuntimeEvent],
    ) -> None:
        self._bus = bus
        self._identifier = identifier
        self._queue = event_queue
        self._closed = False

    def get(self, timeout: float | None = None) -> RuntimeEvent:
        return self._queue.get(timeout=timeout)

    def close(self) -> None:
        if not self._closed:
            self._bus._unsubscribe(self._identifier)
            self._closed = True

    def __enter__(self) -> EventSubscription:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class EventBus:
    """Thread-safe bounded event history with bounded live subscriptions."""

    def __init__(
        self,
        capacity: int = 200,
        store: RuntimeStore | None = None,
    ) -> None:
        if capacity < 1:
            raise ValueError("la capacite du bus doit etre positive")
        self.capacity = capacity
        self._events: deque[RuntimeEvent] = deque(maxlen=capacity)
        self._store = store
        self._lock = threading.RLock()
        self._subscribers: dict[int, queue.Queue[RuntimeEvent]] = {}
        self._next_subscriber = 1
        self._sequence = 0
        self._dropped = 0
        self._subscriber_dropped = 0
        self._persistence_errors = 0
        self._logger = logging.getLogger("osyn.runtime.events")

    def publish(
        self,
        event_type: str,
        *,
        source: str = "runtime",
        payload: dict[str, Any] | None = None,
        simulation: bool = False,
        persist: bool = True,
        retain: bool = True,
    ) -> RuntimeEvent:
        if not isinstance(event_type, str) or not event_type.strip():
            raise ValueError("event_type doit etre une chaine non vide")
        if not isinstance(source, str) or not source.strip():
            raise ValueError("source doit etre une chaine non vide")
        with self._lock:
            self._sequence += 1
            event = RuntimeEvent(
                id=uuid.uuid4().hex,
                sequence=self._sequence,
                event_type=event_type.strip(),
                source=source.strip(),
                occurred_at=utc_now(),
                payload=payload or {},
                simulation=simulation,
            )
            if retain:
                if len(self._events) == self.capacity:
                    self._dropped += 1
                self._events.append(event)
            subscribers = tuple(self._subscribers.values())

        for subscriber in subscribers:
            while True:
                try:
                    subscriber.put_nowait(event)
                    break
                except queue.Full:
                    try:
                        subscriber.get_nowait()
                    except queue.Empty:
                        continue
                    with self._lock:
                        self._subscriber_dropped += 1

        if persist and self._store is not None:
            try:
                self._store.save_event(event)
            except StoreError as exc:
                with self._lock:
                    self._persistence_errors += 1
                self._logger.error("Evenement non persiste (%s) : %s", event_type, exc)
        return event

    @property
    def revision(self):
        with self._lock:
            return self._sequence

    def changed(self, section):
        """Coalescible UI invalidation; no payload data, log or history write."""
        return self.publish("state.changed", source=section, payload={"section": section}, persist=False, retain=False)

    def snapshot(self, limit: int | None = None) -> list[RuntimeEvent]:
        if limit is not None and limit < 1:
            raise ValueError("limit doit etre positif")
        with self._lock:
            values = list(reversed(self._events))
            if limit is not None:
                values = values[:limit]
            return [RuntimeEvent.from_dict(value.to_dict()) for value in values]

    def subscribe(self, capacity: int | None = None) -> EventSubscription:
        queue_capacity = capacity if capacity is not None else self.capacity
        if queue_capacity < 1:
            raise ValueError("la capacite d'abonnement doit etre positive")
        with self._lock:
            identifier = self._next_subscriber
            self._next_subscriber += 1
            event_queue: queue.Queue[RuntimeEvent] = queue.Queue(
                maxsize=queue_capacity
            )
            self._subscribers[identifier] = event_queue
        return EventSubscription(self, identifier, event_queue)

    def _unsubscribe(self, identifier: int) -> None:
        with self._lock:
            self._subscribers.pop(identifier, None)

    def health(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": "AVAILABLE",
                "capacity": self.capacity,
                "in_memory": len(self._events),
                "dropped": self._dropped,
                "subscribers": len(self._subscribers),
                "subscriber_dropped": self._subscriber_dropped,
                "persistence_errors": self._persistence_errors,
            }
