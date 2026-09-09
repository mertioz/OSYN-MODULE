from __future__ import annotations

import os
import json
import re
import subprocess
import sys
import threading
import time
import uuid
import zlib
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Protocol

from app.devices.models import DeviceCapability, DeviceRecord
from app.devices.registry import SharedDeviceRegistry
from app.runtime.jobs import JobContext


MAX_REMOTE_ENTRIES = 300
MAX_COMMAND_OUTPUT = 65_536
DEFAULT_COMMAND_TIMEOUT = 20.0


class DeviceOperationError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": str(self),
            "backend": "device-filesystem",
            "operation": "explicit-device-operation",
            "retryable": self.code in {"DEVICE_DISCONNECTED", "COMMAND_TIMEOUT"},
            "details": dict(self.details),
        }


@dataclass(frozen=True, slots=True)
class OperationWarning:
    code: str
    message: str
    details: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "details": dict(self.details),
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
    warnings: tuple[OperationWarning, ...] = ()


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
    warnings: tuple[OperationWarning, ...] = ()


@dataclass(frozen=True, slots=True)
class TransferResult:
    bytes_transferred: int
    warnings: tuple[OperationWarning, ...] = ()


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    output: str
    warnings: tuple[OperationWarning, ...] = ()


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

    def run(
        self,
        argv: tuple[str, ...],
        context: JobContext | None = None,
        *,
        check: bool = True,
        input_text: str | None = None,
        cwd: str | None = None,
    ) -> CommandResult:
        if not argv or any(not isinstance(value, str) or not value for value in argv):
            raise ValueError("argv appareil invalide")
        if input_text is not None and (not isinstance(input_text, str) or len(input_text.encode("utf-8")) > 512):
            raise ValueError("entrée appareil trop volumineuse")
        environment = os.environ.copy()
        environment.update({"LC_ALL": "C", "LANG": "C"})
        try:
            process = self._popen_factory(
                list(argv),
                stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                env=environment,
                **({"cwd": cwd} if cwd is not None else {}),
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
            if input_text is not None:
                try:
                    process.stdin.write(input_text)
                    process.stdin.close()
                except (BrokenPipeError, OSError):
                    pass  # Parse the bounded error response below.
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
            _close_process_pipes(process)
            if stdout_thread.is_alive():
                stdout_thread.join(timeout=0.2)
            if stderr_thread.is_alive():
                stderr_thread.join(timeout=0.2)
        stdout = "".join(stdout_chunks)[-self.max_output :]
        stderr = "".join(stderr_chunks)[-self.max_output :]
        result = CommandResult(argv, int(process.returncode or 0), stdout, stderr)
        if check and result.returncode:
            raise _command_failure(result)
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
    ) -> TransferResult: ...

    def download(
        self,
        device: DeviceRecord,
        remote_path: str,
        local_path: Path,
        context: JobContext | None = None,
    ) -> TransferResult: ...

    def run_python(
        self,
        device: DeviceRecord,
        local_path: Path,
        context: JobContext | None = None,
    ) -> ExecutionResult: ...


class MpremoteFilesystem:
    """Explicit MicroPython filesystem adapter; never treats a tty as a filesystem."""

    def __init__(
        self,
        runner: DeviceCommandRunner | None = None,
        *,
        executable: tuple[str, ...] | None = None,
        marker_factory: Callable[[], str] = lambda: uuid.uuid4().hex,
    ) -> None:
        self.runner = runner or DeviceCommandRunner()
        self.executable = executable or (sys.executable, "-m", "mpremote")
        self._marker_factory = marker_factory

    def probe(
        self, device: DeviceRecord, context: JobContext | None = None
    ) -> dict[str, Any]:
        marker = "OSYN_MICROPYTHON"
        info_marker = "OSYN_MICROPYTHON_INFO:"
        code = (
            "import sys,os,machine,gc,json;gc.collect();"
            f"print('{marker}');"
            f"print('{info_marker}'+json.dumps({{"
            "'firmware':str(sys.implementation),"
            "'board':str(os.uname().machine),"
            "'cpu_frequency_hz':int(machine.freq()),"
            "'memory_free':int(gc.mem_free()),"
            "'memory_allocated':int(gc.mem_alloc())}))"
        )
        result = self._run_mpremote(
            self._command(
                device,
                "exec",
                code,
            ),
            context,
            evidence=lambda value: marker in value.stdout,
        )
        if marker not in result.stdout:
            raise DeviceOperationError(
                "HANDSHAKE_FAILED",
                "le contrôleur n'a pas confirmé MicroPython",
            )
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        details: dict[str, Any] = {}
        for line in lines:
            if not line.startswith(info_marker):
                continue
            try:
                parsed = json.loads(line[len(info_marker):])
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(parsed, dict):
                details = parsed
                break
        return {
            "runtime": "MicroPython",
            "firmware": str(
                details.get("firmware")
                or next(
                    (
                        line
                        for line in lines
                        if line != marker and not line.startswith(info_marker)
                    ),
                    "indisponible",
                )
            ),
            "board": details.get("board"),
            "cpu_frequency_hz": details.get("cpu_frequency_hz"),
            "memory_free": details.get("memory_free"),
            "memory_allocated": details.get("memory_allocated"),
            "tool": "mpremote",
            "warnings": [warning.to_dict() for warning in result.warnings],
        }

    def list(
        self,
        device: DeviceRecord,
        path: str,
        context: JobContext | None = None,
    ) -> DeviceDirectory:
        normalized = _remote_path(path)
        marker = self._success_marker()
        result = self._run_mpremote(
            self._command(
                device,
                "fs",
                "ls",
                f":{normalized}",
                "+",
                "exec",
                f"print('{marker}')",
            ),
            context,
            evidence=lambda value: marker in value.stdout,
        )
        output = _without_marker(result.stdout, marker)
        entries = _parse_mpremote_listing(output, normalized)
        return DeviceDirectory(
            device.identifier,
            normalized,
            entries[:MAX_REMOTE_ENTRIES],
            truncated=len(entries) > MAX_REMOTE_ENTRIES,
            warnings=result.warnings,
        )

    def upload(
        self,
        device: DeviceRecord,
        local_path: Path,
        remote_path: str,
        context: JobContext | None = None,
    ) -> TransferResult:
        source = _readable_local_file(local_path)
        target = _remote_path(remote_path)
        result = self._run_raw(
            self._command(device, "fs", "cp", str(source), f":{target}"),
            context,
        )
        if result.returncode == 0:
            return TransferResult(source.stat().st_size)
        if not _is_cleanup_only_eproto(result):
            raise _command_failure(result)
        verification = self._verify_upload(device, source, target, context)
        normalized = normalize_mpremote_cleanup(
            result,
            evidence=lambda _value: True,
        )
        return TransferResult(
            source.stat().st_size,
            (*normalized.warnings, *verification.warnings),
        )

    def download(
        self,
        device: DeviceRecord,
        remote_path: str,
        local_path: Path,
        context: JobContext | None = None,
    ) -> TransferResult:
        source = _remote_path(remote_path)
        target = local_path.expanduser()
        if target.exists() or not target.parent.is_dir():
            raise DeviceOperationError(
                "LOCAL_TARGET_INVALID",
                "la destination locale doit être nouvelle et dans un dossier accessible",
            )
        result = self._run_raw(
            self._command(device, "fs", "cp", f":{source}", str(target)),
            context,
        )
        if result.returncode:
            result = normalize_mpremote_cleanup(
                result,
                evidence=lambda _value: target.is_file(),
            )
        if not target.is_file():
            raise DeviceOperationError(
                "DOWNLOAD_UNVERIFIED",
                "le fichier local attendu n'a pas été créé",
            )
        try:
            size = target.stat().st_size
        except OSError:
            size = 0
        return TransferResult(size, result.warnings)

    def run_python(
        self,
        device: DeviceRecord,
        local_path: Path,
        context: JobContext | None = None,
    ) -> ExecutionResult:
        source = _readable_local_file(local_path)
        if source.suffix.casefold() != ".py":
            raise DeviceOperationError("UNSUPPORTED_CONTENT", "seuls les fichiers .py peuvent être exécutés")
        marker = self._success_marker()
        result = self._run_mpremote(
            self._command(
                device,
                "run",
                str(source),
                "+",
                "exec",
                f"print('{marker}')",
            ),
            context,
            evidence=lambda value: (
                marker in value.stdout and not _remote_execution_failed(value)
            ),
        )
        if _remote_execution_failed(result):
            raise DeviceOperationError(
                "REMOTE_EXECUTION_FAILED",
                "le script distant a levé une erreur",
                details={"output": _without_marker(result.stdout, marker)[-512:]},
            )
        return ExecutionResult(
            _without_marker(result.stdout, marker),
            result.warnings,
        )

    def reset_runtime(
        self,
        device: DeviceRecord,
        context: JobContext | None = None,
    ) -> CommandResult:
        """Request a MicroPython reset; controller handshake proves recovery later."""

        result = self._run_raw(self._command(device, "reset"), context)
        if result.returncode and not _is_cleanup_only_eproto(result):
            raise _command_failure(result)
        return result

    def _run_raw(
        self,
        argv: tuple[str, ...],
        context: JobContext | None,
    ) -> CommandResult:
        return self.runner.run(argv, context, check=False)

    def _run_mpremote(
        self,
        argv: tuple[str, ...],
        context: JobContext | None,
        *,
        evidence: Callable[[CommandResult], bool],
    ) -> CommandResult:
        result = self._run_raw(argv, context)
        if result.returncode == 0:
            return result
        return normalize_mpremote_cleanup(result, evidence=evidence)

    def _verify_upload(
        self,
        device: DeviceRecord,
        source: Path,
        target: str,
        context: JobContext | None,
    ) -> CommandResult:
        expected_size = source.stat().st_size
        checksum = _file_crc32(source)
        marker = self._success_marker("VERIFY")
        path_literal = repr(target)
        code = (
            "import binascii\n"
            f"f=open({path_literal},'rb')\n"
            "n=0\nc=0\n"
            "while True:\n"
            " d=f.read(512)\n"
            " if not d: break\n"
            " n+=len(d)\n"
            " c=binascii.crc32(d,c)\n"
            "f.close()\n"
            f"print('{marker}:%d:%d'%(n,c&0xffffffff))"
        )
        verification = self._run_mpremote(
            self._command(device, "exec", code),
            context,
            evidence=lambda value: f"{marker}:{expected_size}:{checksum}" in value.stdout,
        )
        actual = f"{marker}:{expected_size}:{checksum}"
        if actual not in verification.stdout:
            raise DeviceOperationError(
                "UPLOAD_UNVERIFIED",
                "le fichier distant ne correspond pas au fichier local",
            )
        return verification

    def _success_marker(self, purpose: str = "OK") -> str:
        token = str(self._marker_factory()).strip()
        if not token or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", token):
            raise ValueError("marqueur mpremote invalide")
        return f"OSYN_MPREMOTE_{purpose}_{token}"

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
        try:
            process.wait(timeout=0.5)
        except (OSError, subprocess.TimeoutExpired):
            pass


def _close_process_pipes(process: Any) -> None:
    seen: set[int] = set()
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(process, name, None)
        if stream is None or not hasattr(stream, "close") or id(stream) in seen:
            continue
        seen.add(id(stream))
        try:
            stream.close()
        except (OSError, ValueError):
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


def normalize_mpremote_cleanup(
    result: CommandResult,
    *,
    evidence: Callable[[CommandResult], bool],
) -> CommandResult:
    """Normalize only a proven post-operation mpremote RTS/DTR EPROTO."""

    if result.returncode == 0:
        return result
    if not _is_cleanup_only_eproto(result):
        raise _command_failure(result)
    try:
        completed = bool(evidence(result))
    except Exception:
        completed = False
    if not completed:
        raise _command_failure(
            result,
            details={"cleanup_eproto_candidate": True, "operation_evidence": False},
        )
    warning = OperationWarning(
        "MPREMOTE_CLEANUP_EPROTO",
        "opération terminée; anomalie EPROTO pendant la fermeture RTS/DTR",
        {
            "returncode": result.returncode,
            "cleanup_only": True,
            "operation_evidence": True,
        },
    )
    return replace(
        result,
        returncode=0,
        warnings=(*result.warnings, warning),
    )


def _is_cleanup_only_eproto(result: CommandResult) -> bool:
    stderr = result.stderr.casefold()
    return bool(
        result.returncode
        and "oserror: [errno 71] protocol error" in stderr
        and "transport_serial.py" in stderr
        and "close" in stderr
        and any(
            marker in stderr
            for marker in (
                ".rts = false",
                ".dtr = false",
                "self._serial.rts",
                "self._serial.dtr",
            )
        )
    )


def _command_failure(
    result: CommandResult,
    *,
    details: dict[str, Any] | None = None,
) -> DeviceOperationError:
    message = (result.stderr or result.stdout or "échec de la commande appareil").strip()
    lowered = message.casefold()
    if any(
        value in lowered
        for value in (
            "no device",
            "device disconnected",
            "could not enter raw repl",
            "port not found",
            "no such file or directory: '/dev/tty",
            "cannot find any device",
        )
    ):
        code = "DEVICE_DISCONNECTED"
    elif any(value in lowered for value in ("permission denied", "access is denied")):
        code = "DEVICE_PERMISSION"
    else:
        code = "COMMAND_FAILED"
    return DeviceOperationError(
        code,
        message[:512],
        details={
            "returncode": result.returncode,
            "stderr_tail": result.stderr[-512:],
            **dict(details or {}),
        },
    )


def _remote_execution_failed(result: CommandResult) -> bool:
    output = f"{result.stdout}\n{result.stderr}".casefold()
    return "traceback (most recent call last):" in output


def _without_marker(output: str, marker: str) -> str:
    cleaned = "\n".join(
        line for line in output.splitlines() if line.strip() != marker
    )
    return cleaned + ("\n" if cleaned and output.endswith("\n") else "")


def _file_crc32(path: Path) -> int:
    checksum = 0
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(8192)
            if not chunk:
                break
            checksum = zlib.crc32(chunk, checksum)
    return checksum & 0xFFFFFFFF
