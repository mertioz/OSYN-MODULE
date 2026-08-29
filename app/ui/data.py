from __future__ import annotations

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
    ) -> None:
        if history_limit < 1:
            raise ValueError("history_limit doit etre positif")
        self._application = application
        self._runtime = runtime
        self._history_limit = history_limit
        self._network_provider = network_provider
        self._usb_provider = usb_provider
        self._battery_provider = battery_provider

    def load(self) -> UISnapshot:
        return build_ui_snapshot(
            status_payload=self._application.status(),
            modules_payload=self._application.modules(),
            runtime_payload=self._runtime.health(),
            jobs_payload=self._runtime.list_jobs(self._history_limit),
            events_payload=self._runtime.list_events(self._history_limit),
            config_payload=self._application.effective_config(),
            network_payload=(
                self._network_provider() if self._network_provider is not None else None
            ),
            usb_payload=(
                self._usb_provider() if self._usb_provider is not None else None
            ),
            battery_payload=(
                self._battery_provider() if self._battery_provider is not None else None
            ),
        )
