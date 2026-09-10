from __future__ import annotations

import time
import threading
from collections.abc import Callable, Mapping
from typing import Any

from app.application import OSYNApplication
from app.runtime.service import RuntimeService
from app.ui.viewmodels import UISnapshot, build_ui_snapshot


class OSYNUIDataProvider:
    """Reads existing public application/runtime APIs without touching hardware."""

    def __init__(
        self,
        application: OSYNApplication,
        runtime: RuntimeService,
        *,
        history_limit: int = 12,
        network_provider: Callable[[], Mapping[str, Any]] | None = None,
        usb_provider: Callable[[], Mapping[str, Any]] | None = None,
        battery_provider: Callable[[], Mapping[str, Any]] | None = None,
        devices_provider: Callable[[], Mapping[str, Any]] | None = None,
        device_files_provider: Callable[[], Mapping[str, Any]] | None = None,
        microcontrol_provider: Callable[[], Mapping[str, Any]] | None = None,
        tools_provider: Callable[[], Mapping[str, Any]] | None = None,
        activity_provider: Callable[[int], tuple[Mapping[str, Any], Mapping[str, Any]]] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if history_limit < 1:
            raise ValueError("history_limit doit etre positif")
        self._application = application
        self._runtime = runtime
        self._history_limit = history_limit
        self._network_provider = network_provider
        self._usb_provider = usb_provider
        self._battery_provider = battery_provider
        self._devices_provider = devices_provider
        self._device_files_provider = device_files_provider
        self._microcontrol_provider = microcontrol_provider
        self._tools_provider = tools_provider
        self._activity_provider = activity_provider
        self._monotonic = monotonic
        self._cache: dict[str, tuple[float, Mapping[str, Any]]] = {}
        self._cache_lock = threading.Lock()
        self._cache_generation = 0
        self._seen_terminal_network_jobs: set[str] = set()
        self._backend_cache = None

    def start_cached(self):
        from app.ui.state_cache import BackendCache
        providers = {
            "status": (self._application.status, 15),
            "modules": (self._application.modules, 60),
            "runtime": (self._runtime.health, 10),
            "config": (self._application.effective_config, 300),
        }
        if self._network_provider:
            providers["network"] = (self._network_provider, 30)
        if self._battery_provider:
            providers["battery"] = (self._battery_provider, 30)
        self._backend_cache = BackendCache(providers, self._runtime.events_bus.changed, clock=self._monotonic)
        self._backend_cache.schedule_due()

    def revision(self):
        if self._backend_cache is not None:
            self._backend_cache.schedule_due()
        return self._runtime.events_bus.revision

    def on_event(self, event):
        if (self._backend_cache is not None and event.event_type in {"job.succeeded", "job.failed", "job.cancelled"}
                and str(event.payload.get("name", "")).startswith("network.")):
            self._backend_cache.invalidate("network")

    def load_cached(self):
        """Only cached/memory APIs: no discovery, subprocess, port or SQLite."""
        values = self._backend_cache.snapshot()
        jobs, events = self._activity_provider(self._history_limit)
        usb = self._usb_provider() if self._usb_provider else {}
        runtime = dict(values.get("runtime", {}))
        runtime["jobs"] = self._runtime.jobs_manager.health()
        runtime.setdefault("simulation", {"enabled": self._runtime.simulation_enabled})
        return build_ui_snapshot(
            status_payload=values.get("status", {}), modules_payload=values.get("modules", {}),
            runtime_payload=runtime, config_payload=values.get("config", {}),
            jobs_payload=jobs, events_payload=events, network_payload=values.get("network"),
            battery_payload=values.get("battery"), usb_payload=usb,
            devices_payload=usb.get("shared") if isinstance(usb, Mapping) else None,
            device_files_payload=self._device_files_provider() if self._device_files_provider else None,
            microcontrol_payload=self._microcontrol_provider() if self._microcontrol_provider else None,
            tools_payload=self._tools_provider() if self._tools_provider else None)

    def close(self):
        if self._backend_cache is not None:
            self._backend_cache.close()

    def invalidate_dynamic(self) -> None:
        """Called after explicit user actions, never by the periodic UI tick."""

        if self._backend_cache is not None:
            self._backend_cache.invalidate("network")
            return
        with self._cache_lock:
            for key in ("status", "runtime", "network", "battery"):
                self._cache.pop(key, None)
            self._cache_generation += 1

    def load(self) -> UISnapshot:
        now = self._monotonic()
        if self._activity_provider is None:
            jobs_payload = self._runtime.list_jobs(self._history_limit)
            events_payload = self._runtime.list_events(self._history_limit)
        else:
            jobs_payload, events_payload = self._activity_provider(self._history_limit)
        terminal_network = {
            str(item.get("id"))
            for item in jobs_payload.get("jobs", ())
            if isinstance(item, Mapping)
            and str(item.get("name", "")).startswith("network.")
            and str(item.get("state", "")) in {"SUCCEEDED", "FAILED", "CANCELLED"}
        }
        if terminal_network - self._seen_terminal_network_jobs:
            with self._cache_lock:
                self._cache.pop("network", None)
                self._cache_generation += 1
        self._seen_terminal_network_jobs = terminal_network
        usb_payload = self._usb_provider() if self._usb_provider is not None else None
        shared_from_usb = (
            usb_payload.get("shared")
            if isinstance(usb_payload, Mapping)
            and isinstance(usb_payload.get("shared"), Mapping)
            else None
        )
        return build_ui_snapshot(
            status_payload=self._cached("status", self._application.status, 12.0, now),
            modules_payload=self._cached("modules", self._application.modules, 60.0, now),
            runtime_payload=self._cached("runtime", self._runtime.health, 2.0, now),
            jobs_payload=jobs_payload,
            events_payload=events_payload,
            config_payload=self._cached("config", self._application.effective_config, 300.0, now),
            network_payload=(
                self._cached("network", self._network_provider, 12.0, now)
                if self._network_provider is not None else None
            ),
            usb_payload=usb_payload,
            battery_payload=(
                self._cached("battery", self._battery_provider, 30.0, now)
                if self._battery_provider is not None else None
            ),
            devices_payload=(
                shared_from_usb
                if shared_from_usb is not None
                else self._devices_provider()
                if self._devices_provider is not None
                else None
            ),
            device_files_payload=(
                self._device_files_provider() if self._device_files_provider is not None else None
            ),
            microcontrol_payload=(
                self._microcontrol_provider() if self._microcontrol_provider is not None else None
            ),
            tools_payload=(
                self._tools_provider() if self._tools_provider is not None else None
            ),
        )

    def _cached(
        self,
        key: str,
        provider: Callable[[], Mapping[str, Any]],
        ttl: float,
        now: float,
    ) -> Mapping[str, Any]:
        with self._cache_lock:
            cached = self._cache.get(key)
            generation = self._cache_generation
        if cached is not None and now - cached[0] < ttl:
            return cached[1]
        value = provider()
        if not isinstance(value, Mapping):
            raise TypeError(f"provider UI {key} invalide")
        detached = dict(value)
        with self._cache_lock:
            if generation == self._cache_generation:
                self._cache[key] = (now, detached)
        return detached
