"""Appliance-authorized connection policy, separate from passive USB discovery."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from app.devices.models import DeviceCapability
from app.runtime.jobs import JobNotFoundError


@dataclass(frozen=True, slots=True)
class PicoPolicy:
    device_id: str = ""
    controller_id: str = ""
    paused: bool = False


class PicoPolicyStore:
    def __init__(self, path=None):
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) if os.name == "posix" else Path(os.environ.get("LOCALAPPDATA", Path.home() / ".config"))
        self.path = Path(path) if path else base / "osyn/pico-controller.json"

    def load(self):
        try:
            if self.path.stat().st_size > 4096:
                return PicoPolicy()
            value = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(value, dict) or type(value.get("paused", False)) is not bool:
                return PicoPolicy()
            device, controller = value.get("device_id", ""), value.get("controller_id", "")
            if not isinstance(device, str) or len(device) > 256 or not isinstance(controller, str) or len(controller) > 128:
                return PicoPolicy()
            return PicoPolicy(device, controller, value.get("paused", False))
        except (OSError, UnicodeError, ValueError):
            return PicoPolicy()

    def save(self, policy):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(asdict(policy)) + "\n", encoding="utf-8")
            os.chmod(temporary, 0o600)
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)


class PicoReconnectManager:
    """One pending runtime job, finite backoff, no additional worker or serial owner.

    tick is called by the existing UI data worker, never Tk. Only a known USB
    identity or a single Pico candidate is probed; successful osyn-pico handshake
    establishes trust. Maintenance/manual disconnect persists a pause.
    """
    BACKOFF = (2, 5, 15, 30, 60)
    HEALTH_INTERVAL = 30

    def __init__(self, microcontrol, *, enabled=False, store=None, monotonic=time.monotonic):
        self.micro = microcontrol
        self.runtime = microcontrol.runtime
        self.enabled = enabled
        self.store = store or PicoPolicyStore()
        self.policy = self.store.load()
        self.clock = monotonic
        self._lock = threading.RLock()
        self._pending = None
        self._next = 0.0
        self._failures = 0
        self._present = None
        self._closed = False
        self._error = ""
        self.micro.on_connected = self.remember
        self._stop = threading.Event()
        self._thread = None
        self._was_ready = False

    def start(self):
        if self.enabled and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="osyn-pico-policy", daemon=True)
            self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(1)

    def _save(self):
        try:
            self.store.save(self.policy)
            self._error = ""
        except OSError:
            self._error = "Impossible d’enregistrer la préférence de connexion Pico"
            logging.getLogger("osyn.microcontrol").warning(self._error)

    def remember(self, identifier, handshake):
        with self._lock:
            policy = PicoPolicy(identifier, str(handshake.info.get("device_id") or ""), self.policy.paused)
            if policy != self.policy:
                self.policy = policy
                self._save()

    def pause(self):
        with self._lock:
            self.policy = replace(self.policy, paused=True)
            self._save()
            if self._pending:
                self.runtime.jobs_manager.cancel(self._pending)

    def resume(self):
        with self._lock:
            self.policy = replace(self.policy, paused=False)
            self._next = 0
            self._failures = 0
            self._save()

    def _candidate(self):
        if self.policy.device_id:
            return self.micro.devices.get(self.policy.device_id, require_connected=True)
        candidates = [device for device in self.micro.devices.list()
                      if device.connected and device.capabilities & {
                          DeviceCapability.MICROCONTROL_CANDIDATE, DeviceCapability.OSYN_CONTROLLER}]
        return candidates[0] if len(candidates) == 1 else None

    def tick(self):
        with self._lock:
            if self._closed or not self.enabled or self.policy.paused:
                return
            now = self.clock()
            if self._pending:
                try:
                    job = self.runtime.jobs_manager.get(self._pending)
                except JobNotFoundError:
                    job = None
                if job and not job.state.terminal:
                    return
                self._pending = None
                if job and job.state.value != "SUCCEEDED":
                    self._next = now + self.BACKOFF[min(self._failures, len(self.BACKOFF) - 1)]
                    self._failures += 1
                else:
                    self._next = now + self.HEALTH_INTERVAL
                    self._failures = 0
            device = self._candidate()
            present = (device.identifier, tuple(device.endpoints.get("serial", ()))) if device else None
            if present != self._present:
                self._present = present
                self._next = now
                self._failures = 0
            ready = device is not None and DeviceCapability.OSYN_CONTROLLER in device.capabilities
            if self._was_ready and device is not None and not ready:
                # A known loss/reset deserves one immediate attempt. Subsequent
                # failed handshakes still follow the normal bounded backoff.
                self._next = now
                self._failures = 0
            self._was_ready = ready
            if device is None or now < self._next:
                return
            if self.micro.transport_ownership.snapshot().get(device.identifier):
                self._next = now + 2
                return
            if self.runtime.jobs_manager.has_active_resources(("pico", "usb")):
                self._next = now + 2
                return
            try:
                if DeviceCapability.OSYN_CONTROLLER in device.capabilities:
                    job = self.micro.check_controller(device.identifier)
                else:
                    job = self.micro.connect_controller(device.identifier, expected_controller_id=self.policy.controller_id or None)
                self._pending = job.id
            except Exception as error:
                self._next = now + self.BACKOFF[min(self._failures, len(self.BACKOFF) - 1)]
                self._failures += 1
                self._error = str(error)

    def snapshot(self):
        with self._lock:
            return {"enabled": self.enabled, "paused": self.policy.paused, "pending": self._pending is not None,
                    "failures": self._failures, "error": self._error}

    def close(self):
        with self._lock:
            self._closed = True
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
