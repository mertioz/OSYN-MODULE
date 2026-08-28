import unittest

from app.configuration import RuntimeSettings
from app.runtime.jobs import SimulationDisabledError
from app.runtime.models import JobState
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore


class RuntimeSimulationTests(unittest.TestCase):
    def build_service(self, enabled: bool) -> tuple[RuntimeService, MemoryStore]:
        settings = RuntimeSettings(
            max_workers=2,
            queue_capacity=4,
            event_capacity=20,
            job_retention=50,
            event_retention=100,
            simulation_enabled=enabled,
        )
        store = MemoryStore(job_retention=50, event_retention=100)
        service = RuntimeService(settings, store=store)
        self.addCleanup(service.close)
        return service, store

    def test_simulation_is_disabled_by_default(self):
        service, _store = self.build_service(False)

        self.assertFalse(service.health()["simulation"]["enabled"])
        self.assertEqual(service.health()["simulation"]["label"], "DISABLED")
        with self.assertRaises(SimulationDisabledError):
            service.submit_demo("success")

    def test_success_demo_is_software_only_and_labeled(self):
        service, _store = self.build_service(True)

        completed = service.run_demo("success", timeout=1, delay=0)

        self.assertIs(completed.state, JobState.SUCCEEDED)
        self.assertTrue(completed.simulation)
        self.assertEqual(completed.resources, ())
        self.assertTrue(completed.result["simulation"])
        self.assertFalse(service.health()["simulation"]["hardware_access"])

    def test_progress_demo_reaches_one_hundred_percent(self):
        service, _store = self.build_service(True)

        completed = service.run_demo("progress", timeout=1, delay=0)

        self.assertIs(completed.state, JobState.SUCCEEDED)
        self.assertEqual(completed.progress.current, 5)
        self.assertEqual(completed.progress.percent, 100.0)

    def test_failure_demo_becomes_structured_job_failure(self):
        service, _store = self.build_service(True)

        completed = service.run_demo("failure", timeout=1, delay=0)

        self.assertIs(completed.state, JobState.FAILED)
        self.assertEqual(completed.error.code, "job_failed")
        self.assertEqual(completed.error.error_type, "DemoFailure")

    def test_cancellation_demo_cooperates_with_request(self):
        service, _store = self.build_service(True)

        completed = service.run_demo("cancellation", timeout=1, delay=0.005)

        self.assertIs(completed.state, JobState.CANCELLED)
        self.assertEqual(completed.error.code, "job_cancelled")

    def test_completed_demo_and_lifecycle_events_are_persisted(self):
        service, store = self.build_service(True)

        completed = service.run_demo("success", timeout=1, delay=0)

        self.assertEqual(store.list_jobs()[0].id, completed.id)
        event_types = [event.event_type for event in store.list_events()]
        self.assertIn("job.queued", event_types)
        self.assertIn("job.succeeded", event_types)
        self.assertNotIn("job.progress", event_types)

    def test_service_history_deduplicates_memory_and_persistence(self):
        service, _store = self.build_service(True)
        completed = service.run_demo("success", timeout=1, delay=0)

        history = service.list_jobs()

        self.assertEqual(history["summary"]["total"], 1)
        self.assertEqual(history["jobs"][0]["id"], completed.id)

    def test_safe_purge_reports_each_category(self):
        service, _store = self.build_service(True)
        service.run_demo("success", timeout=1, delay=0)

        jobs = service.purge_jobs()
        events = service.purge_events()

        self.assertEqual(jobs["resource"], "jobs")
        self.assertEqual(jobs["purged"], 1)
        self.assertGreaterEqual(events["purged"], 3)


if __name__ == "__main__":
    unittest.main()
