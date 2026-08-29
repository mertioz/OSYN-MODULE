from __future__ import annotations

import math
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Callable

from app.filesystem.explorer import DirectoryView, FileEntryView, FileExplorer
from app.ui.components import Card, EmptyState, ScrollableFrame, StatusBadge, clear_children
from app.ui.design import THEME_PALETTES, ThemePalette, theme_palette
from app.ui.preferences import BUILTIN_WALLPAPERS, UISettings
from app.ui.viewmodels import UISnapshot


class HomeScreen(ttk.Frame):
    def __init__(self, parent, settings: UISettings) -> None:
        super().__init__(parent, style="Root.TFrame")
        self.settings = settings
        self._snapshot: UISnapshot | None = None
        self._wallpaper_image: tk.PhotoImage | None = None
        self._wallpaper_key = ""
        self._failed_wallpaper_key = ""
        self.wallpaper_error: str | None = None
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._redraw)

    def set_appearance(self, settings: UISettings) -> None:
        if settings.wallpaper != self.settings.wallpaper:
            self._wallpaper_image = None
            self._wallpaper_key = ""
            self._failed_wallpaper_key = ""
        self.settings = settings
        self._redraw()

    def render(self, snapshot: UISnapshot) -> None:
        self._snapshot = snapshot
        self._redraw()

    def _redraw(self, _event=None) -> None:
        width = max(1, self.canvas.winfo_width())
        height = max(1, self.canvas.winfo_height())
        palette = theme_palette(self.settings.theme)
        self.canvas.delete("all")
        self.canvas.configure(background=palette.background)
        self.wallpaper_error = None
        if self.settings.wallpaper == "grid":
            self._draw_grid(width, height, palette)
        elif self.settings.wallpaper == "horizon":
            self._draw_horizon(width, height, palette)
        elif self.settings.wallpaper not in BUILTIN_WALLPAPERS:
            self._draw_image_wallpaper(width, height, palette)

        snapshot = self._snapshot
        device_name = snapshot.device_name if snapshot is not None else "OSYN"
        runtime = snapshot.dashboard.runtime_status if snapshot is not None else "UNKNOWN"
        network = snapshot.network.status if snapshot is not None else "UNAVAILABLE"
        simulation = snapshot.simulation_enabled if snapshot is not None else False

        self.canvas.create_rectangle(44, 55, 50, 265, fill=palette.accent, outline="")
        self.canvas.create_text(
            72, 62, text="OSYN APPLIANCE", anchor="nw", fill=palette.accent,
            font=("TkDefaultFont", 10, "bold"),
        )
        self.canvas.create_text(
            68, 91, text="OSYN", anchor="nw", fill=palette.text,
            font=("TkDefaultFont", 42, "bold"),
        )
        self.canvas.create_text(
            72, 157, text="Bienvenue dans votre espace système.", anchor="nw",
            fill=palette.text_soft, font=("TkDefaultFont", 17),
        )
        self.canvas.create_text(
            72, 199,
            text=f"{device_name} · prêt pour les opérations locales",
            anchor="nw", fill=palette.muted, font=("TkDefaultFont", 10),
        )
        status_text = f"CORE  {runtime}     NETWORK  {network}"
        self.canvas.create_text(
            72, 242, text=status_text, anchor="nw", fill=palette.muted,
            font=("TkDefaultFont", 9, "bold"),
        )
        if simulation:
            self.canvas.create_text(
                72, 282, text="SIMULATION · AUCUN MATÉRIEL", anchor="nw",
                fill="#B29AFF", font=("TkDefaultFont", 9, "bold"),
            )

        self.canvas.create_text(
            width - 54, height - 30,
            text="FILES  ·  NETWORK  ·  SYSTEM",
            anchor="se", fill=palette.muted, font=("TkDefaultFont", 8, "bold"),
        )

    def _draw_grid(self, width: int, height: int, palette: ThemePalette) -> None:
        spacing = 54
        for x in range(width // 2, width + height, spacing):
            self.canvas.create_line(x, 0, x - height, height, fill=palette.border)
        for y in range(18, height, spacing):
            self.canvas.create_line(width // 2, y, width, y, fill=palette.border)

    def _draw_horizon(self, width: int, height: int, palette: ThemePalette) -> None:
        center_x = int(width * 0.77)
        center_y = int(height * 0.52)
        for radius in (72, 118, 168, 224):
            self.canvas.create_oval(
                center_x - radius, center_y - radius,
                center_x + radius, center_y + radius,
                outline=palette.border, width=1,
            )
        self.canvas.create_line(
            width // 2, center_y, width, center_y, fill=palette.accent_dark, width=2
        )

    def _draw_image_wallpaper(
        self, width: int, height: int, palette: ThemePalette
    ) -> None:
        path = self.settings.wallpaper
        if self._failed_wallpaper_key == path:
            self.wallpaper_error = "Image indisponible · fond Horizon utilisé"
            self._draw_horizon(width, height, palette)
            return
        try:
            if self._wallpaper_image is None or self._wallpaper_key != path:
                source = tk.PhotoImage(file=path)
                factor = max(1, math.ceil(max(source.width() / width, source.height() / height)))
                self._wallpaper_image = source.subsample(factor, factor) if factor > 1 else source
                self._wallpaper_key = path
                self._failed_wallpaper_key = ""
            self.canvas.create_image(
                width // 2, height // 2, image=self._wallpaper_image, anchor="center"
            )
            self.canvas.create_rectangle(
                30, 38, min(width - 30, 620), min(height - 35, 325),
                fill=palette.background, outline=palette.border,
            )
        except (tk.TclError, OSError) as exc:
            self._wallpaper_image = None
            self._wallpaper_key = ""
            self._failed_wallpaper_key = path
            self.wallpaper_error = f"Image indisponible : {exc}"
            self._draw_horizon(width, height, palette)


class FilesScreen(ttk.Frame):
    def __init__(self, parent, explorer: FileExplorer) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(22, 8, 22, 12))
        self.explorer = explorer
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        controls = ttk.Frame(self, style="Root.TFrame")
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        controls.columnconfigure(2, weight=1)
        self._back = ttk.Button(controls, text="← Back", style="Touch.TButton", command=self._go_back)
        self._back.grid(row=0, column=0, padx=(0, 7))
        self._up = ttk.Button(controls, text="↑ Up", style="Touch.TButton", command=self._go_up)
        self._up.grid(row=0, column=1, padx=(0, 12))
        self._path = ttk.Label(controls, style="ScreenMeta.TLabel", anchor="w")
        self._path.grid(row=0, column=2, sticky="ew")
        self._message = ttk.Label(self, style="ScreenMeta.TLabel")
        self._message.grid(row=1, column=0, sticky="ew", pady=(0, 5))
        self._scroll = ScrollableFrame(self)
        self._scroll.grid(row=2, column=0, sticky="nsew")
        self._show(self.explorer.view())

    def render(self, _snapshot: UISnapshot) -> None:
        return

    def _go_back(self) -> None:
        self._show(self.explorer.back())

    def _go_up(self) -> None:
        self._show(self.explorer.up())

    def _open(self, entry: FileEntryView) -> None:
        if entry.is_directory:
            self._show(self.explorer.open_directory(entry.path))
            return
        permissions = "lecture" if entry.readable else "lecture refusée"
        if entry.writable:
            permissions += " · écriture"
        self._message.configure(
            text=f"{entry.name} · {_kind_label(entry.kind)} · {_format_size(entry.size_bytes)} · "
            f"{entry.modified_at} · {permissions}"
        )

    def _show(self, view: DirectoryView) -> None:
        self._path.configure(text=view.relative_path)
        self._back.state(("!disabled",) if view.can_go_back else ("disabled",))
        self._up.state(("!disabled",) if view.can_go_up else ("disabled",))
        if view.error:
            self._message.configure(text=f"Indisponible · {view.error}")
        elif view.truncated:
            self._message.configure(text=f"Affichage limité aux {len(view.entries)} premiers éléments")
        else:
            self._message.configure(text=f"{len(view.entries)} élément(s) · navigation locale uniquement")
        clear_children(self._scroll.content)
        if not view.entries:
            EmptyState(
                self._scroll.content, "Dossier vide", "Aucun élément accessible dans ce dossier."
            ).pack(fill="x")
        for entry in view.entries:
            marker = "DIR" if entry.is_directory else "FILE" if entry.kind == "file" else "LINK"
            detail = f"{_kind_label(entry.kind)} · {_format_size(entry.size_bytes)} · {entry.modified_at}"
            ttk.Button(
                self._scroll.content,
                text=f"{marker:<4}   {entry.name}\n         {detail}",
                style="FileRow.TButton",
                command=lambda selected=entry: self._open(selected),
            ).pack(fill="x", pady=(0, 6))
        self._scroll.refresh_input_bindings()


class PlaceholderScreen(ttk.Frame):
    def __init__(self, parent, *, eyebrow: str, title: str, message: str) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(38, 30))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        card = Card(self, padding=(34, 28))
        card.grid(row=0, column=0, sticky="nsew")
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=eyebrow, style="CardMeta.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(card, text=title, style="CardTitle.TLabel", font=("TkDefaultFont", 23, "bold")).grid(
            row=1, column=0, sticky="w", pady=(12, 10)
        )
        ttk.Label(card, text=message, style="Body.TLabel", wraplength=720, justify="left").grid(
            row=2, column=0, sticky="w"
        )

    def render(self, _snapshot: UISnapshot) -> None:
        return


class WirelessScreen(ttk.Frame):
    def __init__(self, parent, on_open_network: Callable[[str], None]) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(26, 18))
        self.on_open_network = on_open_network
        self.columnconfigure((0, 1), weight=1, uniform="wireless")
        self.rowconfigure(0, weight=1)
        self._wifi_status = self._status_card(
            0, "WI-FI", "NetworkManager", lambda: self.on_open_network("wifi")
        )
        self._bluetooth_status = self._status_card(
            1, "BLUETOOTH", "BlueZ", lambda: self.on_open_network("bluetooth")
        )

    def _status_card(
        self, column: int, title: str, backend: str, command: Callable[[], None]
    ) -> StatusBadge:
        card = Card(self, padding=(24, 22))
        card.grid(row=0, column=column, sticky="nsew", padx=(0, 7) if column == 0 else (7, 0))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=title, style="CardMeta.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(card, text=backend, style="CardTitle.TLabel", font=("TkDefaultFont", 19, "bold")).grid(
            row=1, column=0, sticky="w", pady=(13, 7)
        )
        badge = StatusBadge(card)
        badge.grid(row=2, column=0, sticky="w")
        ttk.Label(
            card, text="Piloté par le Centre réseau OSYN existant.",
            style="Body.TLabel", wraplength=330,
        ).grid(row=3, column=0, sticky="w", pady=(18, 12))
        ttk.Button(card, text="Open Network Center", style="Accent.TButton", command=command).grid(
            row=4, column=0, sticky="w"
        )
        return badge

    def render(self, snapshot: UISnapshot) -> None:
        wifi_status = "AVAILABLE" if snapshot.network.wifi_available else "UNAVAILABLE"
        bluetooth_status = "AVAILABLE" if snapshot.network.bluetooth.available else "UNAVAILABLE"
        self._wifi_status.set_status(wifi_status)
        self._bluetooth_status.set_status(bluetooth_status)


class SettingsScreen(ttk.Frame):
    def __init__(
        self,
        parent,
        settings: UISettings,
        on_change: Callable[[UISettings], UISettings],
        on_open_network: Callable[[str], None],
    ) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(22, 8, 22, 12))
        self.settings = settings
        self.on_change = on_change
        self.on_open_network = on_open_network
        self.columnconfigure((0, 1), weight=1, uniform="settings")
        self.rowconfigure(0, weight=1)
        self._theme_buttons: dict[str, ttk.Button] = {}
        self._wallpaper_buttons: dict[str, ttk.Button] = {}
        self._clock_buttons: dict[str, ttk.Button] = {}
        self._build_appearance()
        self._build_system()
        self._message = ttk.Label(self, text="", style="ScreenMeta.TLabel")
        self._message.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self._sync_buttons()

    def render(self, _snapshot: UISnapshot) -> None:
        return

    def _build_appearance(self) -> None:
        card = Card(self, padding=(20, 16))
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        card.columnconfigure((0, 1, 2), weight=1, uniform="appearance")
        ttk.Label(card, text="APPEARANCE", style="CardMeta.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(card, text="Theme", style="CardTitle.TLabel").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(10, 7)
        )
        for index, (identifier, palette) in enumerate(THEME_PALETTES.items()):
            button = ttk.Button(
                card, text=palette.label, style="Touch.TButton",
                command=lambda value=identifier: self._commit(replace(self.settings, theme=value)),
            )
            button.grid(row=2, column=index, sticky="ew", padx=(0 if index == 0 else 4, 0))
            self._theme_buttons[identifier] = button
        ttk.Label(card, text="Background", style="CardTitle.TLabel").grid(
            row=3, column=0, columnspan=3, sticky="w", pady=(17, 7)
        )
        labels = {"none": "Clean", "horizon": "Horizon", "grid": "Grid"}
        for index, identifier in enumerate(BUILTIN_WALLPAPERS):
            button = ttk.Button(
                card, text=labels[identifier], style="Touch.TButton",
                command=lambda value=identifier: self._commit(replace(self.settings, wallpaper=value)),
            )
            button.grid(row=4, column=index, sticky="ew", padx=(0 if index == 0 else 4, 0))
            self._wallpaper_buttons[identifier] = button
        ttk.Button(
            card, text="Local image…", style="Touch.TButton", command=self._choose_wallpaper
        ).grid(row=5, column=0, columnspan=3, sticky="ew", pady=(9, 0))
        ttk.Label(
            card, text="PNG, GIF, PGM or PPM · loaded by Tk without image libraries",
            style="Muted.TLabel", wraplength=390,
        ).grid(row=6, column=0, columnspan=3, sticky="w", pady=(8, 0))

    def _build_system(self) -> None:
        card = Card(self, padding=(20, 16))
        card.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        card.columnconfigure((0, 1), weight=1, uniform="system-settings")
        ttk.Label(card, text="SYSTEM", style="CardMeta.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        ttk.Label(card, text="Clock", style="CardTitle.TLabel").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(10, 7)
        )
        for index, (key, label) in enumerate((("24h", "24 hour"), ("12h", "12 hour"))):
            button = ttk.Button(
                card, text=label, style="Touch.TButton",
                command=lambda value=key: self._set_clock_format(value),
            )
            button.grid(row=2, column=index, sticky="ew", padx=(0 if index == 0 else 4, 0))
            self._clock_buttons[key] = button
        for index, (key, label) in enumerate((("seconds", "Show seconds"), ("minutes", "Minutes only"))):
            button = ttk.Button(
                card, text=label, style="Touch.TButton",
                command=lambda value=key: self._set_seconds(value),
            )
            button.grid(row=3, column=index, sticky="ew", padx=(0 if index == 0 else 4, 0), pady=(7, 0))
            self._clock_buttons[key] = button
        ttk.Separator(card, style="OSYN.TSeparator").grid(
            row=4, column=0, columnspan=2, sticky="ew", pady=18
        )
        ttk.Label(card, text="Connectivity", style="CardTitle.TLabel").grid(
            row=5, column=0, columnspan=2, sticky="w"
        )
        ttk.Label(
            card, text="Wi-Fi configuration stays in the validated Network Center.",
            style="Body.TLabel", wraplength=380,
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(7, 10))
        ttk.Button(
            card, text="Open Wi-Fi Settings", style="Accent.TButton",
            command=lambda: self.on_open_network("wifi"),
        ).grid(row=7, column=0, columnspan=2, sticky="ew")

    def _set_clock_format(self, value: str) -> None:
        self._commit(replace(self.settings, clock_24h=value == "24h"))

    def _set_seconds(self, value: str) -> None:
        self._commit(replace(self.settings, show_seconds=value == "seconds"))

    def _choose_wallpaper(self) -> None:
        selected = filedialog.askopenfilename(
            title="Choose OSYN background",
            initialdir=str(Path.home()),
            filetypes=(("Tk images", "*.png *.gif *.pgm *.ppm"), ("All files", "*.*")),
        )
        if selected:
            self._commit(replace(self.settings, wallpaper=selected))

    def _commit(self, settings: UISettings) -> None:
        try:
            self.settings = self.on_change(settings)
            self._message.configure(text="Appearance saved for the OSYN user")
        except OSError as exc:
            self._message.configure(text=f"Settings unavailable · {exc}")
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        for identifier, button in self._theme_buttons.items():
            button.configure(style="Active.Touch.TButton" if identifier == self.settings.theme else "Touch.TButton")
        for identifier, button in self._wallpaper_buttons.items():
            button.configure(style="Active.Touch.TButton" if identifier == self.settings.wallpaper else "Touch.TButton")
        selections = {
            "24h": self.settings.clock_24h,
            "12h": not self.settings.clock_24h,
            "seconds": self.settings.show_seconds,
            "minutes": not self.settings.show_seconds,
        }
        for identifier, button in self._clock_buttons.items():
            button.configure(style="Active.Touch.TButton" if selections[identifier] else "Touch.TButton")


def _format_size(value: int | None) -> str:
    if value is None:
        return "—"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return "—"


def _kind_label(kind: str) -> str:
    return {
        "directory": "Folder",
        "file": "File",
        "link": "Link",
        "unavailable": "Unavailable",
    }.get(kind, "Item")
