from __future__ import annotations

from tkinter import Tk, ttk

from app.ui.design import (
    ACCENT,
    ACCENT_DARK,
    BACKGROUND,
    BORDER,
    MUTED,
    SIDEBAR,
    SURFACE,
    SURFACE_ALT,
    TEXT,
    TEXT_SOFT,
    all_status_visuals,
)


def configure_osyn_theme(root: Tk) -> ttk.Style:
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    family = _font_family(root)

    root.configure(background=BACKGROUND)
    style.configure(".", font=(family, 10), background=BACKGROUND, foreground=TEXT)
    style.configure("Root.TFrame", background=BACKGROUND)
    style.configure("Sidebar.TFrame", background=SIDEBAR)
    style.configure("Surface.TFrame", background=SURFACE)
    style.configure(
        "Card.TFrame",
        background=SURFACE,
        bordercolor=BORDER,
        borderwidth=1,
        relief="solid",
    )
    style.configure("Topbar.TFrame", background=BACKGROUND)

    style.configure("TLabel", background=BACKGROUND, foreground=TEXT)
    style.configure(
        "Brand.TLabel",
        background=SIDEBAR,
        foreground=TEXT,
        font=(family, 23, "bold"),
    )
    style.configure(
        "BrandMeta.TLabel",
        background=SIDEBAR,
        foreground=ACCENT,
        font=(family, 8, "bold"),
    )
    style.configure(
        "SidebarMeta.TLabel",
        background=SIDEBAR,
        foreground=MUTED,
        font=(family, 9),
    )
    style.configure(
        "ScreenTitle.TLabel",
        background=BACKGROUND,
        foreground=TEXT,
        font=(family, 20, "bold"),
    )
    style.configure(
        "ScreenMeta.TLabel",
        background=BACKGROUND,
        foreground=MUTED,
        font=(family, 9),
    )
    style.configure(
        "SectionTitle.TLabel",
        background=BACKGROUND,
        foreground=TEXT,
        font=(family, 13, "bold"),
    )
    style.configure(
        "SectionMeta.TLabel",
        background=BACKGROUND,
        foreground=MUTED,
        font=(family, 9),
    )
    style.configure(
        "CardTitle.TLabel",
        background=SURFACE,
        foreground=TEXT,
        font=(family, 11, "bold"),
    )
    style.configure(
        "CardMeta.TLabel",
        background=SURFACE,
        foreground=MUTED,
        font=(family, 9),
    )
    style.configure(
        "Body.TLabel",
        background=SURFACE,
        foreground=TEXT_SOFT,
        font=(family, 10),
    )
    style.configure(
        "Muted.TLabel",
        background=SURFACE,
        foreground=MUTED,
        font=(family, 9),
    )
    style.configure(
        "MetricLabel.TLabel",
        background=SURFACE,
        foreground=MUTED,
        font=(family, 8, "bold"),
    )
    style.configure(
        "MetricValue.TLabel",
        background=SURFACE,
        foreground=TEXT,
        font=(family, 21, "bold"),
    )
    style.configure(
        "MetricDetail.TLabel",
        background=SURFACE,
        foreground=MUTED,
        font=(family, 9),
    )
    style.configure(
        "EmptyTitle.TLabel",
        background=SURFACE,
        foreground=TEXT_SOFT,
        font=(family, 12, "bold"),
    )

    style.configure(
        "Nav.TButton",
        background=SIDEBAR,
        foreground=MUTED,
        borderwidth=0,
        focusthickness=0,
        anchor="w",
        padding=(14, 13),
        font=(family, 10, "bold"),
    )
    style.map(
        "Nav.TButton",
        background=[("pressed", SURFACE_ALT), ("active", SURFACE_ALT)],
        foreground=[("pressed", TEXT), ("active", TEXT)],
    )
    style.configure(
        "Active.Nav.TButton",
        background=ACCENT_DARK,
        foreground=ACCENT,
        borderwidth=0,
        focusthickness=0,
        anchor="w",
        padding=(14, 13),
        font=(family, 10, "bold"),
    )
    style.map(
        "Active.Nav.TButton",
        background=[("pressed", ACCENT_DARK), ("active", ACCENT_DARK)],
        foreground=[("pressed", ACCENT), ("active", ACCENT)],
    )
    style.configure(
        "Accent.TButton",
        background=ACCENT,
        foreground=BACKGROUND,
        borderwidth=0,
        focusthickness=0,
        padding=(16, 10),
        font=(family, 9, "bold"),
    )
    style.map("Accent.TButton", background=[("active", "#69E2C7")])
    style.configure(
        "Touch.TButton",
        background=SURFACE_ALT,
        foreground=TEXT,
        borderwidth=0,
        focusthickness=0,
        padding=(12, 9),
        font=(family, 9, "bold"),
    )
    style.map(
        "Touch.TButton",
        background=[("pressed", ACCENT_DARK), ("active", ACCENT_DARK)],
        foreground=[("pressed", ACCENT), ("active", ACCENT)],
    )

    style.configure(
        "OSYN.Horizontal.TProgressbar",
        background=ACCENT,
        troughcolor=SURFACE_ALT,
        borderwidth=0,
        lightcolor=ACCENT,
        darkcolor=ACCENT,
        thickness=6,
    )
    style.configure(
        "OSYN.Vertical.TScrollbar",
        background=SURFACE_ALT,
        troughcolor=BACKGROUND,
        borderwidth=0,
        arrowcolor=MUTED,
        width=10,
    )
    style.configure("OSYN.TSeparator", background=BORDER)

    for visual in all_status_visuals():
        style.configure(
            f"Badge.{visual.key}.TLabel",
            background=visual.background,
            foreground=visual.foreground,
            font=(family, 8, "bold"),
            padding=(8, 4),
            anchor="center",
        )
    return style


def _font_family(root: Tk) -> str:
    try:
        families = set(root.tk.call("font", "families"))
    except Exception:
        return "TkDefaultFont"
    for candidate in ("Segoe UI", "Inter", "DejaVu Sans", "Liberation Sans"):
        if candidate in families:
            return candidate
    return "TkDefaultFont"
