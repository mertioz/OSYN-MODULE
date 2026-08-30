from __future__ import annotations

import os
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import IO, Any, Callable


HOTPLUG_SUBSYSTEMS = frozenset({"usb", "tty", "block"})
HOTPLUG_ACTIONS = frozenset({"add", "remove", "change", "move", "bind", "unbind"})


@dataclass(frozen=True, slots=True)
class HotplugEvent:
    action: str
    subsystem: str
    device_path: str
    sequence: str = ""


def parse_udev_properties(values: dict[str, str]) -> HotplugEvent | None:
    action = values.get("ACTION", "").strip().casefold()
    subsystem = values.get("SUBSYSTEM", "").strip().casefold()
    device_path = values.get("DEVPATH", "").strip()
    if action not in HOTPLUG_ACTIONS or subsystem not in HOTPLUG_SUBSYSTEMS or not device_path:
        return None
    return HotplugEvent(action, subsystem, device_path, values.get("SEQNUM", ""))


class HotplugDebouncer:
    """Deduplicate repeated udev events with fixed memory."""

    def __init__(self, interval: float = 0.35, capacity: int = 128) -> None:
        if interval <= 0 or capacity < 1:
            raise ValueError("paramètres de debounce invalides")
        self.interval = interval
        self.capacity = capacity
        self._seen: dict[tuple[str, str, str], float] = {}
        self._lock = threading.Lock()

    def accept(self, event: HotplugEvent, *, now: float | None = None) -> bool:
        timestamp = time.monotonic() if now is None else now
        key = (event.action, event.subsystem, event.device_path)
        with self._lock:
            previous = self._seen.get(key)
            self._seen[key] = timestamp
            if len(self._seen) > self.capacity:
                oldest = sorted(self._seen.items(), key=lambda item: item[1])[
                    : len(self._seen) - self.capacity
                ]
                for old_key, _value in oldest:
                    self._seen.pop(old_key, None)
        return previous is None or timestamp - previous >= self.interval


class UdevMonitor:
    """One lightweight `udevadm monitor` process; no repeated enumeration."""

    def __init__(
        self,
        callback: Callable[[HotplugEvent], None],
        *,
        popen_factory: Callable[..., Any] = subprocess.Popen,
        debouncer: HotplugDebouncer | None = None,
    ) -> None:
        self._callback = callback
        self._popen_factory = popen_factory
        self._debouncer = debouncer or HotplugDebouncer()
        self._process: Any | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.error: str | None = None

    @property
    def running(self) -> bool:
        with self._lock:
            return bool(self._thread and self._thread.is_alive())

    def start(self) -> bool:
        if os.name != "posix":
            self.error = "udev indisponible hors Linux"
            return False
        with self._lock:
            if self._thread and self._thread.is_alive():
                return True
            try:
                self._process = self._popen_factory(
                    [
                        "udevadm",
                        "monitor",
                        "--udev",
                        "--property",
                        "--subsystem-match=usb",
                        "--subsystem-match=tty",
                        "--subsystem-match=block",
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    shell=False,
                )
            except (OSError, ValueError) as exc:
                self.error = f"{type(exc).__name__}: {exc}"
                self._process = None
                return False
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._read_loop,
                name="osyn-udev-monitor",
                daemon=True,
            )
            self._thread.start()
            self.error = None
            return True

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        with self._lock:
            process = self._process
            thread = self._thread
        if process is not None:
            try:
                process.terminate()
            except OSError:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, timeout))
        if process is not None:
            try:
                process.wait(timeout=0.2)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    process.kill()
                except OSError:
                    pass
        with self._lock:
            self._process = None
            self._thread = None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=0.5)

    def _read_loop(self) -> None:
        with self._lock:
            process = self._process
        stream: IO[str] | None = getattr(process, "stdout", None)
        if stream is None:
            return
        properties: dict[str, str] = {}
        try:
            for raw_line in stream:
                if self._stop.is_set():
                    break
                line = raw_line.strip()
                if not line:
                    self._emit(properties)
                    properties = {}
                    continue
                if "=" in line and not line.startswith("UDEV "):
                    key, value = line.split("=", 1)
                    properties[key] = value
            self._emit(properties)
            returncode = process.poll()
            if returncode not in {None, 0} and not self._stop.is_set():
                self.error = f"udevadm monitor terminé avec le code {returncode}"
        except (OSError, ValueError) as exc:
            if not self._stop.is_set():
                self.error = f"{type(exc).__name__}: {exc}"

    def _emit(self, properties: dict[str, str]) -> None:
        event = parse_udev_properties(properties)
        if event is None or not self._debouncer.accept(event):
            return
        try:
            self._callback(event)
        except Exception:
            return
