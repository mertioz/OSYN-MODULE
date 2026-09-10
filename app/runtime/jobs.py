from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterable, Mapping
from contextlib import contextmanager
from typing import Any

from app.runtime.events import EventBus
from app.runtime.models import (
    JobError,
    JobProgress,
    JobRecord,
    JobState,
    LogicalResource,
    json_value,
    utc_now,
)
from app.runtime.storage import RuntimeStore, StoreError


JobFunction = Callable[["JobContext"], Any]


class JobManagerError(RuntimeError):
    pass


class JobQueueFullError(JobManagerError):
    pass


class JobNotFoundError(JobManagerError):
    pass


class JobCancelled(JobManagerError):
    pass


class SimulationDisabledError(JobManagerError):
    pass


class InvalidJobTransition(JobManagerError):
    pass


ALLOWED_TRANSITIONS = {
    JobState.QUEUED: {JobState.RUNNING, JobState.CANCELLED},
    JobState.RUNNING: {
        JobState.SUCCEEDED,
        JobState.FAILED,
        JobState.CANCELLED,
    },
    JobState.SUCCEEDED: set(),
    JobState.FAILED: set(),
    JobState.CANCELLED: set(),
}


def _job_error(exc: Exception) -> JobError:
    """Preserve structured backend failures without coupling runtime to a backend."""

    payload: Mapping[str, Any] = {}
    serializer = getattr(exc, "to_dict", None)
    if callable(serializer):
        try:
            candidate = serializer()
        except Exception:
            candidate = None
        if isinstance(candidate, Mapping):
            payload = candidate
    if not payload:
        return JobError(
            code="job_failed",
            error_type=type(exc).__name__,
            message=str(exc) or type(exc).__name__,
        )

    nested_details = payload.get("details")
    details = dict(nested_details) if isinstance(nested_details, Mapping) else {}
    for key in ("backend", "operation", "retryable"):
        if key in payload:
            details[key] = payload[key]
    return JobError(
        code=str(payload.get("code") or "job_failed"),
        error_type=type(exc).__name__,
        message=str(payload.get("message") or str(exc) or type(exc).__name__),
        details=details,
    )


def validate_transition(current: JobState, target: JobState) -> None:
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidJobTransition(f"transition interdite : {current.value} -> {target.value}")


class ResourceLockManager:
    """Atomically reserves known logical resources for one job at a time."""

    def __init__(self) -> None:
        self._owners: dict[str, str] = {}
        self._condition = threading.Condition(threading.RLock())

    @staticmethod
    def normalize(resources: Iterable[str | LogicalResource]) -> tuple[str, ...]:
        normalized: set[str] = set()
        for resource in resources:
            try:
                normalized.add(LogicalResource(resource).value)
            except (TypeError, ValueError) as exc:
                allowed = ", ".join(item.value for item in LogicalResource)
                raise ValueError(
                    f"ressource logique inconnue {resource!r} (attendues : {allowed})"
                ) from exc
        return tuple(sorted(normalized))

    @contextmanager
    def reserve(
        self,
        job_id: str,
        resources: tuple[str, ...],
        cancellation: threading.Event,
    ):
        with self._condition:
            while any(resource in self._owners for resource in resources):
                if cancellation.is_set():
                    raise JobCancelled("annulation pendant l'attente d'une ressource")
                self._condition.wait(timeout=0.05)
            if cancellation.is_set():
                raise JobCancelled("job annule avant la reservation des ressources")
            for resource in resources:
                self._owners[resource] = job_id
        try:
            yield
        finally:
            with self._condition:
                for resource in resources:
                    if self._owners.get(resource) == job_id:
                        del self._owners[resource]
                self._condition.notify_all()

    def health(self) -> dict[str, Any]:
        with self._condition:
            return {
                "supported": [resource.value for resource in LogicalResource],
                "locked": dict(sorted(self._owners.items())),
            }

    @contextmanager
    def try_reserve(self, owner, resources):
        """Nonblocking background claim, shared with foreground job resources."""
        with self._condition:
            acquired = not any(resource in self._owners for resource in resources)
            if acquired:
                for resource in resources:
                    self._owners[resource] = owner
        try:
            yield acquired
        finally:
            if acquired:
                with self._condition:
                    for resource in resources:
                        if self._owners.get(resource) == owner:
                            del self._owners[resource]
                    self._condition.notify_all()


class JobContext:
    def __init__(
        self,
        job_id: str,
        cancellation: threading.Event,
        progress_callback: Callable[[str, JobProgress], None],
    ) -> None:
        self.job_id = job_id
        self._cancellation = cancellation
        self._progress_callback = progress_callback

    @property
    def cancellation_requested(self) -> bool:
        return self._cancellation.is_set()

    def check_cancelled(self) -> None:
        if self.cancellation_requested:
            raise JobCancelled("annulation cooperative demandee")

    def progress(self, current: int, total: int, message: str = "") -> None:
        self.check_cancelled()
        self._progress_callback(
            self.job_id,
            JobProgress(current=current, total=total, message=message),
        )

    def sleep(self, seconds: float, interval: float = 0.05) -> None:
        if seconds < 0 or interval <= 0:
            raise ValueError("duree et intervalle de sommeil invalides")
        deadline = time.monotonic() + seconds
        while True:
            self.check_cancelled()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            self._cancellation.wait(min(interval, remaining))


class JobManager:
    """Bounded thread job runner with explicit lifecycle and resource locks."""

    def background_resources(self, owner, resources):
        return self._resources.try_reserve(owner, self._resources.normalize(resources))

    def has_active_resources(self, resources):
        selected = set(resources)
        with self._lock:
            return any(not job.state.terminal and selected.intersection(job.resources) for job in self._jobs.values())

    def __init__(
        self,
        *,
        max_workers: int = 2,
        queue_capacity: int = 16,
        history_capacity: int = 500,
        event_bus: EventBus | None = None,
        store: RuntimeStore | None = None,
        simulation_enabled: bool = False,
    ) -> None:
        if not 1 <= max_workers <= 32:
            raise ValueError("max_workers doit etre compris entre 1 et 32")
        if queue_capacity < 1 or history_capacity < 1:
            raise ValueError("les capacites du gestionnaire doivent etre positives")
        self.max_workers = max_workers
        self.queue_capacity = queue_capacity
        self.history_capacity = max(
            history_capacity, max_workers + queue_capacity
        )
        self.simulation_enabled = simulation_enabled
        self._event_bus = event_bus if event_bus is not None else EventBus()
        self._store = store
        self._queue: queue.Queue[tuple[str, JobFunction] | None] = queue.Queue()
        self._capacity = threading.BoundedSemaphore(max_workers + queue_capacity)
        self._jobs: OrderedDict[str, JobRecord] = OrderedDict()
        self._cancellations: dict[str, threading.Event] = {}
        self._done: dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._accepting = True
        self._resources = ResourceLockManager()
        self._logger = logging.getLogger("osyn.runtime.jobs")
        self._workers = tuple(
            threading.Thread(
                target=self._worker,
                name=f"osyn-job-{index + 1}",
                daemon=True,
            )
            for index in range(max_workers)
        )
        for worker in self._workers:
            worker.start()

    def submit(
        self,
        name: str,
        function: JobFunction,
        *,
        resources: Iterable[str | LogicalResource] = (),
        simulation: bool = False,
    ) -> JobRecord:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("le nom du job doit etre une chaine non vide")
        if not callable(function):
            raise TypeError("function doit etre appelable")
        if simulation and not self.simulation_enabled:
            raise SimulationDisabledError("le mode simulation est desactive")
        normalized_resources = self._resources.normalize(resources)
        with self._lock:
            if not self._accepting:
                raise JobManagerError("le gestionnaire de jobs est arrete")
        if not self._capacity.acquire(blocking=False):
            raise JobQueueFullError("la capacite des jobs en cours est atteinte")

        identifier = uuid.uuid4().hex
        record = JobRecord(
            id=identifier,
            name=name.strip(),
            state=JobState.QUEUED,
            created_at=utc_now(),
            resources=normalized_resources,
            simulation=simulation,
        )
        with self._lock:
            if not self._accepting:
                self._capacity.release()
                raise JobManagerError("le gestionnaire de jobs est arrete")
            self._jobs[identifier] = record
            self._cancellations[identifier] = threading.Event()
            self._done[identifier] = threading.Event()
            self._queue.put_nowait((identifier, function))
        self._logger.info(
            "Job soumis : %s (%s), simulation=%s, ressources=%s",
            identifier,
            record.name,
            simulation,
            ",".join(normalized_resources) or "aucune",
        )
        self._publish("job.queued", record)
        return record.snapshot()

    def cancel(self, job_id: str) -> bool:
        terminal: JobRecord | None = None
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                raise JobNotFoundError(f"job inconnu : {job_id}")
            if record.state.terminal:
                return False
            cancellation = self._cancellations[job_id]
            cancellation.set()
            if record.state is JobState.QUEUED:
                validate_transition(record.state, JobState.CANCELLED)
                record.state = JobState.CANCELLED
                record.finished_at = utc_now()
                record.error = JobError(
                    code="job_cancelled",
                    error_type="JobCancelled",
                    message="job annule avant son demarrage",
                )
                self._done[job_id].set()
                terminal = record.snapshot()
        self._logger.info("Annulation demandee pour le job %s", job_id)
        if terminal is None:
            current = self.get(job_id)
            self._publish("job.cancel_requested", current)
        else:
            self._record_terminal(terminal)
        return True

    def get(self, job_id: str) -> JobRecord:
        with self._lock:
            try:
                return self._jobs[job_id].snapshot()
            except KeyError as exc:
                raise JobNotFoundError(f"job inconnu : {job_id}") from exc

    def wait(self, job_id: str, timeout: float | None = None) -> JobRecord:
        if timeout is not None and timeout < 0:
            raise ValueError("timeout doit etre positif")
        with self._lock:
            try:
                completed = self._done[job_id]
            except KeyError as exc:
                raise JobNotFoundError(f"job inconnu : {job_id}") from exc
        if not completed.wait(timeout):
            raise TimeoutError(f"timeout en attente du job {job_id}")
        return self.get(job_id)

    def list(self, limit: int = 100) -> list[JobRecord]:
        if limit < 1:
            raise ValueError("limit doit etre positif")
        with self._lock:
            return [
                record.snapshot()
                for record in list(reversed(self._jobs.values()))[:limit]
            ]

    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                self._queue.task_done()
                return
            job_id, function = item
            try:
                if self._start(job_id):
                    self._execute(job_id, function)
            finally:
                self._capacity.release()
                self._queue.task_done()
                self._prune_history()

    def _start(self, job_id: str) -> bool:
        with self._lock:
            record = self._jobs[job_id]
            if record.state is JobState.CANCELLED:
                return False
            validate_transition(record.state, JobState.RUNNING)
            record.state = JobState.RUNNING
            record.started_at = utc_now()
            snapshot = record.snapshot()
        self._logger.info("Job demarre : %s (%s)", job_id, snapshot.name)
        self._publish("job.started", snapshot)
        return True

    def _execute(self, job_id: str, function: JobFunction) -> None:
        with self._lock:
            record = self._jobs[job_id]
            cancellation = self._cancellations[job_id]
            resources = record.resources
        context = JobContext(job_id, cancellation, self._update_progress)
        try:
            with self._resources.reserve(job_id, resources, cancellation):
                context.check_cancelled()
                result = json_value(function(context))
                context.check_cancelled()
            self._complete(job_id, JobState.SUCCEEDED, result=result)
        except JobCancelled as exc:
            self._complete(
                job_id,
                JobState.CANCELLED,
                error=JobError(
                    code="job_cancelled",
                    error_type=type(exc).__name__,
                    message=str(exc),
                ),
            )
        except Exception as exc:
            self._logger.exception("Echec du job %s (%s)", job_id, type(exc).__name__)
            self._complete(
                job_id,
                JobState.FAILED,
                error=_job_error(exc),
            )

    def _complete(
        self,
        job_id: str,
        state: JobState,
        *,
        result: Any = None,
        error: JobError | None = None,
    ) -> None:
        with self._lock:
            record = self._jobs[job_id]
            validate_transition(record.state, state)
            record.state = state
            record.finished_at = utc_now()
            record.result = result
            record.error = error
            self._done[job_id].set()
            snapshot = record.snapshot()
        self._record_terminal(snapshot)

    def _record_terminal(self, record: JobRecord) -> None:
        event_type = {
            JobState.SUCCEEDED: "job.succeeded",
            JobState.FAILED: "job.failed",
            JobState.CANCELLED: "job.cancelled",
        }[record.state]
        log_method = self._logger.error if record.state is JobState.FAILED else self._logger.info
        log_method("Job termine : %s, etat=%s", record.id, record.state.value)
        self._publish(event_type, record)
        if self._store is not None:
            try:
                self._store.save_job(record)
            except StoreError as exc:
                self._logger.error("Job %s non persiste : %s", record.id, exc)

    def _update_progress(self, job_id: str, progress: JobProgress) -> None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                raise JobNotFoundError(f"job inconnu : {job_id}")
            if record.state is not JobState.RUNNING:
                raise InvalidJobTransition(
                    f"progression interdite pour un job {record.state.value}"
                )
            record.progress = progress
            snapshot = record.snapshot()
        self._event_bus.publish(
            "job.progress",
            source="jobs",
            payload={
                "job_id": job_id,
                "name": snapshot.name,
                "progress": progress.to_dict(),
                "label": "SIMULATION" if snapshot.simulation else "RUNTIME",
            },
            simulation=snapshot.simulation,
            persist=False,
        )

    def _publish(self, event_type: str, record: JobRecord) -> None:
        payload: dict[str, Any] = {
            "job_id": record.id,
            "name": record.name,
            "state": record.state.value,
            "resources": list(record.resources),
            "label": "SIMULATION" if record.simulation else "RUNTIME",
        }
        if record.error is not None:
            payload["error"] = record.error.to_dict()
        self._event_bus.publish(
            event_type,
            source="jobs",
            payload=payload,
            simulation=record.simulation,
        )

    def _prune_history(self) -> None:
        with self._lock:
            while len(self._jobs) > self.history_capacity:
                removable = next(
                    (
                        identifier
                        for identifier, record in self._jobs.items()
                        if record.state.terminal
                    ),
                    None,
                )
                if removable is None:
                    return
                del self._jobs[removable]
                self._cancellations.pop(removable, None)
                self._done.pop(removable, None)

    def health(self) -> dict[str, Any]:
        with self._lock:
            counts = Counter(record.state.value for record in self._jobs.values())
            return {
                "status": "AVAILABLE" if self._accepting else "STOPPED",
                "workers": self.max_workers,
                "workers_alive": sum(worker.is_alive() for worker in self._workers),
                "queue_capacity": self.queue_capacity,
                "queued": counts[JobState.QUEUED.value],
                "running": counts[JobState.RUNNING.value],
                "tracked": len(self._jobs),
                "by_state": {
                    state.value: counts[state.value] for state in JobState
                },
                "resources": self._resources.health(),
            }

    def shutdown(self, *, wait: bool = True, cancel_pending: bool = False) -> None:
        with self._lock:
            if not self._accepting:
                return
            self._accepting = False
            pending = [
                record.id
                for record in self._jobs.values()
                if not record.state.terminal
            ]
        if cancel_pending:
            for job_id in pending:
                self.cancel(job_id)
        for _worker in self._workers:
            self._queue.put(None)
        if wait:
            self._queue.join()
            for worker in self._workers:
                worker.join()

    def __enter__(self) -> JobManager:
        return self

    def __exit__(self, *_args: object) -> None:
        self.shutdown()
