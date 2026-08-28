from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk
from typing import Any

from app.network.controller import NetworkActionController
from app.ui.components import StatusBadge
from app.ui.controller import RefreshController
from app.ui.design import (
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_WIDTH,
    WINDOW_HEIGHT,
    WINDOW_WIDTH,
)
from app.ui.navigation import NAVIGATION_ITEMS, NavigationState, ScreenId
from app.ui.network_screen import NetworkScreen
from app.ui.screens import (
    DashboardScreen,
    EventsScreen,
    JobsScreen,
    ModulesScreen,
    SystemScreen,
)
from app.ui.theme import configure_osyn_theme
from app.ui.viewmodels import UISnapshot


SCREEN_TITLES = {
    ScreenId.DASHBOARD: "Dashboard",
    ScreenId.MODULES: "Modules",
    ScreenId.NETWORK: "Centre réseau",
    ScreenId.JOBS: "Jobs",
    ScreenId.EVENTS: "Événements",
    ScreenId.SYSTEM: "Système",
}


class OSYNWindow:
    def __init__(
        self,
        controller: RefreshController,
        *,
        refresh_ms: int = 2_000,
        fullscreen: bool = False,
        hide_cursor: bool = False,
        network_actions: NetworkActionController | None = None,
        auto_close_ms: int | None = None,
    ) -> None:
        if not 500 <= refresh_ms <= 60_000:
            raise ValueError("refresh_ms doit etre compris entre 500 et 60000")
        self.controller = controller
        self.network_actions = network_actions
        self.refresh_ms = refresh_ms
        self.root = tk.Tk()
        self.root.title("OSYN · Control Surface")
        self.root.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}+0+0")
        self.root.minsize(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT)
        if hide_cursor:
            self.root.configure(cursor="none")
        if fullscreen:
            self.root.attributes("-fullscreen", True)
            if not hide_cursor:
                self.root.bind(
                    "<Escape>",
                    lambda _event: self.root.attributes("-fullscreen", False),
                )
        configure_osyn_theme(self.root)
        self.navigation = NavigationState()
        self._next_refresh = time.monotonic()
        self._poll_handle: str | None = None
        self._last_snapshot: UISnapshot | None = None
        self._build_layout()
        self._select_screen(ScreenId.DASHBOARD)
        self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)
        self.controller.request_refresh()
        self._poll_handle = self.root.after(80, self._poll_refresh)
        if auto_close_ms is not None:
            self.root.after(auto_close_ms, self.root.destroy)

    def _build_layout(self) -> None:
        shell = ttk.Frame(self.root, style="Root.TFrame")
        shell.pack(fill="both", expand=True)
        shell.rowconfigure(0, weight=1)
        shell.columnconfigure(0, minsize=180)
        shell.columnconfigure(1, weight=1)

        sidebar = ttk.Frame(
            shell,
            style="Sidebar.TFrame",
            padding=(10, 18, 10, 14),
            width=180,
        )
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.columnconfigure(0, weight=1)
        sidebar.rowconfigure(2, weight=1)
        brand = ttk.Frame(sidebar, style="Sidebar.TFrame")
        brand.grid(row=0, column=0, sticky="ew", padx=7, pady=(0, 24))
        ttk.Label(brand, text="OSYN", style="Brand.TLabel").pack(anchor="w")
        ttk.Label(
            brand,
            text="CONTROL SURFACE",
            style="BrandMeta.TLabel",
        ).pack(anchor="w", pady=(1, 0))

        nav = ttk.Frame(sidebar, style="Sidebar.TFrame")
        nav.grid(row=1, column=0, sticky="new")
        self._nav_buttons: dict[ScreenId, ttk.Button] = {}
        for item in NAVIGATION_ITEMS:
            button = ttk.Button(
                nav,
                text=f"{item.marker}   {item.label}",
                style="Nav.TButton",
                command=lambda screen=item.screen: self._select_screen(screen),
            )
            button.pack(fill="x", pady=3)
            self._nav_buttons[item.screen] = button

        footer = ttk.Frame(sidebar, style="Sidebar.TFrame")
        footer.grid(row=3, column=0, sticky="sew", padx=7)
        self._device_label = ttk.Label(
            footer, text="OSYN", style="SidebarMeta.TLabel"
        )
        self._device_label.pack(anchor="w")
        self._connection_label = ttk.Label(
            footer,
            text="●  Initialisation",
            style="SidebarMeta.TLabel",
        )
        self._connection_label.pack(anchor="w", pady=(5, 0))

        main = ttk.Frame(shell, style="Root.TFrame")
        main.grid(row=0, column=1, sticky="nsew")
        main.rowconfigure(1, weight=1)
        main.columnconfigure(0, weight=1)

        topbar = ttk.Frame(main, style="Topbar.TFrame", padding=(18, 14, 18, 6))
        topbar.grid(row=0, column=0, sticky="ew")
        topbar.columnconfigure(0, weight=1)
        self._title_label = ttk.Label(
            topbar, text="Dashboard", style="ScreenTitle.TLabel"
        )
        self._title_label.grid(row=0, column=0, sticky="w")
        self._refresh_label = ttk.Label(
            topbar,
            text="Chargement…",
            style="ScreenMeta.TLabel",
        )
        self._refresh_label.grid(row=0, column=1, sticky="e", padx=(10, 10))
        self._simulation_badge = StatusBadge(
            topbar, "SIMULATION", "SIM · AUCUN MATÉRIEL"
        )
        self._simulation_badge.grid(row=0, column=2, sticky="e")
        self._simulation_badge.grid_remove()

        container = ttk.Frame(main, style="Root.TFrame")
        container.grid(row=1, column=0, sticky="nsew")
        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)
        self._screens = {
            ScreenId.DASHBOARD: DashboardScreen(container),
            ScreenId.MODULES: ModulesScreen(container),
            ScreenId.NETWORK: NetworkScreen(container, self.network_actions),
            ScreenId.JOBS: JobsScreen(container),
            ScreenId.EVENTS: EventsScreen(container),
            ScreenId.SYSTEM: SystemScreen(container),
        }
        for screen in self._screens.values():
            screen.grid(row=0, column=0, sticky="nsew")

    def _select_screen(self, screen: ScreenId) -> None:
        self.navigation.select(screen)
        self._title_label.configure(text=SCREEN_TITLES[screen])
        for identifier, button in self._nav_buttons.items():
            if identifier is screen:
                self._screens[identifier].grid()
            else:
                self._screens[identifier].grid_remove()
            button.configure(
                style="Active.Nav.TButton" if identifier is screen else "Nav.TButton"
            )
        if self._last_snapshot is not None:
            self._screens[screen].render(self._last_snapshot)

    def _poll_refresh(self) -> None:
        result = self.controller.poll()
        if result is not None:
            if result.succeeded and result.snapshot is not None:
                self._render(result.snapshot)
                self._connection_label.configure(text="●  Runtime connecté")
                self._refresh_label.configure(
                    text=f"Actualisé {result.snapshot.generated_at} · {result.duration_ms} ms"
                )
            else:
                self._connection_label.configure(text="●  Données indisponibles")
                self._refresh_label.configure(text=result.error or "Erreur de rafraîchissement")
            self._next_refresh = time.monotonic() + self.refresh_ms / 1000
        if time.monotonic() >= self._next_refresh:
            if self.controller.request_refresh():
                self._next_refresh = time.monotonic() + self.refresh_ms / 1000
        try:
            self._poll_handle = self.root.after(80, self._poll_refresh)
        except tk.TclError:
            self._poll_handle = None

    def _render(self, snapshot: UISnapshot) -> None:
        self._last_snapshot = snapshot
        self._device_label.configure(text=snapshot.device_name)
        self._screens[self.navigation.current].render(snapshot)
        if snapshot.simulation_enabled:
            self._simulation_badge.grid()
        else:
            self._simulation_badge.grid_remove()

    def layout_report(self) -> dict[str, Any]:
        self.root.update_idletasks()
        return {
            "window": {
                "width": self.root.winfo_width(),
                "height": self.root.winfo_height(),
            },
            "minimum": {
                "width": MIN_WINDOW_WIDTH,
                "height": MIN_WINDOW_HEIGHT,
            },
            "target": {"width": WINDOW_WIDTH, "height": WINDOW_HEIGHT},
            "screen": self.navigation.current.value,
            "loaded": self._last_snapshot is not None,
            "screens": tuple(screen.value for screen in self._screens),
        }

    def run(self) -> None:
        self.root.mainloop()
