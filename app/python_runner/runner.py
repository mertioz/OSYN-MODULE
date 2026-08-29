from __future__ import annotations

import codecs
import logging
import os
import queue
import shlex
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from app.configuration import PROJECT_ROOT, PythonRunnerSettings
from app.runtime.events import EventBus


class RunnerError(RuntimeError):
    pass


class RunnerValidationError(RunnerError):
    pass


class ExecutionActiveError(RunnerError):
    pass


class ExecutionState(str, Enum):
    READY = "READY"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMED_OUT = "TIMED OUT"

    @property
    def terminal(self) -> bool:
        return self in {
            ExecutionState.SUCCEEDED,
            ExecutionState.FAILED,
            ExecutionState.CANCELLED,
            ExecutionState.TIMED_OUT,
        }


@dataclass(frozen=True, slots=True)
class ExecutionEvent:
    execution_id: str
    kind: str
    occurred_at: str
    state: ExecutionState | None = None
    stream: str | None = None
    text: str = ""
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class ExecutionHistoryEntry:
    execution_id: str
    script_path: str
    started_at: str
    finished_at: str
    duration_seconds: float
    state: ExecutionState
    exit_code: int | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class ExecutionSnapshot:
    execution_id: str
    script_path: str
    working_directory: str
    command: tuple[str, ...]
    state: ExecutionState
    started_at: str
    finished_at: str | None
    duration_seconds: float
    exit_code: int | None
    reason: str | None
    stdout: str
    stderr: str
    stdout_dropped_bytes: int
    stderr_dropped_bytes: int
    limits: dict[str, int | float | bool]


class _BoundedBytes:
    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self._chunks: deque[bytes] = deque()
        self._size = 0
        self._dropped = 0
        self._lock = threading.Lock()

    def append(self, text: str) -> None:
        data = text.encode("utf-8", errors="replace")
        with self._lock:
            self._chunks.append(data)
            self._size += len(data)
            while self._size > self.capacity and self._chunks:
                excess = self._size - self.capacity
                first = self._chunks[0]
                if len(first) <= excess:
                    self._chunks.popleft()
                    self._size -= len(first)
                    self._dropped += len(first)
                else:
                    self._chunks[0] = first[excess:]
                    self._size -= excess
                    self._dropped += excess

    def snapshot(self) -> tuple[str, int]:
        with self._lock:
            data = b"".join(self._chunks)
            dropped = self._dropped
        return data.decode("utf-8", errors="replace"), dropped


@dataclass(slots=True)
class _Execution:
    identifier: str
    script_path: Path
    working_directory: Path
    argv: tuple[str, ...]
    displayed_command: tuple[str, ...]
    state: ExecutionState
    started_at: str
    started_monotonic: float
    stdout: _BoundedBytes
    stderr: _BoundedBytes
    limits: dict[str, int | float | bool]
    cancel: threading.Event = field(default_factory=threading.Event)
    process: subprocess.Popen[bytes] | None = None
    finished_at: str | None = None
    finished_monotonic: float | None = None
    exit_code: int | None = None
    reason: str | None = None


_SENSITIVE_OPTIONS = {
    "--api-key",
    "--api_key",
    "--key",
    "--password",
    "--passwd",
    "--secret",
    "--token",
}


def parse_script_arguments(value: str) -> tuple[str, ...]:
    if not isinstance(value, str):
        raise RunnerValidationError("les arguments doivent être du texte")
    if not value.strip():
        return ()
    try:
        return tuple(shlex.split(value, posix=os.name != "nt"))
    except ValueError as exc:
        raise RunnerValidationError(f"Arguments invalides : {exc}") from exc


def redact_command(argv: tuple[str, ...]) -> tuple[str, ...]:
    redacted: list[str] = []
    hide_next = False
    for item in argv:
        if hide_next:
            redacted.append("••••")
            hide_next = False
            continue
        key, separator, _value = item.partition("=")
        normalized = key.casefold()
        if normalized in _SENSITIVE_OPTIONS:
            if separator:
                redacted.append(f"{key}=••••")
            else:
                redacted.append(item)
                hide_next = True
        else:
            redacted.append(item)
    return tuple(redacted)


class PythonRunner:
    """Runs one local script at a time outside Tk with bounded output and cleanup."""

    def __init__(
        self,
        settings: PythonRunnerSettings | None = None,
        *,
        event_bus: EventBus | None = None,
    ) -> None:
        self.settings = settings or PythonRunnerSettings()
        self._event_bus = event_bus
        self._events: queue.Queue[ExecutionEvent] = queue.Queue(
            maxsize=self.settings.event_capacity
        )
        self._history: deque[ExecutionHistoryEntry] = deque(
            maxlen=self.settings.history_capacity
        )
        self._done: dict[str, threading.Event] = {}
        self._active: _Execution | None = None
        self._latest: _Execution | None = None
        self._worker: threading.Thread | None = None
        self._closed = False
        self._lock = threading.RLock()
        self._logger = logging.getLogger("osyn.python_runner")

    @property
    def state(self) -> ExecutionState:
        with self._lock:
            return self._latest.state if self._latest is not None else ExecutionState.READY

    def start(
        self,
        script_path: str | Path,
        *,
        arguments: str | tuple[str, ...] = (),
        working_directory: str | Path | None = None,
    ) -> ExecutionSnapshot:
        script = self._validate_script(script_path)
        args = (
            parse_script_arguments(arguments)
            if isinstance(arguments, str)
            else tuple(str(value) for value in arguments)
        )
        cwd = self._resolve_working_directory(script, working_directory)
        executable = self._python_executable()
        argv = (executable, str(script), *args)
        identifier = uuid.uuid4().hex
        limits = self._limit_summary()
        execution = _Execution(
            identifier=identifier,
            script_path=script,
            working_directory=cwd,
            argv=argv,
            displayed_command=redact_command(argv),
            state=ExecutionState.RUNNING,
            started_at=_utc_now(),
            started_monotonic=time.monotonic(),
            stdout=_BoundedBytes(self.settings.output_limit_bytes),
            stderr=_BoundedBytes(self.settings.output_limit_bytes),
            limits=limits,
        )
        with self._lock:
            if self._closed:
                raise RunnerError("le service Python est arrêté")
            if self._active is not None and not self._active.state.terminal:
                raise ExecutionActiveError("un script Python est déjà en cours")
            self._active = execution
            self._latest = execution
            self._done[identifier] = threading.Event()
            self._prune_done_locked()
            self._worker = threading.Thread(
                target=self._run,
                args=(execution,),
                name="osyn-python-runner",
                daemon=True,
            )
        self._emit_state(execution)
        self._worker.start()
        return self._snapshot(execution)

    def stop(self) -> bool:
        with self._lock:
            execution = self._active
            if execution is None or execution.state.terminal:
                return False
            if execution.state is ExecutionState.STOPPING:
                return False
            execution.state = ExecutionState.STOPPING
            execution.reason = "Arrêt demandé par l’utilisateur"
            execution.cancel.set()
        self._emit_state(execution)
        return True

    def current(self) -> ExecutionSnapshot | None:
        with self._lock:
            execution = self._latest
            return self._snapshot(execution) if execution is not None else None

    def wait(self, execution_id: str, timeout: float | None = None) -> ExecutionSnapshot:
        with self._lock:
            completed = self._done.get(execution_id)
        if completed is None:
            raise RunnerError(f"exécution inconnue : {execution_id}")
        if not completed.wait(timeout):
            raise TimeoutError(f"délai dépassé en attente de {execution_id}")
        snapshot = self.current()
        if snapshot is None or snapshot.execution_id != execution_id:
            raise RunnerError(f"historique détaillé expiré : {execution_id}")
        return snapshot

    def history(self) -> tuple[ExecutionHistoryEntry, ...]:
        with self._lock:
            return tuple(self._history)

    def drain_events(self, limit: int = 256) -> tuple[ExecutionEvent, ...]:
        if limit < 1:
            raise ValueError("limit doit être positif")
        events: list[ExecutionEvent] = []
        while len(events) < limit:
            try:
                events.append(self._events.get_nowait())
            except queue.Empty:
                break
        return tuple(events)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self.stop()
        worker = self._worker
        if worker is not None:
            worker.join(self.settings.termination_grace_seconds + 2.0)

    def _run(self, execution: _Execution) -> None:
        readers: list[threading.Thread] = []
        termination: str | None = None
        try:
            process = subprocess.Popen(
                self._bootstrap_argv(execution),
                cwd=str(execution.working_directory),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                bufsize=0,
                env=self._child_environment(),
                start_new_session=os.name == "posix",
                creationflags=(
                    getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    if os.name == "nt"
                    else 0
                ),
            )
            with self._lock:
                execution.process = process
            assert process.stdout is not None and process.stderr is not None
            readers = [
                self._reader(execution, "stdout", process.stdout),
                self._reader(execution, "stderr", process.stderr),
            ]
            deadline = execution.started_monotonic + self.settings.timeout_seconds
            while process.poll() is None:
                if execution.cancel.is_set():
                    termination = "cancelled"
                    self._terminate_process_group(process)
                    break
                if time.monotonic() >= deadline:
                    termination = "timeout"
                    with self._lock:
                        execution.state = ExecutionState.STOPPING
                        execution.reason = (
                            f"Délai d’exécution dépassé ({self.settings.timeout_seconds:g} s)"
                        )
                    self._emit_state(execution)
                    self._terminate_process_group(process)
                    break
                execution.cancel.wait(0.04)
            execution.exit_code = process.wait()
        except OSError as exc:
            execution.reason = f"Lancement impossible : {exc}"
            self._logger.warning("Lancement Python impossible : %s", exc)
        except Exception as exc:
            execution.reason = f"Erreur interne isolée : {type(exc).__name__}: {exc}"
            self._logger.exception("Erreur isolée du runner Python")
        finally:
            for reader in readers:
                reader.join(timeout=1.0)
            self._finish(execution, termination)

    def _reader(self, execution: _Execution, stream: str, pipe: Any) -> threading.Thread:
        def consume() -> None:
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            try:
                while True:
                    data = pipe.read(4096)
                    if not data:
                        break
                    text = decoder.decode(data)
                    if text:
                        self._append_output(execution, stream, text)
                tail = decoder.decode(b"", final=True)
                if tail:
                    self._append_output(execution, stream, tail)
            except (OSError, ValueError):
                return
            finally:
                try:
                    pipe.close()
                except OSError:
                    pass

        thread = threading.Thread(
            target=consume,
            name=f"osyn-python-{stream}",
            daemon=True,
        )
        thread.start()
        return thread

    def _append_output(self, execution: _Execution, stream: str, text: str) -> None:
        target = execution.stdout if stream == "stdout" else execution.stderr
        target.append(text)
        self._put_event(
            ExecutionEvent(
                execution_id=execution.identifier,
                kind="output",
                occurred_at=_utc_now(),
                stream=stream,
                text=text,
            )
        )

    def _finish(self, execution: _Execution, termination: str | None) -> None:
        stderr, _dropped = execution.stderr.snapshot()
        with self._lock:
            if termination == "timeout":
                execution.state = ExecutionState.TIMED_OUT
                execution.reason = (
                    f"Délai d’exécution dépassé ({self.settings.timeout_seconds:g} s)"
                )
            elif termination == "cancelled" or execution.cancel.is_set():
                execution.state = ExecutionState.CANCELLED
                execution.reason = "Arrêt demandé par l’utilisateur"
            elif execution.exit_code == 0:
                execution.state = ExecutionState.SUCCEEDED
                execution.reason = None
            else:
                execution.state = ExecutionState.FAILED
                execution.reason = execution.reason or self._failure_reason(
                    execution.exit_code, stderr
                )
            execution.finished_monotonic = time.monotonic()
            execution.finished_at = _utc_now()
            history = ExecutionHistoryEntry(
                execution_id=execution.identifier,
                script_path=str(execution.script_path),
                started_at=execution.started_at,
                finished_at=execution.finished_at,
                duration_seconds=round(
                    execution.finished_monotonic - execution.started_monotonic, 3
                ),
                state=execution.state,
                exit_code=execution.exit_code,
                reason=execution.reason,
            )
            self._history.appendleft(history)
            if self._active is execution:
                self._active = None
            completed = self._done.get(execution.identifier)
            if completed is not None:
                completed.set()
        self._emit_state(execution)

    def _terminate_process_group(self, process: subprocess.Popen[bytes]) -> None:
        if process.poll() is not None:
            return
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                return
            except OSError:
                process.terminate()
            deadline = time.monotonic() + self.settings.termination_grace_seconds
            while time.monotonic() < deadline:
                process.poll()
                if not _process_group_exists(process.pid):
                    return
                time.sleep(0.03)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError:
                if process.poll() is None:
                    process.kill()
            return
        try:
            process.terminate()
            process.wait(timeout=self.settings.termination_grace_seconds)
        except subprocess.TimeoutExpired:
            process.kill()
        except OSError:
            pass

    def _bootstrap_argv(self, execution: _Execution) -> tuple[str, ...]:
        if os.name != "posix":
            return execution.argv
        bootstrap = PROJECT_ROOT / "app" / "python_runner" / "child_bootstrap.py"
        settings = self.settings
        options = (
            "--cpu-seconds", str(settings.cpu_time_seconds),
            "--memory-bytes", str(settings.memory_limit_mb * 1024 * 1024),
            "--processes", str(settings.process_limit),
            "--file-descriptors", str(settings.file_descriptor_limit),
        )
        return (execution.argv[0], str(bootstrap), *options, "--", *execution.argv[1:])

    def _validate_script(self, path: str | Path) -> Path:
        selected = Path(path).expanduser()
        if selected.suffix.casefold() != ".py":
            raise RunnerValidationError("seuls les scripts .py peuvent être exécutés")
        try:
            selected = selected.resolve(strict=True)
        except OSError as exc:
            raise RunnerValidationError(f"script introuvable : {selected}") from exc
        if not selected.is_file():
            raise RunnerValidationError(f"le script n’est pas un fichier : {selected}")
        if not os.access(selected, os.R_OK):
            raise RunnerValidationError(f"permission de lecture refusée : {selected}")
        return selected

    def _resolve_working_directory(
        self, script: Path, requested: str | Path | None
    ) -> Path:
        value = requested if requested not in (None, "") else self.settings.working_directory
        selected = script.parent if value in (None, "") else Path(value).expanduser()
        try:
            selected = selected.resolve(strict=True)
        except OSError as exc:
            raise RunnerValidationError(f"dossier de travail introuvable : {selected}") from exc
        if not selected.is_dir():
            raise RunnerValidationError(f"le dossier de travail est invalide : {selected}")
        return selected

    def _python_executable(self) -> str:
        configured = self.settings.python_executable
        if not configured:
            return sys.executable
        candidate = Path(configured).expanduser()
        if not candidate.is_absolute() and ("/" in configured or "\\" in configured):
            candidate = PROJECT_ROOT / candidate
        if candidate.is_absolute() or candidate.parent != Path("."):
            try:
                candidate = candidate.resolve(strict=True)
            except OSError as exc:
                raise RunnerValidationError(
                    f"interpréteur Python introuvable : {configured}"
                ) from exc
            return str(candidate)
        return configured

    def _child_environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        environment["PYTHONUNBUFFERED"] = "1"
        environment["PYTHONIOENCODING"] = "utf-8:replace"
        return environment

    def _limit_summary(self) -> dict[str, int | float | bool]:
        settings = self.settings
        return {
            "timeout_seconds": settings.timeout_seconds,
            "cpu_time_seconds": settings.cpu_time_seconds,
            "memory_limit_mb": settings.memory_limit_mb,
            "process_limit": settings.process_limit,
            "file_descriptor_limit": settings.file_descriptor_limit,
            "posix_limits_available": os.name == "posix",
        }

    def _failure_reason(self, exit_code: int | None, stderr: str) -> str:
        if exit_code is None:
            return "Le processus n’a pas pu démarrer"
        if os.name == "posix" and exit_code == -getattr(signal, "SIGXCPU", 24):
            return f"Limite CPU dépassée ({self.settings.cpu_time_seconds} s)"
        if self.settings.memory_limit_mb and "MemoryError" in stderr:
            return f"Limite mémoire dépassée ({self.settings.memory_limit_mb} Mio)"
        if self.settings.process_limit and "Resource temporarily unavailable" in stderr:
            return f"Limite de processus atteinte ({self.settings.process_limit})"
        if exit_code < 0:
            try:
                name = signal.Signals(-exit_code).name
            except ValueError:
                name = f"signal {-exit_code}"
            return f"Processus interrompu par {name}"
        return f"Le script s’est terminé avec le code {exit_code}"

    def _emit_state(self, execution: _Execution) -> None:
        snapshot = self._snapshot(execution)
        self._put_event(
            ExecutionEvent(
                execution_id=execution.identifier,
                kind="state",
                occurred_at=_utc_now(),
                state=snapshot.state,
                reason=snapshot.reason,
            )
        )
        if self._event_bus is None:
            return
        event_name = snapshot.state.value.lower().replace(" ", "_")
        try:
            self._event_bus.publish(
                f"python.execution.{event_name}",
                source="python_runner",
                payload={
                    "execution_id": snapshot.execution_id,
                    "script": snapshot.script_path,
                    "state": snapshot.state.value,
                    "started_at": snapshot.started_at,
                    "finished_at": snapshot.finished_at,
                    "duration_seconds": snapshot.duration_seconds,
                    "exit_code": snapshot.exit_code,
                    "reason": snapshot.reason,
                },
                persist=snapshot.state is not ExecutionState.STOPPING,
            )
        except Exception as exc:
            self._logger.warning("Événement Python ignoré : %s", exc)

    def _put_event(self, event: ExecutionEvent) -> None:
        while True:
            try:
                self._events.put_nowait(event)
                return
            except queue.Full:
                try:
                    self._events.get_nowait()
                except queue.Empty:
                    continue

    def _snapshot(self, execution: _Execution) -> ExecutionSnapshot:
        stdout, stdout_dropped = execution.stdout.snapshot()
        stderr, stderr_dropped = execution.stderr.snapshot()
        end = execution.finished_monotonic or time.monotonic()
        return ExecutionSnapshot(
            execution_id=execution.identifier,
            script_path=str(execution.script_path),
            working_directory=str(execution.working_directory),
            command=execution.displayed_command,
            state=execution.state,
            started_at=execution.started_at,
            finished_at=execution.finished_at,
            duration_seconds=round(end - execution.started_monotonic, 3),
            exit_code=execution.exit_code,
            reason=execution.reason,
            stdout=stdout,
            stderr=stderr,
            stdout_dropped_bytes=stdout_dropped,
            stderr_dropped_bytes=stderr_dropped,
            limits=dict(execution.limits),
        )

    def _prune_done_locked(self) -> None:
        keep = self.settings.history_capacity + 1
        if len(self._done) <= keep:
            return
        for identifier in tuple(self._done)[: len(self._done) - keep]:
            self._done.pop(identifier, None)


def _process_group_exists(process_group: int) -> bool:
    try:
        os.killpg(process_group, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )
