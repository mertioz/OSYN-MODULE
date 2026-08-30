from __future__ import annotations

import logging
import time
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from app.configuration import PROJECT_ROOT, RuntimeSettings
from app.runtime.events import EventBus
from app.runtime.jobs import JobFunction, JobManager
from app.runtime.models import JobRecord, JobState, LogicalResource, RuntimeEvent
from app.runtime.simulation import DemoKind, build_demo_job
from app.runtime.storage import RuntimeStore, SQLiteStore, StoreError


class RuntimeService:
    """Composition root for jobs, events, persistence and simulation."""

    def __init__(
        self,
        settings: RuntimeSettings,
        *,
        store: RuntimeStore | None = None,
        simulation_enabled: bool | None = None,
    ) -> None:
        self.settings = settings
        self.simulation_enabled = (
            settings.simulation_enabled
            if simulation_enabled is None
            else simulation_enabled
        )
        database_path = Path(settings.database_path)
        if not database_path.is_absolute():
            database_path = PROJECT_ROOT / database_path
        self.store = store if store is not None else SQLiteStore(
            database_path,
            job_retention=settings.job_retention,
            event_retention=settings.event_retention,
        )
        self.events_bus = EventBus(settings.event_capacity, self.store)
        self.jobs_manager = JobManager(
            max_workers=settings.max_workers,
            queue_capacity=settings.queue_capacity,
            history_capacity=settings.job_retention,
            event_bus=self.events_bus,
            store=self.store,
            simulation_enabled=self.simulation_enabled,
        )
        self._closed = False
        self._logger = logging.getLogger("osyn.runtime")
        self._logger.info(
            "Runtime demarre : workers=%d, simulation=%s",
            settings.max_workers,
            self.simulation_enabled,
        )

    def health(self) -> dict[str, Any]:
        storage = self.store.health()
        jobs = self.jobs_manager.health()
        events = self.events_bus.health()
        status = (
            "ERROR"
            if storage["status"] == "ERROR" or events["persistence_errors"]
            else "AVAILABLE"
        )
        return {
            "status": status,
            "storage": storage,
            "jobs": jobs,
            "events": events,
            "simulation": {
                "enabled": self.simulation_enabled,
                "label": (
                    "SIMULATION - AUCUN MATERIEL"
                    if self.simulation_enabled
                    else "DISABLED"
                ),
                "hardware_access": False,
            },
        }

    def list_jobs(self, limit: int = 100) -> dict[str, Any]:
        persisted, storage_error = self._read_jobs(limit)
        live = self.jobs_manager.list(limit)
        merged: dict[str, JobRecord] = {job.id: job for job in persisted}
        merged.update({job.id: job for job in live})
        jobs = sorted(
            merged.values(), key=lambda job: job.created_at, reverse=True
        )[:limit]
        counts = Counter(job.state.value for job in jobs)
        return {
            "jobs": [job.to_dict() for job in jobs],
            "summary": {
                "total": len(jobs),
                "by_state": {state.value: counts[state.value] for state in JobState},
            },
            "storage_error": storage_error,
        }

    def list_events(self, limit: int = 100) -> dict[str, Any]:
        persisted, storage_error = self._read_events(limit)
        recent = self.events_bus.snapshot(limit)
        merged: dict[str, RuntimeEvent] = {event.id: event for event in persisted}
        merged.update({event.id: event for event in recent})
        events = sorted(
            merged.values(), key=lambda event: event.occurred_at, reverse=True
        )[:limit]
        return {
            "events": [event.to_dict() for event in events],
            "summary": {
                "total": len(events),
                "in_memory_capacity": self.settings.event_capacity,
            },
            "storage_error": storage_error,
        }

    def ui_activity(self, limit: int = 20) -> tuple[dict[str, Any], dict[str, Any]]:
        """Fast in-memory activity for the UI; avoids periodic SQLite reads."""

        if limit < 1:
            raise ValueError("limit doit etre positif")
        jobs = self.jobs_manager.list(limit)
        events = self.events_bus.snapshot(limit)
        return (
            {"jobs": [job.to_dict() for job in jobs]},
            {"events": [event.to_dict() for event in events]},
        )

    def purge_jobs(self) -> dict[str, Any]:
        try:
            removed = self.store.purge_jobs()
            return {"resource": "jobs", "purged": removed, "error": None}
        except StoreError as exc:
            return {
                "resource": "jobs",
                "purged": 0,
                "error": {"type": type(exc).__name__, "message": str(exc)},
            }

    def purge_events(self) -> dict[str, Any]:
        try:
            removed = self.store.purge_events()
            return {"resource": "events", "purged": removed, "error": None}
        except StoreError as exc:
            return {
                "resource": "events",
                "purged": 0,
                "error": {"type": type(exc).__name__, "message": str(exc)},
            }

    def submit_demo(self, kind: str | DemoKind, delay: float = 0.02) -> JobRecord:
        demo = build_demo_job(kind, delay=delay)
        self._logger.warning(
            "Lancement explicite du job %s en mode SIMULATION, sans materiel",
            demo.name,
        )
        return self.jobs_manager.submit(
            demo.name,
            demo.function,
            simulation=True,
        )

    def submit_job(
        self,
        name: str,
        function: JobFunction,
        *,
        resources: Iterable[str | LogicalResource] = (),
    ) -> JobRecord:
        """Public application boundary for non-simulation background work."""

        return self.jobs_manager.submit(
            name,
            function,
            resources=resources,
            simulation=False,
        )

    def run_demo(
        self,
        kind: str | DemoKind,
        *,
        timeout: float = 5.0,
        delay: float = 0.02,
    ) -> JobRecord:
        selected = DemoKind(kind)
        record = self.submit_demo(selected, delay=delay)
        if selected is DemoKind.CANCELLATION:
            deadline = time.monotonic() + min(timeout, 1.0)
            while time.monotonic() < deadline:
                current = self.jobs_manager.get(record.id)
                if current.state is JobState.RUNNING:
                    self.jobs_manager.cancel(record.id)
                    break
                if current.state.terminal:
                    break
                time.sleep(0.005)
        return self.jobs_manager.wait(record.id, timeout=timeout)

    def _read_jobs(self, limit: int) -> tuple[list[JobRecord], dict[str, str] | None]:
        try:
            return self.store.list_jobs(limit), None
        except StoreError as exc:
            return [], {"type": type(exc).__name__, "message": str(exc)}

    def _read_events(
        self, limit: int
    ) -> tuple[list[RuntimeEvent], dict[str, str] | None]:
        try:
            return self.store.list_events(limit), None
        except StoreError as exc:
            return [], {"type": type(exc).__name__, "message": str(exc)}

    def close(self) -> None:
        if not self._closed:
            self.jobs_manager.shutdown(wait=True, cancel_pending=True)
            self._closed = True
            self._logger.info("Runtime arrete")

    def __enter__(self) -> RuntimeService:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()
