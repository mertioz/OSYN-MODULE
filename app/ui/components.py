from __future__ import annotations

from app.ui.scrolling import bind_scroll

import tkinter as tk
from tkinter import ttk
from collections.abc import Sequence

from app.ui.design import BACKGROUND, status_visual
from app.ui.viewmodels import DetailRowView, MetricView


class Card(ttk.Frame):
    def __init__(self, parent, *, padding: int | tuple[int, ...] = 16, **kwargs):
        super().__init__(parent, style="Card.TFrame", padding=padding, **kwargs)


class SectionHeader(ttk.Frame):
    def __init__(self, parent, title: str, subtitle: str = "") -> None:
        super().__init__(parent, style="Root.TFrame")
        self.columnconfigure(0, weight=1)
        ttk.Label(self, text=title, style="SectionTitle.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        if subtitle:
            ttk.Label(self, text=subtitle, style="SectionMeta.TLabel").grid(
                row=1, column=0, sticky="w", pady=(3, 0)
            )


class StatusBadge(ttk.Label):
    def __init__(
        self,
        parent,
        status: str = "UNKNOWN",
        label: str | None = None,
        **kwargs,
    ) -> None:
        super().__init__(parent, **kwargs)
        self.set_status(status, label)

    def set_status(self, status: str, label: str | None = None) -> None:
        visual = status_visual(status)
        self.configure(
            text=label or visual.label,
            style=f"Badge.{visual.key}.TLabel",
        )


class MetricTile(Card):
    def __init__(self, parent) -> None:
        super().__init__(parent, padding=(15, 13))
        self.columnconfigure(0, weight=1)
        self._label = ttk.Label(self, style="MetricLabel.TLabel")
        self._label.grid(row=0, column=0, sticky="w")
        self._value = ttk.Label(self, style="MetricValue.TLabel")
        self._value.grid(row=1, column=0, sticky="w", pady=(6, 2))
        self._detail = ttk.Label(self, style="MetricDetail.TLabel")
        self._detail.grid(row=2, column=0, sticky="w")

    def render(self, metric: MetricView) -> None:
        visual = status_visual(metric.status)
        self._label.configure(text=metric.label)
        self._value.configure(text=metric.value, foreground=visual.foreground)
        self._detail.configure(text=metric.detail)


class DetailRow(ttk.Frame):
    def __init__(self, parent, row: DetailRowView) -> None:
        super().__init__(parent, style="Surface.TFrame")
        self.columnconfigure(1, weight=1)
        ttk.Label(self, text=row.label, style="Muted.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 12)
        )
        if row.status:
            StatusBadge(self, row.status, row.value).grid(
                row=0, column=1, sticky="e"
            )
        else:
            ttk.Label(self, text=row.value, style="Body.TLabel").grid(
                row=0, column=1, sticky="e"
            )


class EmptyState(Card):
    def __init__(self, parent, title: str, message: str) -> None:
        super().__init__(parent, padding=28)
        self.columnconfigure(0, weight=1)
        ttk.Label(self, text=title, style="EmptyTitle.TLabel").grid(
            row=0, column=0
        )
        ttk.Label(
            self,
            text=message,
            style="Muted.TLabel",
            justify="center",
            wraplength=640,
        ).grid(row=1, column=0, pady=(6, 0))


class ScrollableFrame(ttk.Frame):
    """Small vertical scroller suitable for mouse and touchscreen drag."""

    def __init__(self, parent) -> None:
        super().__init__(parent, style="Root.TFrame")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(
            self,
            background=BACKGROUND,
            highlightthickness=0,
            borderwidth=0,
        )
        self.content = ttk.Frame(self.canvas, style="Root.TFrame")
        self._window = self.canvas.create_window(
            (0, 0), window=self.content, anchor="nw"
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.content.bind("<Configure>", self._sync_scrollregion)
        self.canvas.bind("<Configure>", self._sync_width)
        self.canvas.configure(yscrollincrement=12)
        bind_scroll(self.canvas)

    def _sync_scrollregion(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _sync_width(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def refresh_input_bindings(self) -> None:
        stack = [self.content]
        while stack:
            widget = stack.pop()
            bind_scroll(widget, self.canvas)
            stack.extend(widget.winfo_children())


def clear_children(parent) -> None:
    for child in parent.winfo_children():
        child.destroy()


def add_detail_rows(parent, rows: tuple[DetailRowView, ...]) -> None:
    clear_children(parent)
    for index, row in enumerate(rows):
        DetailRow(parent, row).grid(row=index * 2, column=0, sticky="ew", pady=6)
        if index < len(rows) - 1:
            ttk.Separator(parent, style="OSYN.TSeparator").grid(
                row=index * 2 + 1, column=0, sticky="ew"
            )


class DetailsDialog:
    """Reusable bounded, touch-sized details surface."""

    @staticmethod
    def show(
        parent,
        title: str,
        subtitle: str,
        sections: Sequence[tuple[str, Sequence[tuple[str, object]]]],
        *, actions=(),
    ) -> None:
        dialog = tk.Toplevel(parent)
        dialog.title(title)
        dialog.transient(parent.winfo_toplevel())
        dialog.grab_set()
        style = ttk.Style(dialog)
        background = style.lookup("Root.TFrame", "background") or BACKGROUND
        surface = style.lookup("Card.TFrame", "background") or "#111720"
        foreground = style.lookup("TLabel", "foreground") or "#F4F7FA"
        muted = style.lookup("ScreenMeta.TLabel", "foreground") or "#8392A3"
        dialog.configure(background=background)
        ttk.Label(dialog, text=title, style="ScreenTitle.TLabel", wraplength=840).pack(
            anchor="w", padx=22, pady=(16, 2)
        )
        ttk.Label(
            dialog,
            text=subtitle,
            style="ScreenMeta.TLabel",
            wraplength=720,
        ).pack(anchor="w", padx=22, pady=(0, 9))
        ttk.Button(
            dialog,
            text="Fermer",
            style="Accent.TButton",
            command=dialog.destroy,
        ).pack(fill="x", padx=22, pady=(8, 14), side="bottom")
        for label, callback in actions:
            def invoke(action=callback):
                action()
                if dialog.winfo_exists():
                    dialog.grab_set()
            ttk.Button(dialog, text=label, command=invoke, style="Touch.TButton").pack(fill="x",padx=22,pady=4,side="bottom")
        body = ttk.Frame(dialog, style="Root.TFrame")
        body.pack(fill="both", expand=True, padx=(22, 18))
        text = tk.Text(
            body,
            background=surface,
            foreground=foreground,
            insertbackground=foreground,
            selectbackground=muted,
            relief="flat",
            wrap="word",
            font=("TkDefaultFont", 10),
            padx=14,
            pady=10,
        )
        text.pack(fill="both", expand=True)
        bind_scroll(text)
        lines: list[str] = []
        for section, rows in sections:
            if lines:
                lines.append("")
            lines.append(section.upper())
            lines.extend(f"{label}: {_detail_value(value)}" for label, value in rows)
        text.insert("1.0", "\n".join(lines))
        text.configure(state="disabled")
        from app.ui.virtual_keyboard import _fit_dialog
        _fit_dialog(dialog, 900, 540)
        dialog.wait_window()


def _detail_value(value: object) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, (tuple, list)):
        return " · ".join(str(item) for item in value) or "—"
    return str(value)
