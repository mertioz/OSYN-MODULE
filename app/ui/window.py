from __future__ import annotations

import time
import tkinter as tk
import queue
from datetime import datetime
from pathlib import Path
from tkinter import ttk
from typing import Any

from app.filesystem.explorer import FileExplorer, FileExplorerError
from app.devices.controller import DeviceActionController
from app.microcontrol.controller import MicrocontrolActionController
from app.network.controller import NetworkActionController
from app.python_runner.runner import PythonRunner
from app.ui.appliance_screens import (
    FilesScreen,
    HomeScreen,
    SettingsScreen,
)
from app.runtime.events import EventBus, EventSubscription
from app.ui.controller import RefreshController, diff_snapshots
from app.ui.device_screens import MicrocontrolScreen, MoreScreen
from app.ui.tools_screen import ToolsScreen
from app.ui.design import (
    DOCK_GAP,
    DOCK_HEIGHT,
    DOCK_SIDE_MARGIN,
    HEADER_HEIGHT,
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_WIDTH,
    WINDOW_HEIGHT,
    WINDOW_WIDTH,
    shell_layout,
    theme_palette,
)
from app.ui.navigation import NAVIGATION_ITEMS, NavigationState, ScreenId
from app.ui.network_screen import NetworkScreen
from app.ui.preferences import UISettings, UISettingsStore
from app.ui.sound import PressFeedback, TouchFeedbackBindings, KeyboardFeedbackBindings, TOOLS_TOUCH
from app.ui.python_screen import PythonScreen
from app.ui.theme import apply_native_widget_theme, configure_osyn_theme
from app.ui.usb_screen import USBScreen
from app.ui.toasts import ToastOverlay, ToastQueue
from app.ui.viewmodels import UISnapshot
from app.ui.virtual_keyboard import VirtualKeyboardController, VirtualKeyboardPanel
from app.usb.controller import USBActionController


SCREEN_TITLES = {
    ScreenId.HOME: "Accueil",
    ScreenId.FILES: "Fichiers",
    ScreenId.PYTHON: "Python",
    ScreenId.NETWORK: "Réseau",
    ScreenId.TOOLS: "Outils",
    ScreenId.MICROCONTROL: "Contrôleur Pico",
    ScreenId.USB: "USB",
    ScreenId.SETTINGS: "Réglages",
    ScreenId.MORE: "Plus",
}

SCREEN_DESCRIPTIONS = {
    ScreenId.HOME: "Choisissez une activité dans la barre du bas.",
    ScreenId.FILES: "Parcourez vos dossiers et les fichiers de vos appareils.",
    ScreenId.PYTHON: "Écrivez un script, puis lancez-le pour voir son résultat.",
    ScreenId.NETWORK: "Connectez le Wi-Fi, le Bluetooth ou un câble réseau.",
    ScreenId.TOOLS: "Lisez vos équipements et retrouvez vos captures.",
    ScreenId.MICROCONTROL: "Modules, connexion et diagnostics du Pico.",
    ScreenId.USB: "Connexions USB, fichiers et console série.",
    ScreenId.SETTINGS: "Personnalisez l’écran, l’horloge et le son tactile.",
    ScreenId.MORE: "Autres outils et réglages de votre OSYN.",
}


class OSYNWindow:
    def __init__(
        self,
        controller: RefreshController,
        *,
        refresh_ms: int = 2_000,
        fullscreen: bool = False,
        appliance: bool = False,
        feedback: PressFeedback | None = None,
        hide_cursor: bool = False,
        network_actions: NetworkActionController | None = None,
        usb_actions: USBActionController | None = None,
        device_actions: DeviceActionController | None = None,
        microcontrol_actions: MicrocontrolActionController | None = None,
        tools_actions=None,
        event_bus: EventBus | None = None,
        settings_store: UISettingsStore | None = None,
        ui_settings: UISettings | None = None,
        file_explorer: FileExplorer | None = None,
        python_runner: PythonRunner | None = None,
        auto_close_ms: int | None = None,
    ) -> None:
        if not 500 <= refresh_ms <= 60_000:
            raise ValueError("refresh_ms doit etre compris entre 500 et 60000")
        self.controller = controller
        self.network_actions = network_actions
        self.usb_actions = usb_actions
        self.device_actions = device_actions
        self.microcontrol_actions = microcontrol_actions
        self.tools_actions = tools_actions
        self.refresh_ms = refresh_ms
        self.settings_store = settings_store or UISettingsStore()
        self.settings = ui_settings or self.settings_store.load()
        self.file_explorer = file_explorer or _default_file_explorer()
        self.python_runner = python_runner or PythonRunner()
        self.root = tk.Tk(className="OSYNAppliance" if appliance else "OSYN")
        self.feedback = feedback
        self._feedback_bindings = TouchFeedbackBindings(self.root, feedback) if feedback else None
        self._keyboard_feedback = KeyboardFeedbackBindings(self.root, feedback) if feedback else None
        self.root.title("OSYN · Appliance")
        self.root.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}+0+0")
        self.root.minsize(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT)
        if hide_cursor or appliance:
            self.root.configure(cursor="none")
        if fullscreen or appliance:
            self.root.attributes("-fullscreen", True)
            if not hide_cursor and not appliance:
                self.root.bind(
                    "<Escape>",
                    lambda _event: self.root.attributes("-fullscreen", False),
                )
        configure_osyn_theme(self.root, self.settings.theme)
        self.navigation = NavigationState()
        self._next_refresh = time.monotonic()
        self._poll_handle: str | None = None
        self._clock_handle: str | None = None
        self._last_snapshot: UISnapshot | None = None
        self._event_subscription: EventSubscription | None = (
            event_bus.subscribe(capacity=16) if event_bus is not None else None
        )
        self._toast_queue = ToastQueue()
        self._build_layout()
        apply_native_widget_theme(self.root, self.settings.theme)
        self._toast_overlay = ToastOverlay(self.root, self._toast_queue, self._open_device)
        self._select_screen(ScreenId.HOME)
        self._tick_clock()
        self.root.protocol("WM_DELETE_WINDOW", self._close_window)
        self.controller.request_refresh()
        self._poll_handle = self.root.after(80, self._poll_refresh)
        if auto_close_ms is not None:
            self.root.after(auto_close_ms, self._close_window)

    def _build_layout(self) -> None:
        shell = ttk.Frame(self.root, style="Root.TFrame")
        self._shell = shell
        shell.pack(fill="both", expand=True)
        shell.rowconfigure(0, minsize=HEADER_HEIGHT)
        shell.rowconfigure(1, weight=1)
        shell.rowconfigure(2, minsize=DOCK_HEIGHT)
        shell.columnconfigure(0, weight=1)

        header = ttk.Frame(shell, style="Header.TFrame", padding=(28, 10, 28, 6))
        self._header = header
        header.grid(row=0, column=0, sticky="nsew")
        header.columnconfigure(2, weight=1)
        ttk.Button(
            header, text="OSYN", style="Home.TButton",
            command=lambda: self._select_screen(ScreenId.HOME),
        ).grid(row=0, column=0, rowspan=2, sticky="w")
        self._title_label = ttk.Label(header, text="Home", style="ScreenTitle.TLabel")
        self._title_label.grid(row=0, column=1, sticky="w", padx=(22, 0))
        self._system_state_label = ttk.Label(
            header, text="INITIALISING", style="ScreenMeta.TLabel"
        )
        self._system_state_label.grid(row=1, column=1, sticky="w", padx=(22, 0))

        clock = ttk.Frame(header, style="Header.TFrame")
        clock.grid(row=0, column=3, rowspan=2, sticky="e")
        self._date_label = ttk.Label(clock, style="HeaderDate.TLabel")
        self._date_label.grid(row=0, column=0, sticky="e", padx=(0, 12))
        self._time_label = ttk.Label(clock, style="HeaderTime.TLabel")
        self._time_label.grid(row=1, column=0, sticky="e", padx=(0, 12))
        self._battery_label = ttk.Label(clock, text="BAT —", style="HeaderBattery.TLabel")
        self._battery_label.grid(row=0, column=1, rowspan=2, sticky="e")

        container = ttk.Frame(shell, style="Root.TFrame")
        container.grid(row=1, column=0, sticky="nsew")
        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)
        home = HomeScreen(container, self.settings)
        network = NetworkScreen(
            container,
            self.network_actions,
            request_refresh=self._request_action_refresh,
        )
        settings = SettingsScreen(
            container,
            self.settings,
            self._persist_appearance,
            self._open_network,
        )
        python = PythonScreen(container, self.python_runner)
        files = FilesScreen(
            container,
            self.file_explorer,
            open_python=self._open_python,
            device_actions=self.device_actions,
        )
        devices = USBScreen(
            container,
            self.usb_actions,
            device_actions=self.device_actions,
            microcontrol_actions=self.microcontrol_actions,
            open_device_files=self._open_device_files,
            open_microcontrol=self._open_microcontrol,
            request_refresh=self._request_action_refresh,
        )
        microcontrol = MicrocontrolScreen(
            container,
            self.microcontrol_actions,
            open_files=self._open_device_files,
            open_device=self._open_device,
            request_refresh=self._request_action_refresh,
        )
        self._screens = {
            ScreenId.HOME: home,
            ScreenId.FILES: files,
            ScreenId.PYTHON: python,
            ScreenId.NETWORK: network,
            ScreenId.TOOLS: ToolsScreen(container, self.tools_actions, request_refresh=self._request_action_refresh,
                                        open_pico=lambda: self._select_screen(ScreenId.MICROCONTROL)),
            ScreenId.MICROCONTROL: microcontrol,
            ScreenId.USB: devices,
            ScreenId.SETTINGS: settings,
            ScreenId.MORE: MoreScreen(container, self._select_screen),
        }
        for screen in self._screens.values():
            screen.grid(row=0, column=0, sticky="nsew")

        dock_outer = ttk.Frame(
            shell, style="Root.TFrame", padding=(DOCK_SIDE_MARGIN, 8, DOCK_SIDE_MARGIN, 12)
        )
        self._dock_outer = dock_outer
        dock_outer.grid(row=2, column=0, sticky="nsew")
        dock = ttk.Frame(dock_outer, style="Surface.TFrame", padding=(7, 5))
        dock.pack(fill="both", expand=True)
        self._nav_buttons: dict[ScreenId, ttk.Button] = {}
        for index, item in enumerate(NAVIGATION_ITEMS):
            dock.columnconfigure(index, weight=1, uniform="dock")
            button = ttk.Button(
                dock,
                text=f"{item.marker}\n{item.label}",
                style="Dock.TButton",
                command=lambda screen=item.screen: self._select_screen(screen),
            )
            button.grid(
                row=0, column=index, sticky="nsew",
                padx=(0 if index == 0 else DOCK_GAP // 2, 0 if index == len(NAVIGATION_ITEMS) - 1 else DOCK_GAP // 2),
            )
            self._nav_buttons[item.screen] = button
            if item.screen is ScreenId.TOOLS:
                button._osyn_sound_profile = TOOLS_TOUCH
        self.virtual_keyboard = VirtualKeyboardController(
            self.root,
            shell,
            placement=self._place_virtual_keyboard,
        )

    def _place_virtual_keyboard(
        self,
        panel: VirtualKeyboardPanel,
        visible: bool,
        height: int,
    ) -> None:
        if visible:
            self._header.grid_remove()
            self._dock_outer.grid_remove()
            self._shell.rowconfigure(0, minsize=0)
            self._shell.rowconfigure(2, minsize=height)
            panel.grid(row=2, column=0, sticky="nsew")
        else:
            panel.grid_remove()
            self._shell.rowconfigure(0, minsize=HEADER_HEIGHT)
            self._shell.rowconfigure(2, minsize=DOCK_HEIGHT)
            self._header.grid()
            self._dock_outer.grid()

    def _select_screen(self, screen: ScreenId | str) -> None:
        if hasattr(self, "virtual_keyboard"):
            self.virtual_keyboard.hide()
        selected = ScreenId(screen)
        self.navigation.select(selected)
        self._title_label.configure(text=SCREEN_TITLES[selected])
        self._system_state_label.configure(text=SCREEN_DESCRIPTIONS[selected])
        for identifier, panel in self._screens.items():
            if identifier is selected:
                panel.grid()
                panel.tkraise()
            else:
                panel.grid_remove()
        for identifier, button in self._nav_buttons.items():
            secondary = selected in {
                ScreenId.USB,
                ScreenId.MICROCONTROL,
                ScreenId.SETTINGS,
            }
            button.configure(
                style=(
                    "Active.Dock.TButton"
                    if identifier is selected or (identifier is ScreenId.MORE and secondary)
                    else "Dock.TButton"
                )
            )
        if self._last_snapshot is not None:
            self._screens[selected].render(self._last_snapshot)

    def _open_network(self, section: str = "wifi") -> None:
        network = self._screens[ScreenId.NETWORK]
        if isinstance(network, NetworkScreen):
            network.select_section(section)
        self._select_screen(ScreenId.NETWORK)

    def _open_files(self, path: str) -> None:
        files = self._screens[ScreenId.FILES]
        if isinstance(files, FilesScreen):
            files.navigate(path)
        self._select_screen(ScreenId.FILES)

    def _open_device_files(self, identifier: str) -> None:
        files = self._screens[ScreenId.FILES]
        if isinstance(files, FilesScreen):
            files.open_device(identifier)
        self._select_screen(ScreenId.FILES)
        self._request_action_refresh()

    def _open_microcontrol(self, identifier: str) -> None:
        screen = self._screens[ScreenId.MICROCONTROL]
        if isinstance(screen, MicrocontrolScreen):
            screen.select_device(identifier)
        self._select_screen(ScreenId.MICROCONTROL)

    def _open_device(self, identifier: str) -> None:
        screen = self._screens[ScreenId.USB]
        if isinstance(screen, USBScreen):
            screen.open_device(identifier)
        self._select_screen(ScreenId.USB)
        self._request_action_refresh()

    def _request_action_refresh(self) -> bool:
        return self.controller.request_refresh(rerun=True)

    def _open_python(self, path: str) -> None:
        python = self._screens[ScreenId.PYTHON]
        if isinstance(python, PythonScreen) and python.open_path(path):
            self._select_screen(ScreenId.PYTHON)

    def _persist_appearance(self, settings: UISettings) -> UISettings:
        applied = self.settings_store.save(settings)
        previous = self.settings
        self.settings = applied
        if self.feedback is not None:
            self.feedback.set_enabled(applied.ui_sounds)
        if applied.theme != previous.theme:
            configure_osyn_theme(self.root, applied.theme)
            apply_native_widget_theme(self.root, applied.theme)
        home = self._screens[ScreenId.HOME]
        if isinstance(home, HomeScreen) and (applied.theme, applied.wallpaper) != (previous.theme, previous.wallpaper):
            home.set_appearance(applied)
        if applied.theme != previous.theme:
            palette = theme_palette(applied.theme)
            self._recolor_canvases(self.root, palette.background)
        self._tick_clock(schedule=False)
        return applied

    def _recolor_canvases(self, parent: tk.Misc, background: str) -> None:
        for child in parent.winfo_children():
            if isinstance(child, tk.Canvas) and not isinstance(child.master, HomeScreen):
                child.configure(background=background)
            self._recolor_canvases(child, background)

    def _tick_clock(self, *, schedule: bool = True) -> None:
        now = datetime.now().astimezone()
        if self.settings.clock_24h:
            time_format = "%H:%M:%S" if self.settings.show_seconds else "%H:%M"
        else:
            time_format = "%I:%M:%S %p" if self.settings.show_seconds else "%I:%M %p"
        self._date_label.configure(text=now.strftime("%a %d %b").upper())
        self._time_label.configure(text=now.strftime(time_format).lstrip("0"))
        if schedule:
            try:
                self._clock_handle = self.root.after(1_000, self._tick_clock)
            except tk.TclError:
                self._clock_handle = None

    def _poll_refresh(self) -> None:
        self._drain_device_events()
        self._toast_overlay.update()
        result = self.controller.poll()
        if result is not None:
            if result.succeeded and result.snapshot is not None:
                self._render(result.snapshot)
                self._system_state_label.configure(
                    text=SCREEN_DESCRIPTIONS[self.navigation.current]
                )
            else:
                self._system_state_label.configure(text="État indisponible · nouvelle tentative automatique")
            active_action = (
                result.snapshot is not None
                and any(
                    job.state in {"RUNNING", "QUEUED"}
                    and job.name.startswith(("network.", "usb.", "device.", "microcontrol."))
                    for job in result.snapshot.jobs
                )
            )
            interval = 0.25 if self.controller.cache_only else 0.3 if active_action else self.refresh_ms / 1000
            self._next_refresh = time.monotonic() + interval
        if time.monotonic() >= self._next_refresh:
            requested = self.controller.request_refresh()
            if requested or self.controller.cache_only:
                self._next_refresh = time.monotonic() + (0.25 if self.controller.cache_only else self.refresh_ms / 1000)
        try:
            self._poll_handle = self.root.after(80, self._poll_refresh)
        except tk.TclError:
            self._poll_handle = None

    def _render(self, snapshot: UISnapshot) -> None:
        previous = self._last_snapshot
        changes = diff_snapshots(previous, snapshot)
        self._last_snapshot = snapshot
        if changes.has_any("battery"):
            self._battery_label.configure(text=snapshot.battery.display)
        relevant = {
            ScreenId.HOME: ("dashboard", "network", "devices", "simulation_enabled"),
            ScreenId.FILES: ("device_files", "jobs"),
            ScreenId.PYTHON: (),
            ScreenId.NETWORK: ("network", "jobs"),
            ScreenId.TOOLS: ("tools",),
            ScreenId.MICROCONTROL: ("microcontrol", "jobs", "device_files"),
            ScreenId.USB: ("devices", "usb", "jobs"),
            ScreenId.SETTINGS: ("microcontrol",),
            ScreenId.MORE: (),
        }
        fields = relevant[self.navigation.current]
        if previous is None or (fields and changes.has_any(*fields)):
            self._screens[self.navigation.current].render(snapshot)

    def _drain_device_events(self) -> None:
        if self._event_subscription is None:
            return
        changed = False
        for _index in range(16):
            try:
                event = self._event_subscription.get(timeout=0)
            except queue.Empty:
                break
            self._toast_queue.push_runtime_event(event)
            changed = True
            if self.controller.event_handler is not None:
                self.controller.event_handler(event)
        if changed:
            self.controller.request_refresh(rerun=True)

    def layout_report(self) -> dict[str, Any]:
        self.root.update_idletasks()
        report = shell_layout(self.root.winfo_width(), self.root.winfo_height())
        return {
            "window": {"width": report.width, "height": report.height},
            "minimum": {"width": MIN_WINDOW_WIDTH, "height": MIN_WINDOW_HEIGHT},
            "target": {"width": WINDOW_WIDTH, "height": WINDOW_HEIGHT},
            "header_height": report.header_height,
            "content_height": report.content_height,
            "dock_height": report.dock_height,
            "dock_item_width": report.dock_item_width,
            "touch_friendly": report.touch_friendly,
            "screen": self.navigation.current.value,
            "loaded": self._last_snapshot is not None,
            "virtual_keyboard": self.virtual_keyboard.visible,
            "dock": tuple(item.label for item in NAVIGATION_ITEMS),
            "screens": tuple(screen.value for screen in self._screens),
        }

    def run(self) -> None:
        try:
            self.root.mainloop()
        finally:
            files = self._screens.get(ScreenId.FILES)
            if isinstance(files, FilesScreen):
                files.close()
            python = self._screens.get(ScreenId.PYTHON)
            if isinstance(python, PythonScreen):
                python.close()
            self.virtual_keyboard.close()
            self._toast_overlay.close()
            if self._event_subscription is not None:
                self._event_subscription.close()

    def _close_window(self) -> None:
        python = self._screens.get(ScreenId.PYTHON)
        if isinstance(python, PythonScreen) and not python.confirm_close():
            return
        for handle in (self._poll_handle, self._clock_handle):
            if handle is not None:
                self.root.after_cancel(handle)
        self._poll_handle = self._clock_handle = None
        if self._feedback_bindings is not None:
            self._feedback_bindings.close()
            self._feedback_bindings = None
        if self._keyboard_feedback is not None:
            self._keyboard_feedback.close()
            self._keyboard_feedback = None
        if self.feedback is not None:
            self.feedback.close()
        files = self._screens.get(ScreenId.FILES)
        if isinstance(files, FilesScreen):
            files.close()
        if isinstance(python, PythonScreen):
            python.close()
        self.virtual_keyboard.close()
        self._toast_overlay.close()
        if self._event_subscription is not None:
            self._event_subscription.close()
        # Release Tcl image handles on Tk's thread, before Python worker cleanup.
        self.root._osyn_rounded_images = []
        home = self._screens.get(ScreenId.HOME)
        if isinstance(home, HomeScreen):
            home._wallpaper_image = None
        self.root.destroy()


def _default_file_explorer() -> FileExplorer:
    try:
        return FileExplorer()
    except FileExplorerError:
        return FileExplorer(Path.cwd())
