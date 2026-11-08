from __future__ import annotations

import logging
import os
import sys

from app.application import OSYNApplication
from app.configuration import OSYNConfig
from app.devices.controller import DeviceActionController
from app.devices.filesystems import DeviceFilesystemRouter
from app.devices.service import DeviceFilesystemService
from app.microcontrol.controller import MicrocontrolActionController
from app.microcontrol.ownership import PicoTransportCoordinator
from app.microcontrol.service import MicrocontrolService
from app.microcontrol.reconnect import PicoReconnectManager
from app.runtime.service import RuntimeService
from app.network.controller import NetworkActionController
from app.network.service import NetworkService
from app.power.battery import read_battery_status
from app.power.shutdown import request_power_off
from app.python_runner.runner import PythonRunner
from app.ui.controller import RefreshController
from app.ui.data import OSYNUIDataProvider
from app.ui.preferences import UISettingsStore
from app.ui.sound import PressFeedback
from app.usb.controller import USBActionController
from app.usb.handlers import ProfileUSBHandler, USBHandlerRegistry
from app.usb.service import USBService
from app.captures.store import CaptureStore
from app.tools.pico import PicoToolAdapter
from app.tools.proxmark import ProxmarkAdapter
from app.tools.service import ToolsService


class UIUnavailableError(RuntimeError):
    """Tk or a graphical display is unavailable."""


def _running_as_root() -> bool:
    return os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() == 0


def launch_ui(
    config: OSYNConfig,
    *,
    fullscreen: bool = False,
    appliance: bool = False,
    simulation: bool = False,
    hide_cursor: bool = False,
    refresh_ms: int = 2_000,
    auto_close_ms: int | None = None,
) -> int:
    if _running_as_root():
        raise UIUnavailableError(
            "l'interface tactile refuse de s'executer avec les privileges root"
        )
    try:
        import tkinter as tk
        from app.ui.window import OSYNWindow
    except (ImportError, ModuleNotFoundError) as exc:
        raise UIUnavailableError(
            "Tkinter n'est pas disponible ; installez le support Tk du systeme"
        ) from exc

    runtime = RuntimeService(
        config.runtime,
        simulation_enabled=simulation or config.runtime.simulation_enabled,
    )
    application = OSYNApplication(
        config,
        runtime_health_provider=runtime.health,
    )
    network_service = NetworkService(runtime)
    network_actions = NetworkActionController(network_service)
    usb_handlers = USBHandlerRegistry()
    usb_handlers.register(ProfileUSBHandler(config.hardware.profiles))
    pico_transport = PicoTransportCoordinator()
    usb_service = USBService(
        runtime,
        handlers=usb_handlers,
        transport_ownership=pico_transport,
    )
    usb_actions = USBActionController(usb_service)
    device_filesystems = DeviceFilesystemService(
        runtime,
        DeviceFilesystemRouter(usb_service.devices),
        transport_ownership=pico_transport,
    )
    device_actions = DeviceActionController(device_filesystems)
    microcontrol_service = MicrocontrolService(
        runtime,
        usb_service.devices,
        transport_ownership=pico_transport,
    )
    pico_reconnect = PicoReconnectManager(microcontrol_service,
        enabled=appliance and not (simulation or config.runtime.simulation_enabled))
    microcontrol_actions = MicrocontrolActionController(microcontrol_service, pico_reconnect)
    def controller_snapshot():
        payload = microcontrol_service.snapshot()
        policy = pico_reconnect.snapshot()
        payload["current"]["auto_connect"] = policy
        for item in payload["controllers"]:
            item["auto_connect"] = policy
        return payload
    tools_service = ToolsService(runtime,
        PicoToolAdapter(microcontrol_service, allow_radio_transmit=config.tools.allow_subghz_transmit),
        ProxmarkAdapter(usb_service.devices, pico_transport, executable=config.tools.proxmark_executable),
        store=CaptureStore(config.tools.library_path))
    from app.tools.observers import ObserverService
    observers = ObserverService(runtime, tools_service.pico, tools_service.record_passive,
        enabled=appliance and not (simulation or config.runtime.simulation_enabled),
        paused=lambda: pico_reconnect.snapshot()["paused"], on_observation=tools_service.live_observation)
    tools_service.observers = observers
    def on_pico_connected(identifier, handshake):
        pico_reconnect.remember(identifier, handshake)
        observers.link_ready()
    microcontrol_service.on_connected = on_pico_connected
    observers.start()
    usb_service.start()
    pico_reconnect.start()
    provider = OSYNUIDataProvider(
        application,
        runtime,
        network_provider=network_service.snapshot,
        usb_provider=usb_service.snapshot,
        battery_provider=lambda: read_battery_status().to_dict(),
        devices_provider=usb_service.devices.snapshot,
        device_files_provider=device_filesystems.snapshot,
        microcontrol_provider=controller_snapshot,
        tools_provider=tools_service.snapshot,
        activity_provider=runtime.ui_activity,
    )
    provider.start_cached()
    controller = RefreshController(
        provider.load_cached,
        invalidator=provider.invalidate_dynamic,
        revision=provider.revision,
        event_handler=provider.on_event,
    )
    python_runner = PythonRunner(config.python_runner, event_bus=runtime.events_bus)
    settings_store = UISettingsStore()
    ui_settings = settings_store.load()
    feedback = PressFeedback(microcontrol_service.play_feedback, enabled=ui_settings.ui_sounds)
    power_off = request_power_off if appliance and not runtime.simulation_enabled and sys.platform == "linux" else None
    logger = logging.getLogger("osyn.ui")
    try:
        try:
            window = OSYNWindow(
                controller,
                refresh_ms=refresh_ms,
                fullscreen=fullscreen,
                appliance=appliance,
                feedback=feedback,
                hide_cursor=hide_cursor,
                network_actions=network_actions,
                usb_actions=usb_actions,
                device_actions=device_actions,
                microcontrol_actions=microcontrol_actions,
                tools_actions=tools_service,
                event_bus=runtime.events_bus,
                settings_store=settings_store,
                ui_settings=ui_settings,
                python_runner=python_runner,
                auto_close_ms=auto_close_ms,
                power_off=power_off,
            )
        except tk.TclError as exc:
            raise UIUnavailableError(
                f"Environnement graphique indisponible : {exc}"
            ) from exc
        logger.info(
            "Interface OSYN demarree : 1024x600, fullscreen=%s, simulation=%s, curseur_masque=%s",
            fullscreen,
            simulation or config.runtime.simulation_enabled,
            hide_cursor,
        )
        try:
            window.run()
        except tk.TclError as exc:
            raise UIUnavailableError(
                f"Session graphique interrompue : {exc}"
            ) from exc
        return 0
    finally:
        observers.close()
        pico_reconnect.close()
        feedback.close()
        controller.close(wait=True)
        provider.close()
        python_runner.close()
        usb_service.close()
        runtime.close()
        logger.info("Interface OSYN arretee")
