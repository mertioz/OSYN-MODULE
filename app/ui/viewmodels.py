from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.ui.design import StatusVisual, normalize_status, status_visual
from app.ui.device_viewmodels import (
    DeviceCenterView,
    DeviceFilesView,
    MicrocontrolView,
    WirelessCenterView,
    build_device_center_view,
    build_device_files_view,
    build_microcontrol_view,
    build_wireless_center_view,
)
from app.ui.network_viewmodels import NetworkCenterView, build_network_center_view
from app.ui.usb_viewmodels import USBCenterView, build_usb_center_view


@dataclass(frozen=True, slots=True)
class MetricView:
    label: str
    value: str
    detail: str = ""
    status: str = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class DetailRowView:
    label: str
    value: str
    status: str | None = None


@dataclass(frozen=True, slots=True)
class PanelView:
    title: str
    rows: tuple[DetailRowView, ...]


@dataclass(frozen=True, slots=True)
class ModuleView:
    identifier: str
    name: str
    description: str
    message: str
    status: str
    visual: StatusVisual


@dataclass(frozen=True, slots=True)
class JobView:
    identifier: str
    short_id: str
    name: str
    state: str
    visual: StatusVisual
    timestamp: str
    progress_percent: float | None
    progress_text: str
    resources: str
    error: str
    simulation: bool


@dataclass(frozen=True, slots=True)
class EventView:
    identifier: str
    event_type: str
    source: str
    timestamp: str
    summary: str
    simulation: bool


@dataclass(frozen=True, slots=True)
class DashboardView:
    core_status: str
    runtime_status: str
    metrics: tuple[MetricView, ...]
    health: tuple[DetailRowView, ...]
    module_counts: tuple[DetailRowView, ...]
    simulation_enabled: bool
    simulation_label: str


@dataclass(frozen=True, slots=True)
class BatteryView:
    available: bool
    percentage: int | None
    state: str
    source: str | None

    @property
    def display(self) -> str:
        if not self.available or self.percentage is None:
            return "BAT —"
        return f"BAT {self.percentage}%"


@dataclass(frozen=True, slots=True)
class UISnapshot:
    device_name: str
    generated_at: str
    dashboard: DashboardView
    modules: tuple[ModuleView, ...]
    jobs: tuple[JobView, ...]
    events: tuple[EventView, ...]
    system_panels: tuple[PanelView, ...]
    network: NetworkCenterView
    usb: USBCenterView
    devices: DeviceCenterView
    device_files: DeviceFilesView
    microcontrol: MicrocontrolView
    wireless: WirelessCenterView
    battery: BatteryView
    simulation_enabled: bool


def build_ui_snapshot(
    *,
    status_payload: Mapping[str, Any],
    modules_payload: Mapping[str, Any],
    runtime_payload: Mapping[str, Any],
    jobs_payload: Mapping[str, Any],
    events_payload: Mapping[str, Any],
    config_payload: Mapping[str, Any],
    network_payload: Mapping[str, Any] | None = None,
    usb_payload: Mapping[str, Any] | None = None,
    devices_payload: Mapping[str, Any] | None = None,
    device_files_payload: Mapping[str, Any] | None = None,
    microcontrol_payload: Mapping[str, Any] | None = None,
    wireless_payload: Mapping[str, Any] | None = None,
    battery_payload: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> UISnapshot:
    application = _mapping(status_payload.get("application"))
    system = _mapping(status_payload.get("system"))
    health = _mapping(status_payload.get("health"))
    runtime_jobs = _mapping(runtime_payload.get("jobs"))
    storage = _mapping(runtime_payload.get("storage"))
    simulation = _mapping(runtime_payload.get("simulation"))

    core_status = normalize_status(application.get("status"))
    runtime_status = normalize_status(runtime_payload.get("status"))
    modules = _module_views(modules_payload.get("modules"))
    jobs = _job_views(jobs_payload.get("jobs"))
    events = _event_views(events_payload.get("events"))
    module_counts = Counter(module.status for module in modules)
    available_modules = module_counts["AVAILABLE"]
    running_jobs = _safe_int(runtime_jobs.get("running"))
    queued_jobs = _safe_int(runtime_jobs.get("queued"))
    simulation_enabled = bool(simulation.get("enabled", False))
    simulation_label = (
        "SIMULATION · AUCUN MATÉRIEL" if simulation_enabled else "Simulation désactivée"
    )

    dashboard = DashboardView(
        core_status=core_status,
        runtime_status=runtime_status,
        metrics=(
            MetricView("OSYN CORE", status_visual(core_status).label, "État applicatif", core_status),
            MetricView(
                "MODULES",
                f"{available_modules} / {len(modules)}",
                "Disponibles",
                "AVAILABLE" if available_modules else "UNKNOWN",
            ),
            MetricView("JOBS ACTIFS", str(running_jobs), "Traitements en cours", "RUNNING" if running_jobs else "AVAILABLE"),
            MetricView("FILE D'ATTENTE", str(queued_jobs), "Jobs en attente", "QUEUED" if queued_jobs else "AVAILABLE"),
        ),
        health=_health_rows(health),
        module_counts=tuple(
            DetailRowView(status_visual(state).label.title(), str(module_counts[state]), state)
            for state in ("AVAILABLE", "UNKNOWN", "UNAVAILABLE", "DISABLED", "ERROR")
        ),
        simulation_enabled=simulation_enabled,
        simulation_label=simulation_label,
    )

    timestamp = now or datetime.now(timezone.utc)
    device_name = str(application.get("device_name") or config_payload.get("device_name") or "OSYN")
    battery = _battery_view(battery_payload)
    return UISnapshot(
        device_name=device_name,
        generated_at=timestamp.astimezone().strftime("%H:%M:%S"),
        dashboard=dashboard,
        modules=modules,
        jobs=jobs,
        events=events,
        system_panels=_system_panels(
            system=system,
            health=health,
            runtime=runtime_payload,
            storage=storage,
            config=config_payload,
        ),
        network=build_network_center_view(network_payload),
        usb=build_usb_center_view(usb_payload),
        devices=build_device_center_view(devices_payload),
        device_files=build_device_files_view(device_files_payload),
        microcontrol=build_microcontrol_view(microcontrol_payload),
        wireless=build_wireless_center_view(wireless_payload),
        battery=battery,
        simulation_enabled=simulation_enabled,
    )


def _battery_view(payload: Mapping[str, Any] | None) -> BatteryView:
    values = _mapping(payload)
    percentage = _safe_int_or_none(values.get("percentage"))
    available = bool(values.get("available", False)) and percentage is not None
    return BatteryView(
        available=available,
        percentage=percentage if available and 0 <= percentage <= 100 else None,
        state=str(values.get("state") or "UNAVAILABLE").upper(),
        source=(str(values["source"]) if values.get("source") else None),
    )


def format_timestamp(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        return "Horodatage indisponible"
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    return parsed.astimezone().strftime("%d/%m · %H:%M:%S")


def format_bytes(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return "Indisponible"
    size = float(value)
    for unit in ("o", "Kio", "Mio", "Gio"):
        if size < 1024 or unit == "Gio":
            precision = 0 if unit == "o" else 1
            return f"{size:.{precision}f} {unit}"
        size /= 1024
    return "Indisponible"


def _module_views(values: object) -> tuple[ModuleView, ...]:
    modules = []
    for raw in _sequence(values):
        item = _mapping(raw)
        status = normalize_status(item.get("status"))
        modules.append(
            ModuleView(
                identifier=str(item.get("identifier") or "module"),
                name=str(item.get("display_name") or item.get("identifier") or "Module"),
                description=str(item.get("description") or ""),
                message=str(item.get("message") or "Aucun détail disponible"),
                status=status,
                visual=status_visual(status),
            )
        )
    return tuple(modules)


def _job_views(values: object) -> tuple[JobView, ...]:
    jobs = []
    for raw in _sequence(values):
        item = _mapping(raw)
        identifier = str(item.get("id") or "job")
        state = normalize_status(item.get("state"))
        progress = _mapping(item.get("progress"))
        percent = _safe_float(progress.get("percent")) if progress else None
        error = _mapping(item.get("error"))
        resources = [str(value) for value in _sequence(item.get("resources"))]
        jobs.append(
            JobView(
                identifier=identifier,
                short_id=identifier[:8].upper(),
                name=str(item.get("name") or "Job sans nom"),
                state=state,
                visual=status_visual(state),
                timestamp=format_timestamp(item.get("finished_at") or item.get("created_at")),
                progress_percent=percent,
                progress_text=str(progress.get("message") or ""),
                resources=" · ".join(resources) if resources else "Aucune ressource",
                error=_job_error_text(error),
                simulation=bool(item.get("simulation", False)),
            )
        )
    return tuple(jobs)


def _job_error_text(error: Mapping[str, Any]) -> str:
    message = str(error.get("message") or "")
    if not message:
        return ""
    code = str(error.get("code") or "")
    details = _mapping(error.get("details"))
    context = tuple(
        str(value)
        for value in (
            code if code != "job_failed" else "",
            details.get("backend"),
            details.get("operation"),
        )
        if value
    )
    return f"{' · '.join(context)} · {message}" if context else message


def _event_views(values: object) -> tuple[EventView, ...]:
    events = []
    for raw in _sequence(values):
        item = _mapping(raw)
        payload = _mapping(item.get("payload"))
        events.append(
            EventView(
                identifier=str(item.get("id") or "event"),
                event_type=str(item.get("type") or "runtime.event"),
                source=str(item.get("source") or "runtime"),
                timestamp=format_timestamp(item.get("occurred_at")),
                summary=_event_summary(payload),
                simulation=bool(item.get("simulation", False)),
            )
        )
    return tuple(events)


def _event_summary(payload: Mapping[str, Any]) -> str:
    name = payload.get("name")
    state = payload.get("state")
    error = _mapping(payload.get("error"))
    if error.get("message"):
        return str(error["message"])
    if name and state:
        return f"{name} · {status_visual(state).label}"
    if name:
        return str(name)
    return "Événement runtime"


def _health_rows(health: Mapping[str, Any]) -> tuple[DetailRowView, ...]:
    if "error" in health:
        error = _mapping(health.get("error"))
        return (DetailRowView("Diagnostic", str(error.get("message") or "Erreur"), "ERROR"),)
    available = health.get("ram_available_mb")
    total = health.get("ram_total_mb")
    ram = (
        f"{available} / {total} Mo"
        if available is not None and total is not None
        else "Indisponible"
    )
    throttled = str(health.get("throttled") or "Indisponible")
    throttle_status = "AVAILABLE" if throttled.endswith("0x0") else "UNKNOWN"
    return (
        DetailRowView("Température", str(health.get("temperature") or "Indisponible")),
        DetailRowView("Mémoire disponible", ram),
        DetailRowView("Espace disque", _with_unit(health.get("disk_free_gb"), "Go")),
        DetailRowView("Throttling", throttled, throttle_status),
    )


def _system_panels(
    *,
    system: Mapping[str, Any],
    health: Mapping[str, Any],
    runtime: Mapping[str, Any],
    storage: Mapping[str, Any],
    config: Mapping[str, Any],
) -> tuple[PanelView, ...]:
    jobs = _mapping(runtime.get("jobs"))
    hardware = _mapping(config.get("hardware"))
    return (
        PanelView(
            "Appareil",
            (
                DetailRowView("Nom", str(config.get("device_name") or "OSYN")),
                DetailRowView("Hôte", str(system.get("Hostname") or "Indisponible")),
                DetailRowView("Système", str(system.get("Systeme") or "Indisponible")),
                DetailRowView("Architecture", str(system.get("Machine") or "Indisponible")),
                DetailRowView("Python", str(system.get("Python") or "Indisponible")),
            ),
        ),
        PanelView("Santé", _health_rows(health)),
        PanelView(
            "Runtime & stockage",
            (
                DetailRowView("Runtime", status_visual(runtime.get("status")).label, normalize_status(runtime.get("status"))),
                DetailRowView("Workers", f"{_safe_int(jobs.get('workers_alive'))} / {_safe_int(jobs.get('workers'))}"),
                DetailRowView("Backend", str(storage.get("backend") or "Indisponible")),
                DetailRowView("Schéma", str(storage.get("schema_version") or "Indisponible")),
                DetailRowView("Taille base", format_bytes(storage.get("size_bytes"))),
            ),
        ),
        PanelView(
            "Interface",
            (
                DetailRowView("Cible", "Écran tactile 7 pouces"),
                DetailRowView("Résolution", "1024 × 600"),
                DetailRowView("Découverte", "Active" if hardware.get("discovery_enabled", True) else "Désactivée"),
                DetailRowView("Accès matériel UI", "Aucun"),
            ),
        ),
    )


def _with_unit(value: object, unit: str) -> str:
    if value is None:
        return "Indisponible"
    return f"{value} {unit}"


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: object) -> Sequence[Any]:
    return value if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else ()


def _safe_int(value: object) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _safe_int_or_none(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if 0 <= parsed <= 100 else None


def _safe_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
