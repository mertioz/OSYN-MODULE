import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

from app.runtime.models import (
    JobError,
    JobProgress,
    JobRecord,
    JobState,
    RuntimeEvent,
)
from app.runtime.storage import MemoryStore, SCHEMA_VERSION, SQLiteStore, StoreError


def completed_job(
    identifier: str,
    *,
    state: JobState = JobState.SUCCEEDED,
    finished_at: str = "2026-08-28T10:00:00.000Z",
) -> JobRecord:
    return JobRecord(
        id=identifier,
        name=f"job.{identifier}",
        state=state,
        created_at="2026-08-28T09:59:00.000Z",
        started_at="2026-08-28T09:59:01.000Z",
        finished_at=finished_at,
        resources=("pico",),
        simulation=True,
        progress=JobProgress(2, 2, "done"),
        result={"id": identifier} if state is JobState.SUCCEEDED else None,
        error=(
            JobError("job_failed", "OSError", "failure")
            if state is JobState.FAILED
            else None
        ),
    )


def runtime_event(identifier: str, occurred_at: str) -> RuntimeEvent:
    return RuntimeEvent(
        id=identifier,
        sequence=int(identifier.strip("e") or 0),
        event_type="job.succeeded",
        source="tests",
        occurred_at=occurred_at,
        payload={"id": identifier},
        simulation=True,
    )


class MemoryStoreTests(unittest.TestCase):
    def test_job_retention_keeps_only_latest_entries(self):
        store = MemoryStore(job_retention=2)

        for index in range(3):
            store.save_job(completed_job(str(index)))

        self.assertEqual([job.id for job in store.list_jobs()], ["2", "1"])

    def test_event_retention_keeps_only_latest_entries(self):
        store = MemoryStore(event_retention=2)

        for index in range(3):
            store.save_event(runtime_event(f"e{index}", f"2026-08-28T10:00:0{index}.000Z"))

        self.assertEqual([event.id for event in store.list_events()], ["e2", "e1"])

    def test_non_terminal_job_is_not_persisted(self):
        store = MemoryStore()
        job = completed_job("queued")
        job.state = JobState.QUEUED
        job.finished_at = None

        with self.assertRaises(StoreError):
            store.save_job(job)

    def test_purge_can_target_old_entries_without_touching_new_ones(self):
        store = MemoryStore()
        store.save_job(completed_job("old", finished_at="2026-08-27T10:00:00.000Z"))
        store.save_job(completed_job("new", finished_at="2026-08-29T10:00:00.000Z"))

        removed = store.purge_jobs("2026-08-28T00:00:00.000Z")

        self.assertEqual(removed, 1)
        self.assertEqual(store.list_jobs()[0].id, "new")

    def test_purge_categories_are_independent(self):
        store = MemoryStore()
        store.save_job(completed_job("one"))
        store.save_event(runtime_event("e1", "2026-08-28T10:00:00.000Z"))

        self.assertEqual(store.purge_jobs(), 1)
        self.assertEqual(len(store.list_events()), 1)
        self.assertEqual(store.purge_events(), 1)

    def test_health_identifies_in_memory_backend(self):
        health = MemoryStore().health()

        self.assertEqual(health["status"], "AVAILABLE")
        self.assertEqual(health["backend"], "memory")
        self.assertEqual(health["schema_version"], SCHEMA_VERSION)


class SQLiteStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.path = Path(self.temporary_directory.name) / "nested" / "runtime.db"

    def build_store(self, **overrides) -> SQLiteStore:
        return SQLiteStore(self.path, **overrides)

    def test_initialization_creates_parent_database_and_versioned_schema(self):
        store = self.build_store()

        health = store.health()

        self.assertTrue(self.path.is_file())
        self.assertEqual(health["status"], "AVAILABLE")
        self.assertEqual(health["schema_version"], SCHEMA_VERSION)
        with closing(sqlite3.connect(self.path)) as connection:
            self.assertEqual(
                connection.execute("PRAGMA user_version").fetchone()[0],
                SCHEMA_VERSION,
            )

    def test_completed_job_round_trip_preserves_structured_fields(self):
        store = self.build_store()
        expected = completed_job("success")

        store.save_job(expected)
        actual = store.list_jobs()[0]

        self.assertEqual(actual.to_dict(), expected.to_dict())

    def test_failed_job_round_trip_preserves_structured_error(self):
        store = self.build_store()
        store.save_job(completed_job("failed", state=JobState.FAILED))

        actual = store.list_jobs()[0]

        self.assertEqual(actual.error.code, "job_failed")
        self.assertEqual(actual.error.error_type, "OSError")

    def test_event_round_trip_uses_persistent_sequence(self):
        store = self.build_store()
        store.save_event(runtime_event("e7", "2026-08-28T10:00:07.000Z"))

        actual = store.list_events()[0]

        self.assertEqual(actual.id, "e7")
        self.assertGreater(actual.sequence, 0)
        self.assertTrue(actual.simulation)

    def test_job_retention_is_enforced_on_every_write(self):
        store = self.build_store(job_retention=2)

        for index in range(3):
            store.save_job(
                completed_job(
                    str(index), finished_at=f"2026-08-28T10:00:0{index}.000Z"
                )
            )

        self.assertEqual([job.id for job in store.list_jobs()], ["2", "1"])

    def test_event_retention_is_enforced_on_every_write(self):
        store = self.build_store(event_retention=2)

        for index in range(3):
            store.save_event(runtime_event(f"e{index}", f"2026-08-28T10:00:0{index}.000Z"))

        self.assertEqual([event.id for event in store.list_events()], ["e2", "e1"])

    def test_safe_purge_only_removes_selected_category(self):
        store = self.build_store()
        store.save_job(completed_job("one"))
        store.save_event(runtime_event("e1", "2026-08-28T10:00:00.000Z"))

        removed = store.purge_jobs()

        self.assertEqual(removed, 1)
        self.assertEqual(store.list_jobs(), [])
        self.assertEqual(len(store.list_events()), 1)

    def test_timestamp_purge_keeps_recent_rows(self):
        store = self.build_store()
        store.save_event(runtime_event("e1", "2026-08-27T10:00:00.000Z"))
        store.save_event(runtime_event("e2", "2026-08-29T10:00:00.000Z"))

        removed = store.purge_events("2026-08-28T00:00:00.000Z")

        self.assertEqual(removed, 1)
        self.assertEqual(store.list_events()[0].id, "e2")

    def test_newer_unknown_schema_is_reported_without_overwrite(self):
        self.path.parent.mkdir(parents=True)
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute("PRAGMA user_version = 99")

        store = self.build_store()

        self.assertEqual(store.health()["status"], "ERROR")
        with self.assertRaisesRegex(StoreError, "plus recent"):
            store.list_jobs()
        with closing(sqlite3.connect(self.path)) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 99)

    def test_unusable_parent_path_becomes_health_error(self):
        parent_file = Path(self.temporary_directory.name) / "not-a-directory"
        parent_file.write_text("file", encoding="utf-8")

        store = SQLiteStore(parent_file / "runtime.db")

        self.assertEqual(store.health()["status"], "ERROR")
        with self.assertRaises(StoreError):
            store.list_events()

    def test_concurrent_writes_are_serialized_safely(self):
        store = self.build_store(event_retention=100)

        def write_events(worker: int) -> None:
            for index in range(10):
                identifier = f"e{worker}{index}"
                store.save_event(
                    runtime_event(identifier, f"2026-08-28T10:{worker:02d}:{index:02d}.000Z")
                )

        threads = [threading.Thread(target=write_events, args=(worker,)) for worker in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(len(store.list_events(100)), 40)
        self.assertEqual(store.health()["events"], 40)


if __name__ == "__main__":
    unittest.main()
