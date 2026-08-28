import queue
import threading
import unittest

from app.runtime.events import EventBus
from app.runtime.storage import MemoryStore


class EventBusTests(unittest.TestCase):
    def test_bounded_history_drops_oldest_event(self):
        bus = EventBus(capacity=2)

        bus.publish("one")
        bus.publish("two")
        bus.publish("three")

        self.assertEqual(
            [event.event_type for event in bus.snapshot()], ["three", "two"]
        )
        self.assertEqual(bus.health()["dropped"], 1)

    def test_persisted_events_are_written_to_store(self):
        store = MemoryStore()
        bus = EventBus(store=store)

        event = bus.publish("runtime.ready", payload={"value": 1})

        persisted = store.list_events()
        self.assertEqual(persisted[0].id, event.id)
        self.assertEqual(persisted[0].payload, {"value": 1})

    def test_non_persisted_event_remains_in_memory_only(self):
        store = MemoryStore()
        bus = EventBus(store=store)

        bus.publish("job.progress", persist=False)

        self.assertEqual(len(bus.snapshot()), 1)
        self.assertEqual(store.list_events(), [])

    def test_subscription_receives_published_event(self):
        bus = EventBus()

        with bus.subscribe() as subscription:
            expected = bus.publish("job.started")
            received = subscription.get(timeout=0.1)

        self.assertEqual(received.id, expected.id)
        self.assertEqual(bus.health()["subscribers"], 0)

    def test_slow_subscription_is_bounded_and_keeps_latest(self):
        bus = EventBus()

        with bus.subscribe(capacity=1) as subscription:
            bus.publish("old")
            bus.publish("new")
            received = subscription.get(timeout=0.1)

        self.assertEqual(received.event_type, "new")
        self.assertEqual(bus.health()["subscriber_dropped"], 1)

    def test_empty_subscription_times_out_cleanly(self):
        bus = EventBus()

        with bus.subscribe() as subscription:
            with self.assertRaises(queue.Empty):
                subscription.get(timeout=0.01)

    def test_concurrent_publish_is_thread_safe_and_bounded(self):
        bus = EventBus(capacity=50)

        def publish_many(worker: int) -> None:
            for index in range(50):
                bus.publish(f"worker.{worker}", payload={"index": index})

        threads = [threading.Thread(target=publish_many, args=(index,)) for index in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        snapshot = bus.snapshot()
        self.assertEqual(len(snapshot), 50)
        self.assertEqual(len({event.sequence for event in snapshot}), 50)
        self.assertEqual(bus.health()["dropped"], 150)

    def test_invalid_event_identity_is_rejected(self):
        bus = EventBus()

        with self.assertRaises(ValueError):
            bus.publish("")
        with self.assertRaises(ValueError):
            bus.publish("valid", source="")


if __name__ == "__main__":
    unittest.main()
