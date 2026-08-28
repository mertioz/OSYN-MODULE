import threading
import time
import unittest

from app.runtime.events import EventBus
from app.runtime.jobs import (
    InvalidJobTransition,
    JobManager,
    JobNotFoundError,
    JobQueueFullError,
    SimulationDisabledError,
    validate_transition,
)
from app.runtime.models import JobState
from app.runtime.storage import MemoryStore


class JobManagerTests(unittest.TestCase):
    def build_manager(self, **overrides):
        store = overrides.pop("store", MemoryStore())
        bus = overrides.pop("event_bus", EventBus(store=store))
        manager = JobManager(store=store, event_bus=bus, **overrides)
        self.addCleanup(manager.shutdown, wait=True, cancel_pending=True)
        return manager, store, bus

    def test_success_has_explicit_transitions_timestamps_and_result(self):
        manager, store, bus = self.build_manager(max_workers=1)

        submitted = manager.submit("success", lambda _context: {"answer": 42})
        completed = manager.wait(submitted.id, timeout=1)

        self.assertIs(completed.state, JobState.SUCCEEDED)
        self.assertIsNotNone(completed.started_at)
        self.assertIsNotNone(completed.finished_at)
        self.assertEqual(completed.result, {"answer": 42})
        self.assertEqual(store.list_jobs()[0].id, completed.id)
        self.assertEqual(
            [event.event_type for event in reversed(bus.snapshot())],
            ["job.queued", "job.started", "job.succeeded"],
        )

    def test_failure_is_structured_and_does_not_escape_worker(self):
        manager, store, _bus = self.build_manager(max_workers=1)

        def fail(_context):
            raise OSError("test failure")

        completed = manager.wait(manager.submit("failure", fail).id, timeout=1)

        self.assertIs(completed.state, JobState.FAILED)
        self.assertEqual(completed.error.code, "job_failed")
        self.assertEqual(completed.error.error_type, "OSError")
        self.assertEqual(store.list_jobs()[0].error.message, "test failure")

    def test_progress_is_available_but_not_persisted_as_event(self):
        manager, store, _bus = self.build_manager(max_workers=1)

        def report(context):
            context.progress(1, 4, "first")
            context.progress(4, 4, "done")
            return "ok"

        completed = manager.wait(manager.submit("progress", report).id, timeout=1)

        self.assertEqual(completed.progress.percent, 100.0)
        self.assertEqual(completed.progress.message, "done")
        self.assertNotIn(
            "job.progress", [event.event_type for event in store.list_events(20)]
        )

    def test_running_job_supports_cooperative_cancellation(self):
        manager, _store, _bus = self.build_manager(max_workers=1)
        started = threading.Event()

        def cancellable(context):
            started.set()
            context.sleep(2)

        record = manager.submit("cancel", cancellable)
        self.assertTrue(started.wait(0.5))
        self.assertTrue(manager.cancel(record.id))
        completed = manager.wait(record.id, timeout=1)

        self.assertIs(completed.state, JobState.CANCELLED)
        self.assertEqual(completed.error.code, "job_cancelled")
        self.assertFalse(manager.cancel(record.id))

    def test_queued_job_can_be_cancelled_before_start(self):
        manager, store, _bus = self.build_manager(max_workers=1, queue_capacity=2)
        started = threading.Event()
        release = threading.Event()

        def blocker(context):
            started.set()
            while not release.wait(0.01):
                context.check_cancelled()

        first = manager.submit("blocker", blocker)
        self.assertTrue(started.wait(0.5))
        second = manager.submit("queued", lambda _context: "unexpected")
        self.assertTrue(manager.cancel(second.id))
        release.set()

        self.assertIs(manager.wait(second.id, timeout=1).state, JobState.CANCELLED)
        self.assertIs(manager.wait(first.id, timeout=1).state, JobState.SUCCEEDED)
        self.assertEqual(len(store.list_jobs()), 2)

    def test_worker_and_queue_capacity_are_strictly_bounded(self):
        manager, _store, _bus = self.build_manager(max_workers=1, queue_capacity=1)
        started = threading.Event()
        release = threading.Event()

        def blocker(_context):
            started.set()
            release.wait(1)

        first = manager.submit("running", blocker)
        self.assertTrue(started.wait(0.5))
        second = manager.submit("queued", lambda _context: None)
        with self.assertRaises(JobQueueFullError):
            manager.submit("overflow", lambda _context: None)
        release.set()
        manager.wait(first.id, timeout=1)
        manager.wait(second.id, timeout=1)

    def test_same_resource_is_never_used_concurrently(self):
        manager, _store, _bus = self.build_manager(max_workers=2)
        guard = threading.Lock()
        active = 0
        maximum = 0

        def resource_job(context):
            nonlocal active, maximum
            with guard:
                active += 1
                maximum = max(maximum, active)
            context.sleep(0.03)
            with guard:
                active -= 1

        first = manager.submit("one", resource_job, resources=("pico",))
        second = manager.submit("two", resource_job, resources=("pico",))
        manager.wait(first.id, timeout=1)
        manager.wait(second.id, timeout=1)

        self.assertEqual(maximum, 1)

    def test_different_resources_can_run_concurrently(self):
        manager, _store, _bus = self.build_manager(max_workers=2)
        barrier = threading.Barrier(2)

        def rendezvous(_context):
            barrier.wait(timeout=0.5)
            return True

        first = manager.submit("pico", rendezvous, resources=("pico",))
        second = manager.submit("ir", rendezvous, resources=("infrared",))

        self.assertIs(manager.wait(first.id, timeout=1).state, JobState.SUCCEEDED)
        self.assertIs(manager.wait(second.id, timeout=1).state, JobState.SUCCEEDED)

    def test_multiple_resources_are_normalized_and_reserved_atomically(self):
        manager, _store, _bus = self.build_manager(max_workers=1)

        record = manager.submit(
            "multi",
            lambda _context: True,
            resources=("proxmark", "pico", "pico"),
        )
        completed = manager.wait(record.id, timeout=1)

        self.assertEqual(completed.resources, ("pico", "proxmark"))

    def test_unknown_resource_is_rejected_before_submission(self):
        manager, _store, _bus = self.build_manager()

        with self.assertRaisesRegex(ValueError, "ressource logique inconnue"):
            manager.submit("bad", lambda _context: None, resources=("radio",))

    def test_simulation_is_disabled_unless_explicitly_enabled(self):
        manager, _store, _bus = self.build_manager(simulation_enabled=False)

        with self.assertRaises(SimulationDisabledError):
            manager.submit("demo", lambda _context: None, simulation=True)

    def test_enabled_simulation_is_clearly_marked(self):
        manager, _store, bus = self.build_manager(simulation_enabled=True)

        record = manager.submit("demo", lambda _context: True, simulation=True)
        completed = manager.wait(record.id, timeout=1)

        self.assertTrue(completed.simulation)
        self.assertTrue(all(event.simulation for event in bus.snapshot()))
        self.assertTrue(
            all(event.payload["label"] == "SIMULATION" for event in bus.snapshot())
        )

    def test_non_json_result_becomes_structured_failure(self):
        manager, _store, _bus = self.build_manager()

        completed = manager.wait(
            manager.submit("bad-result", lambda _context: object()).id,
            timeout=1,
        )

        self.assertIs(completed.state, JobState.FAILED)
        self.assertEqual(completed.error.error_type, "TypeError")

    def test_oversized_result_is_rejected_to_bound_runtime_memory(self):
        manager, _store, _bus = self.build_manager()

        completed = manager.wait(
            manager.submit("large-result", lambda _context: "x" * 70_000).id,
            timeout=1,
        )

        self.assertIs(completed.state, JobState.FAILED)
        self.assertEqual(completed.error.error_type, "ValueError")
        self.assertIn("volumineuse", completed.error.message)

    def test_wait_timeout_and_unknown_job_are_controlled(self):
        manager, _store, _bus = self.build_manager(max_workers=1)
        release = threading.Event()
        record = manager.submit("slow", lambda _context: release.wait(1))

        with self.assertRaises(TimeoutError):
            manager.wait(record.id, timeout=0.001)
        with self.assertRaises(JobNotFoundError):
            manager.get("missing")
        release.set()
        manager.wait(record.id, timeout=1)

    def test_invalid_state_transition_is_rejected(self):
        with self.assertRaises(InvalidJobTransition):
            validate_transition(JobState.QUEUED, JobState.SUCCEEDED)
        with self.assertRaises(InvalidJobTransition):
            validate_transition(JobState.SUCCEEDED, JobState.RUNNING)

    def test_shutdown_rejects_new_jobs(self):
        manager, _store, _bus = self.build_manager()
        manager.shutdown()

        with self.assertRaisesRegex(RuntimeError, "arrete"):
            manager.submit("late", lambda _context: None)


if __name__ == "__main__":
    unittest.main()
