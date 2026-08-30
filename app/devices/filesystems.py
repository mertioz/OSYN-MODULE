from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Protocol

from app.devices.models import DeviceCapability, DeviceRecord
from app.devices.registry import SharedDeviceRegistry
from app.runtime.jobs import JobContext


MAX_REMOTE_ENTRIES = 300
MAX_COMMAND_OUTPUT = 65_536
DEFAULT_COMMAND_TIMEOUT = 20.0


class DeviceOperationError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": str(self),
            "backend": "device-filesystem",
            "operation": "explicit-device-operation",
            "retryable": self.code in {"DEVICE_DISCONNECTED", "COMMAND_TIMEOUT"},
            "details": {},
        }


@dataclass(frozen=True, slots=True)
class FilesystemRoute:
    device_id: str
    kind: str
    target: str


@dataclass(frozen=True, slots=True)
class DeviceFileEntry:
    name: str
    path: str
    kind: str
    size_bytes: int | None = None

    @property
    def is_directory(self) -> bool:
        return self.kind == "directory"


@dataclass(frozen=True, slots=True)
class DeviceDirectory:
    device_id: str
    path: str
    entries: tuple[DeviceFileEntry, ...] = ()
    truncated: bool = False
    error: str | None = None


@dataclass(frozen=True, slots=True)
class DeviceSource:
    device_id: str
    name: str
    kind: str
    target: str
    connected: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "name": self.name,
            "kind": self.kind,
            "target": self.target,
            "connected": self.connected,
        }


@dataclass(frozen=True, slots=True)
class CommandResult:
    argv: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str


class DeviceCommandRunner:
    """Bounded cancellable argv-only process runner for device tooling."""

    def __init__(
        self,
        *,
        popen_factory: Callable[..., Any] = subprocess.Popen,
        timeout: float = DEFAULT_COMMAND_TIMEOUT,
        max_output: int = MAX_COMMAND_OUTPUT,
    ) -> None:
        if timeout <= 0 or not 1 <= max_output <= 1_048_576:
            raise ValueError("limites de commande appareil invalides")
        self._popen_factory = popen_factory
        self.timeout = timeout
        self.max_output = max_output

    def run(self, argv: tuple[str, ...], context: JobContext | None = None) -> CommandResult:
        if not argv or any(not isinstance(value, str) or not value for value in argv):
            raise ValueError("argv appareil invalide")
        environment = os.environ.copy()
        environment.update({"LC_ALL": "C", "LANG": "C"})
        try:
            process = self._popen_factory(
                list(argv),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                env=environment,
            )
        except FileNotFoundError as exc:
            raise DeviceOperationError(
                "TOOL_UNAVAILABLE",
                f"outil appareil indisponible : {argv[0]}",
            ) from exc
        except OSError as exc:
            raise DeviceOperationError("COMMAND_START_FAILED", str(exc)) from exc
        started = time.monotonic()
        stdout_chunks: deque[str] = deque()
        stderr_chunks: deque[str] = deque()
        stdout_thread = threading.Thread(
            target=_read_bounded_stream,
            args=(process.stdout, stdout_chunks, self.max_output),
            name="osyn-device-stdout",
            daemon=True,
        )
        stderr_thread = threading.Thread(
            target=_read_bounded_stream,
            args=(process.stderr, stderr_chunks, self.max_output),
            name="osyn-device-stderr",
            daemon=True,
        )
        stdout_thread.start()
        stderr_thread.start()
        try:
            while True:
                if context is not None:
                    context.check_cancelled()
                remaining = self.timeout - (time.monotonic() - started)
                if remaining <= 0:
                    raise DeviceOperationError("COMMAND_TIMEOUT", "commande appareil expirée")
                if process.poll() is not None:
                    break
                time.sleep(min(0.05, remaining))
        except BaseException:
            _terminate_process(process)
            raise
        finally:
            stdout_thread.join(timeout=0.5)
            stderr_thread.join(timeout=0.5)
        stdout = "".join(stdout_chunks)[-self.max_output :]
        stderr = "".join(stderr_chunks)[-self.max_output :]
        result = CommandResult(argv, int(process.returncode or 0), stdout, stderr)
        if result.returncode:
            message = (stderr or stdout or "échec de la commande appareil").strip()
            lowered = message.casefold()
            code = (
                "DEVICE_DISCONNECTED"
                if any(value in lowered for value in ("no device", "disconnected", "could not enter raw repl", "port not found"))
                else "COMMAND_FAILED"
            )
            raise DeviceOperationError(code, message[:512])
        return result


class DeviceFilesystemAdapter(Protocol):
    def list(
        self,
        device: DeviceRecord,
        path: str,
        context: JobContext | None = None,
    ) -> DeviceDirectory: ...

    def upload(
        self,
        device: DeviceRecord,
        local_path: Path,
        remote_path: str,
        context: JobContext | None = None,
    ) -> int: ...

    def download(
        self,
        device: DeviceRecord,
        remote_path: str,
        local_path: Path,
        context: JobContext | None = None,
    ) -> int: ...

    def run_python(
        self,
        device: DeviceRecord,
        local_path: Path,
        context: JobContext | None = None,
    ) -> str: ...


class MpremoteFilesystem:
    """Explicit MicroPython filesystem adapter; never treats a tty as a filesystem."""

    def __init__(
        self,
        runner: DeviceCommandRunner | None = None,
        *,
        executable: tuple[str, ...] = ("mpremote",),
    ) -> None:
        self.runner = runner or DeviceCommandRunner()
        self.executable = executable

    def probe(
        self, device: DeviceRecord, context: JobContext | None = None
    ) -> dict[str, str]:
        marker = "OSYN_MICROPYTHON"
        result = self.runner.run(
            self._command(
                device,
                "exec",
                f"import sys; print('{marker}'); print(sys.implementation)",
            ),
            context,
        )
        if marker not in result.stdout:
            raise DeviceOperationError(
                "HANDSHAKE_FAILED",
                "le contrôleur n'a pas confirmé MicroPython",
            )
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        return {
            "runtime": "MicroPython",
            "firmware": next((line for line in lines if line != marker), "indisponible"),
            "tool": "mpremote",
        }

    def list(
        self,
        device: DeviceRecord,
        path: str,
        context: JobContext | None = None,
    ) -> DeviceDirectory:
        normalized = _remote_path(path)
        result = self.runner.run(
            self._command(device, "fs", "ls", f":{normalized}"), context
        )
        entries = _parse_mpremote_listing(result.stdout, normalized)
        return DeviceDirectory(
            device.identifier,
            normalized,
            entries[:MAX_REMOTE_ENTRIES],
            truncated=len(entries) > MAX_REMOTE_ENTRIES,
        )

    def upload(
        self,
        device: DeviceRecord,
        local_path: Path,
        remote_path: str,
        context: JobContext | None = None,
    ) -> int:
        source = _readable_local_file(local_path)
        target = _remote_path(remote_path)
        self.runner.run(
            self._command(device, "fs", "cp", str(source), f":{target}"), context
        )
        return source.stat().st_size

    def download(
        self,
        device: DeviceRecord,
        remote_path: str,
        local_path: Path,
        context: JobContext | None = None,
    ) -> int:
        source = _remote_path(remote_path)
        target = local_path.expanduser()
        if target.exists() or not target.parent.is_dir():
            raise DeviceOperationError(
                "LOCAL_TARGET_INVALID",
                "la destination locale doit être nouvelle et dans un dossier accessible",
            )
        self.runner.run(
            self._command(device, "fs", "cp", f":{source}", str(target)), context
        )
        try:
            return target.stat().st_size
        except OSError:
            return 0

    def run_python(
        self,
        device: DeviceRecord,
        local_path: Path,
        context: JobContext | None = None,
    ) -> str:
        source = _readable_local_file(local_path)
        if source.suffix.casefold() != ".py":
            raise DeviceOperationError("UNSUPPORTED_CONTENT", "seuls les fichiers .py peuvent être exécutés")
        result = self.runner.run(
            self._command(device, "run", str(source)), context
        )
        return result.stdout

    def _command(self, device: DeviceRecord, *arguments: str) -> tuple[str, ...]:
        ports = device.endpoints.get("serial", ())
        if not ports:
            raise DeviceOperationError("DEVICE_DISCONNECTED", "aucun port série actuel")
        return (*self.executable, "connect", ports[0], *arguments)


class DeviceFilesystemRouter:
    def __init__(
        self,
        registry: SharedDeviceRegistry,
        remote_adapter: DeviceFilesystemAdapter | None = None,
    ) -> None:
        self.registry = registry
        self.remote_adapter = remote_adapter or MpremoteFilesystem()

    def sources(self) -> tuple[DeviceSource, ...]:
        sources: list[DeviceSource] = []
        for device in self.registry.list():
            mounts = device.endpoints.get("mount", ())
            if DeviceCapability.LOCAL_FILESYSTEM in device.capabilities:
                sources.extend(
                    DeviceSource(device.identifier, device.name, "local", mount, True)
                    for mount in mounts
                )
            if DeviceCapability.REMOTE_FILESYSTEM in device.capabilities:
                sources.append(
                    DeviceSource(device.identifier, device.name, "remote", "/", True)
                )
        return tuple(sources)

    def open_route(self, identifier: str) -> FilesystemRoute:
        device = self._connected(identifier)
        mounts = device.endpoints.get("mount", ())
        if DeviceCapability.LOCAL_FILESYSTEM in device.capabilities and mounts:
            return FilesystemRoute(identifier, "local", mounts[0])
        if DeviceCapability.REMOTE_FILESYSTEM in device.capabilities:
            return FilesystemRoute(identifier, "remote", "/")
        raise DeviceOperationError(
            "FILESYSTEM_UNSUPPORTED",
            "cet appareil n'expose aucun stockage parcourable pris en charge",
        )

    def adapter_for(self, identifier: str) -> tuple[DeviceRecord, DeviceFilesystemAdapter]:
        device = self._connected(identifier)
        if DeviceCapability.REMOTE_FILESYSTEM not in device.capabilities:
            raise DeviceOperationError("FILESYSTEM_UNSUPPORTED", "système de fichiers distant non pris en charge")
        return device, self.remote_adapter

    def _connected(self, identifier: str) -> DeviceRecord:
        device = self.registry.get(identifier, require_connected=True)
        if device is None:
            raise DeviceOperationError("DEVICE_DISCONNECTED", "appareil déconnecté")
        return device


def _remote_path(value: str) -> str:
    text = value.strip() or "/"
    if "\x00" in text or "\\" in text:
        raise DeviceOperationError("REMOTE_PATH_INVALID", "chemin distant invalide")
    path = PurePosixPath(text if text.startswith("/") else f"/{text}")
    if ".." in path.parts:
        raise DeviceOperationError("REMOTE_PATH_INVALID", "navigation distante hors racine refusée")
    return "/" if str(path) == "/" else str(path)


def _readable_local_file(path: Path) -> Path:
    source = path.expanduser()
    try:
        resolved = source.resolve(strict=True)
    except OSError as exc:
        raise DeviceOperationError("LOCAL_FILE_UNAVAILABLE", str(exc)) from exc
    if not resolved.is_file() or not os.access(resolved, os.R_OK):
        raise DeviceOperationError("LOCAL_FILE_UNAVAILABLE", "fichier local illisible")
    return resolved


def _parse_mpremote_listing(output: str, parent: str) -> tuple[DeviceFileEntry, ...]:
    entries: list[DeviceFileEntry] = []
    for line in output.splitlines()[: MAX_REMOTE_ENTRIES + 1]:
        value = line.strip()
        if not value or value.startswith("ls "):
            continue
        match = re.match(r"^(?:(\d+)\s+)?(.+?)(/?)$", value)
        if match is None:
            continue
        size_text, name, slash = match.groups()
        name = name.strip().rsplit("/", 1)[-1]
        if not name or name in {".", ".."}:
            continue
        kind = "directory" if slash or size_text is None else "file"
        child = str(PurePosixPath(parent) / name)
        entries.append(
            DeviceFileEntry(
                name=name,
                path=child,
                kind=kind,
                size_bytes=int(size_text) if size_text else None,
            )
        )
    entries.sort(key=lambda item: (not item.is_directory, item.name.casefold()))
    return tuple(entries)


def _terminate_process(process: Any) -> None:
    try:
        process.terminate()
        process.wait(timeout=0.5)
    except (OSError, subprocess.TimeoutExpired):
        try:
            process.kill()
        except OSError:
            pass


def _read_bounded_stream(
    stream: Any,
    chunks: deque[str],
    limit: int,
) -> None:
    if stream is None:
        return
    retained = 0
    try:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            text = str(chunk)
            chunks.append(text)
            retained += len(text.encode("utf-8", errors="replace"))
            while chunks and retained > limit:
                removed = chunks.popleft()
                retained -= len(removed.encode("utf-8", errors="replace"))
    except (OSError, ValueError):
        return
