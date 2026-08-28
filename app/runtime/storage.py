from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections import OrderedDict, deque
from collections.abc import Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol

from app.runtime.models import JobRecord, RuntimeEvent


SCHEMA_VERSION = 1


class StoreError(RuntimeError):
    """Normalized local persistence failure."""


class RuntimeStore(Protocol):
    def save_job(self, job: JobRecord) -> None: ...

    def save_event(self, event: RuntimeEvent) -> None: ...

    def list_jobs(self, limit: int = 100) -> list[JobRecord]: ...

    def list_events(self, limit: int = 100) -> list[RuntimeEvent]: ...

    def purge_jobs(self, finished_before: str | None = None) -> int: ...

    def purge_events(self, occurred_before: str | None = None) -> int: ...

    def health(self) -> dict[str, Any]: ...


class MemoryStore:
    """Thread-safe bounded store for tests and ephemeral runtimes."""

    def __init__(self, job_retention: int = 500, event_retention: int = 2_000):
        if job_retention < 1 or event_retention < 1:
            raise ValueError("les limites de retention doivent etre positives")
        self.job_retention = job_retention
        self.event_retention = event_retention
        self._jobs: OrderedDict[str, JobRecord] = OrderedDict()
        self._events: deque[RuntimeEvent] = deque(maxlen=event_retention)
        self._lock = threading.RLock()

    def save_job(self, job: JobRecord) -> None:
        if not job.state.terminal:
            raise StoreError("seuls les jobs termines peuvent etre persistants")
        with self._lock:
            self._jobs.pop(job.id, None)
            self._jobs[job.id] = job.snapshot()
            while len(self._jobs) > self.job_retention:
                self._jobs.popitem(last=False)

    def save_event(self, event: RuntimeEvent) -> None:
        with self._lock:
            self._events.append(RuntimeEvent.from_dict(event.to_dict()))

    def list_jobs(self, limit: int = 100) -> list[JobRecord]:
        _validate_limit(limit)
        with self._lock:
            values = list(reversed(self._jobs.values()))[:limit]
            return [value.snapshot() for value in values]

    def list_events(self, limit: int = 100) -> list[RuntimeEvent]:
        _validate_limit(limit)
        with self._lock:
            values = list(reversed(self._events))[:limit]
            return [RuntimeEvent.from_dict(value.to_dict()) for value in values]

    def purge_jobs(self, finished_before: str | None = None) -> int:
        with self._lock:
            identifiers = [
                identifier
                for identifier, job in self._jobs.items()
                if finished_before is None
                or (job.finished_at is not None and job.finished_at < finished_before)
            ]
            for identifier in identifiers:
                del self._jobs[identifier]
            return len(identifiers)

    def purge_events(self, occurred_before: str | None = None) -> int:
        with self._lock:
            retained = [
                event
                for event in self._events
                if occurred_before is not None
                and event.occurred_at >= occurred_before
            ]
            removed = len(self._events) - len(retained)
            self._events = deque(retained, maxlen=self.event_retention)
            return removed

    def health(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": "AVAILABLE",
                "backend": "memory",
                "schema_version": SCHEMA_VERSION,
                "path": None,
                "jobs": len(self._jobs),
                "events": len(self._events),
                "job_retention": self.job_retention,
                "event_retention": self.event_retention,
                "error": None,
            }


class SQLiteStore:
    """Small SQLite history store using short-lived, finite-timeout connections."""

    def __init__(
        self,
        path: str | Path,
        job_retention: int = 500,
        event_retention: int = 2_000,
        timeout: float = 2.0,
    ) -> None:
        if job_retention < 1 or event_retention < 1:
            raise ValueError("les limites de retention doivent etre positives")
        if timeout <= 0:
            raise ValueError("le timeout SQLite doit etre positif")
        self.path = Path(path)
        self.job_retention = job_retention
        self.event_retention = event_retention
        self.timeout = timeout
        self._lock = threading.RLock()
        self._ready = False
        self._last_error: str | None = None
        self._logger = logging.getLogger("osyn.runtime.storage")
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=self.timeout)
        connection.row_factory = sqlite3.Row
        connection.execute(f"PRAGMA busy_timeout = {int(self.timeout * 1000)}")
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock, self._connection() as connection:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if version > SCHEMA_VERSION:
                    raise StoreError(
                        f"schema SQLite {version} plus recent que {SCHEMA_VERSION}"
                    )
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS jobs (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        state TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        started_at TEXT,
                        finished_at TEXT NOT NULL,
                        simulation INTEGER NOT NULL,
                        resources_json TEXT NOT NULL,
                        progress_json TEXT,
                        result_json TEXT,
                        error_json TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_jobs_finished_at
                        ON jobs(finished_at DESC);
                    CREATE TABLE IF NOT EXISTS events (
                        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                        id TEXT NOT NULL UNIQUE,
                        event_type TEXT NOT NULL,
                        source TEXT NOT NULL,
                        occurred_at TEXT NOT NULL,
                        simulation INTEGER NOT NULL,
                        payload_json TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_events_occurred_at
                        ON events(occurred_at DESC);
                    """
                )
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                connection.execute("PRAGMA journal_mode = WAL")
            self._ready = True
            self._last_error = None
            self._logger.info(
                "Stockage runtime initialise : %s (schema %d)",
                self.path,
                SCHEMA_VERSION,
            )
        except (OSError, sqlite3.Error, StoreError) as exc:
            self._ready = False
            self._last_error = str(exc)
            self._logger.error("Stockage runtime indisponible : %s", exc)

    def _ensure_ready(self) -> None:
        if not self._ready:
            raise StoreError(self._last_error or "stockage SQLite indisponible")

    def save_job(self, job: JobRecord) -> None:
        if not job.state.terminal or job.finished_at is None:
            raise StoreError("seuls les jobs termines peuvent etre persistants")
        values = job.to_dict()
        try:
            self._ensure_ready()
            with self._lock, self._connection() as connection:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO jobs (
                        id, name, state, created_at, started_at, finished_at,
                        simulation, resources_json, progress_json,
                        result_json, error_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job.id,
                        job.name,
                        job.state.value,
                        job.created_at,
                        job.started_at,
                        job.finished_at,
                        int(job.simulation),
                        _dump(values["resources"]),
                        _dump(values["progress"]),
                        _dump(values["result"]),
                        _dump(values["error"]),
                    ),
                )
                _trim_table(connection, "jobs", "finished_at", self.job_retention)
            self._last_error = None
        except (sqlite3.Error, OSError, StoreError) as exc:
            self._record_error(exc)
            raise StoreError(f"ecriture du job impossible : {exc}") from exc

    def save_event(self, event: RuntimeEvent) -> None:
        try:
            self._ensure_ready()
            with self._lock, self._connection() as connection:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO events (
                        id, event_type, source, occurred_at, simulation, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.id,
                        event.event_type,
                        event.source,
                        event.occurred_at,
                        int(event.simulation),
                        _dump(event.payload),
                    ),
                )
                _trim_table(
                    connection, "events", "sequence", self.event_retention
                )
            self._last_error = None
        except (sqlite3.Error, OSError, StoreError) as exc:
            self._record_error(exc)
            raise StoreError(f"ecriture de l'evenement impossible : {exc}") from exc

    def list_jobs(self, limit: int = 100) -> list[JobRecord]:
        _validate_limit(limit)
        try:
            self._ensure_ready()
            with self._lock, self._connection() as connection:
                rows = connection.execute(
                    "SELECT * FROM jobs ORDER BY finished_at DESC LIMIT ?", (limit,)
                ).fetchall()
            return [_job_from_row(row) for row in rows]
        except (sqlite3.Error, OSError, StoreError, ValueError) as exc:
            self._record_error(exc)
            raise StoreError(f"lecture des jobs impossible : {exc}") from exc

    def list_events(self, limit: int = 100) -> list[RuntimeEvent]:
        _validate_limit(limit)
        try:
            self._ensure_ready()
            with self._lock, self._connection() as connection:
                rows = connection.execute(
                    "SELECT * FROM events ORDER BY sequence DESC LIMIT ?", (limit,)
                ).fetchall()
            return [_event_from_row(row) for row in rows]
        except (sqlite3.Error, OSError, StoreError, ValueError) as exc:
            self._record_error(exc)
            raise StoreError(f"lecture des evenements impossible : {exc}") from exc

    def purge_jobs(self, finished_before: str | None = None) -> int:
        return self._purge("jobs", "finished_at", finished_before)

    def purge_events(self, occurred_before: str | None = None) -> int:
        return self._purge("events", "occurred_at", occurred_before)

    def _purge(self, table: str, column: str, before: str | None) -> int:
        try:
            self._ensure_ready()
            with self._lock, self._connection() as connection:
                if before is None:
                    cursor = connection.execute(f"DELETE FROM {table}")
                else:
                    cursor = connection.execute(
                        f"DELETE FROM {table} WHERE {column} < ?", (before,)
                    )
                removed = max(cursor.rowcount, 0)
            self._last_error = None
            self._logger.info("Purge runtime %s : %d entree(s)", table, removed)
            return removed
        except (sqlite3.Error, OSError, StoreError) as exc:
            self._record_error(exc)
            raise StoreError(f"purge de {table} impossible : {exc}") from exc

    def health(self) -> dict[str, Any]:
        if not self._ready:
            return self._health_payload("ERROR", 0, 0, self._last_error)
        try:
            with self._lock, self._connection() as connection:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                jobs = connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
                events = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            if version != SCHEMA_VERSION:
                raise StoreError(
                    f"schema SQLite attendu {SCHEMA_VERSION}, obtenu {version}"
                )
            self._last_error = None
            return self._health_payload("AVAILABLE", jobs, events, None)
        except (sqlite3.Error, OSError, StoreError) as exc:
            self._record_error(exc)
            return self._health_payload("ERROR", 0, 0, str(exc))

    def _record_error(self, exc: BaseException) -> None:
        self._last_error = str(exc)
        self._logger.error("Erreur SQLite runtime : %s", exc)

    def _health_payload(
        self, status: str, jobs: int, events: int, error: str | None
    ) -> dict[str, Any]:
        try:
            size_bytes = self.path.stat().st_size if self.path.exists() else 0
        except OSError:
            size_bytes = None
        return {
            "status": status,
            "backend": "sqlite",
            "schema_version": SCHEMA_VERSION if status == "AVAILABLE" else None,
            "path": str(self.path),
            "size_bytes": size_bytes,
            "jobs": jobs,
            "events": events,
            "job_retention": self.job_retention,
            "event_retention": self.event_retention,
            "error": error,
        }


def _validate_limit(limit: int) -> None:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit doit etre un entier positif")


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _load(value: str | None) -> Any:
    return json.loads(value) if value is not None else None


def _trim_table(
    connection: sqlite3.Connection, table: str, order_column: str, limit: int
) -> None:
    connection.execute(
        f"""
        DELETE FROM {table}
        WHERE rowid IN (
            SELECT rowid FROM {table}
            ORDER BY {order_column} DESC
            LIMIT -1 OFFSET ?
        )
        """,
        (limit,),
    )


def _job_from_row(row: sqlite3.Row) -> JobRecord:
    return JobRecord.from_dict(
        {
            "id": row["id"],
            "name": row["name"],
            "state": row["state"],
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "simulation": bool(row["simulation"]),
            "resources": _load(row["resources_json"]),
            "progress": _load(row["progress_json"]),
            "result": _load(row["result_json"]),
            "error": _load(row["error_json"]),
        }
    )


def _event_from_row(row: sqlite3.Row) -> RuntimeEvent:
    return RuntimeEvent.from_dict(
        {
            "id": row["id"],
            "sequence": row["sequence"],
            "type": row["event_type"],
            "source": row["source"],
            "occurred_at": row["occurred_at"],
            "simulation": bool(row["simulation"]),
            "payload": _load(row["payload_json"]),
        }
    )
