from __future__ import annotations

import tkinter as tk
from tkinter import Tk, ttk

from app.ui.design import all_status_visuals, theme_palette
from app.ui.rounded import install_rounded_button_style, install_rounded_frame_style


def configure_osyn_theme(root: Tk, theme_id: str = "osyn") -> ttk.Style:
    palette = theme_palette(theme_id)
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    family = _font_family(root)

    root.configure(background=palette.background)
    style.configure(
        ".", font=(family, 10), background=palette.background, foreground=palette.text
    )
    style.configure("Root.TFrame", background=palette.background)
    style.configure("Sidebar.TFrame", background=palette.header)
    style.configure("Header.TFrame", background=palette.background)
    style.configure("Surface.TFrame", background=palette.surface)
    style.configure(
        "Code.TFrame",
        background=palette.header,
        bordercolor=palette.border,
        lightcolor=palette.border,
        darkcolor=palette.border,
        borderwidth=1,
        relief="flat",
    )
    style.configure("Keyboard.TFrame", background=palette.header)
    style.configure(
        "Card.TFrame",
        background=palette.surface,
        bordercolor=palette.border,
        borderwidth=1,
        relief="solid",
    )
    style.configure("Topbar.TFrame", background=palette.background)

    style.configure("TLabel", background=palette.background, foreground=palette.text)
    style.configure(
        "Brand.TLabel", background=palette.header, foreground=palette.text,
        font=(family, 23, "bold"),
    )
    style.configure(
        "BrandMeta.TLabel", background=palette.header, foreground=palette.accent,
        font=(family, 8, "bold"),
    )
    style.configure(
        "SidebarMeta.TLabel", background=palette.header, foreground=palette.muted,
        font=(family, 9),
    )
    style.configure(
        "ScreenTitle.TLabel", background=palette.background, foreground=palette.text,
        font=(family, 18, "bold"),
    )
    style.configure(
        "ScreenMeta.TLabel", background=palette.background, foreground=palette.muted,
        font=(family, 9),
    )
    style.configure(
        "HeaderTime.TLabel", background=palette.background, foreground=palette.text,
        font=(family, 16, "bold"),
    )
    style.configure(
        "HeaderDate.TLabel", background=palette.background, foreground=palette.muted,
        font=(family, 9),
    )
    style.configure(
        "HeaderBattery.TLabel", background=palette.surface_alt,
        foreground=palette.text_soft, font=(family, 9, "bold"), padding=(10, 6),
    )
    style.configure(
        "SectionTitle.TLabel", background=palette.background, foreground=palette.text,
        font=(family, 13, "bold"),
    )
    style.configure(
        "SectionMeta.TLabel", background=palette.background, foreground=palette.muted,
        font=(family, 9),
    )
    style.configure(
        "CardTitle.TLabel", background=palette.surface, foreground=palette.text,
        font=(family, 11, "bold"),
    )
    style.configure(
        "CardMeta.TLabel", background=palette.surface, foreground=palette.muted,
        font=(family, 9),
    )
    style.configure(
        "Body.TLabel", background=palette.surface, foreground=palette.text_soft,
        font=(family, 10),
    )
    style.configure(
        "Muted.TLabel", background=palette.surface, foreground=palette.muted,
        font=(family, 9),
    )
    style.configure(
        "Muted.Surface.TLabel", background=palette.surface, foreground=palette.muted,
        font=(family, 8),
    )
    style.configure(
        "MetricLabel.TLabel", background=palette.surface, foreground=palette.muted,
        font=(family, 8, "bold"),
    )
    style.configure(
        "MetricValue.TLabel", background=palette.surface, foreground=palette.text,
        font=(family, 21, "bold"),
    )
    style.configure(
        "MetricDetail.TLabel", background=palette.surface, foreground=palette.muted,
        font=(family, 9),
    )
    style.configure(
        "EmptyTitle.TLabel", background=palette.surface, foreground=palette.text_soft,
        font=(family, 12, "bold"),
    )

    _button_style(
        style, "TButton", palette.surface_alt, palette.text,
        palette.accent_dark, palette.accent, (12, 9), (family, 9, "bold"),
    )
    _button_style(
        style, "Home.TButton", palette.background, palette.text,
        palette.background, palette.accent, (0, 4), (family, 18, "bold"),
    )
    _button_style(
        style, "Nav.TButton", palette.header, palette.muted,
        palette.surface_alt, palette.text, (14, 13), (family, 10, "bold"), anchor="w",
    )
    _button_style(
        style, "Active.Nav.TButton", palette.accent_dark, palette.accent,
        palette.accent_dark, palette.accent, (14, 13), (family, 10, "bold"), anchor="w",
    )
    _button_style(
        style, "Dock.TButton", palette.surface, palette.muted,
        palette.surface_alt, palette.text, (8, 11), (family, 9, "bold"),
    )
    _button_style(
        style, "Active.Dock.TButton", palette.accent_dark, palette.accent,
        palette.accent_dark, palette.accent, (8, 11), (family, 9, "bold"),
    )
    _button_style(
        style, "Accent.TButton", palette.accent, palette.background,
        palette.text_soft, palette.background, (16, 10), (family, 9, "bold"),
    )
    _button_style(
        style, "Touch.TButton", palette.surface_alt, palette.text,
        palette.accent_dark, palette.accent, (12, 9), (family, 9, "bold"),
    )
    _button_style(
        style, "Keyboard.TButton", palette.surface_alt, palette.text,
        palette.accent_dark, palette.accent, (3, 2), (family, 9, "bold"),
    )
    _button_style(
        style, "Active.Keyboard.TButton", palette.accent_dark, palette.accent,
        palette.accent_dark, palette.accent, (3, 2), (family, 9, "bold"),
    )
    _button_style(
        style, "Active.Touch.TButton", palette.accent_dark, palette.accent,
        palette.accent_dark, palette.accent, (12, 9), (family, 9, "bold"),
    )
    _button_style(
        style, "FileRow.TButton", palette.surface, palette.text_soft,
        palette.surface_alt, palette.text, (14, 9), (family, 9), anchor="w",
        bordercolor=palette.border, borderwidth=1,
    )
    rounded_styles = {
        "TButton": (palette.surface_alt, palette.accent_dark, palette.accent_dark),
        "Home.TButton": (palette.background, palette.background, palette.background),
        "Nav.TButton": (palette.header, palette.surface_alt, palette.accent_dark),
        "Active.Nav.TButton": (palette.accent_dark, palette.accent_dark, palette.accent_dark),
        "Dock.TButton": (palette.surface, palette.surface_alt, palette.accent_dark),
        "Active.Dock.TButton": (palette.accent_dark, palette.accent_dark, palette.accent_dark),
        "Accent.TButton": (palette.accent, palette.text_soft, palette.text_soft),
        "Touch.TButton": (palette.surface_alt, palette.accent_dark, palette.accent_dark),
        "Keyboard.TButton": (palette.surface_alt, palette.accent_dark, palette.accent_dark),
        "Active.Keyboard.TButton": (palette.accent_dark, palette.accent_dark, palette.accent_dark),
        "Active.Touch.TButton": (palette.accent_dark, palette.accent_dark, palette.accent_dark),
        "FileRow.TButton": (palette.surface, palette.surface_alt, palette.accent_dark),
    }
    for style_name, (normal, active, pressed) in rounded_styles.items():
        install_rounded_button_style(
            root,
            style,
            style_name,
            normal=normal,
            active=active,
            pressed=pressed,
            disabled=palette.header,
            border=palette.border,
            focus_border=palette.accent,
            radius=10,
        )
        foreground_map = list(style.map(style_name, "foreground"))
        style.map(
            style_name,
            foreground=[("disabled", palette.muted), *foreground_map],
        )
    install_rounded_frame_style(
        root,
        style,
        "Card.TFrame",
        fill=palette.surface,
        border=palette.border,
        radius=12,
    )

    style.configure(
        "OSYN.Horizontal.TProgressbar", background=palette.accent,
        troughcolor=palette.surface_alt, borderwidth=0, lightcolor=palette.accent,
        darkcolor=palette.accent, thickness=6,
    )
    style.configure(
        "OSYN.Vertical.TScrollbar", background=palette.surface_alt,
        troughcolor=palette.background, borderwidth=0, arrowcolor=palette.muted, width=12,
    )
    style.configure(
        "OSYN.Horizontal.TScrollbar", background=palette.surface_alt,
        troughcolor=palette.header, borderwidth=0, arrowcolor=palette.muted,
    )
    style.map(
        "OSYN.Vertical.TScrollbar",
        background=[("active", palette.accent_dark), ("pressed", palette.accent)],
    )
    style.map(
        "OSYN.Horizontal.TScrollbar",
        background=[("active", palette.accent_dark), ("pressed", palette.accent)],
    )
    style.configure(
        "TEntry",
        fieldbackground=palette.header,
        foreground=palette.text_soft,
        insertcolor=palette.accent,
        bordercolor=palette.border,
        lightcolor=palette.border,
        darkcolor=palette.border,
        borderwidth=1,
        relief="flat",
        padding=(7, 6),
    )
    style.map(
        "TEntry",
        fieldbackground=[("disabled", palette.surface), ("readonly", palette.surface_alt)],
        foreground=[("disabled", palette.muted)],
        bordercolor=[("focus", palette.accent), ("!focus", palette.border)],
        lightcolor=[("focus", palette.accent)],
        darkcolor=[("focus", palette.accent)],
    )
    style.configure(
        "TCombobox",
        fieldbackground=palette.header,
        background=palette.surface_alt,
        foreground=palette.text_soft,
        arrowcolor=palette.muted,
        bordercolor=palette.border,
        lightcolor=palette.border,
        darkcolor=palette.border,
        borderwidth=1,
        relief="flat",
        padding=(6, 5),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", palette.header), ("disabled", palette.surface)],
        foreground=[("readonly", palette.text_soft), ("disabled", palette.muted)],
        bordercolor=[("focus", palette.accent), ("!focus", palette.border)],
        arrowcolor=[("active", palette.accent), ("disabled", palette.muted)],
    )
    style.configure(
        "TCheckbutton",
        background=palette.surface,
        foreground=palette.text_soft,
        indicatorbackground=palette.header,
        indicatorforeground=palette.accent,
        focuscolor=palette.accent,
        focusthickness=1,
    )
    style.map(
        "TCheckbutton",
        background=[("active", palette.surface)],
        foreground=[("active", palette.text), ("focus", palette.accent)],
        indicatorbackground=[("selected", palette.accent_dark)],
    )
    style.configure(
        "OSYN.TPanedwindow",
        background=palette.background,
        borderwidth=0,
        relief="flat",
        sashwidth=6,
        sashrelief="flat",
    )
    style.configure("OSYN.TSeparator", background=palette.border)
    style.configure(
        "OSYN.Treeview",
        background=palette.surface,
        fieldbackground=palette.surface,
        foreground=palette.text_soft,
        bordercolor=palette.border,
        lightcolor=palette.border,
        darkcolor=palette.border,
        borderwidth=1,
        relief="flat",
        rowheight=38,
        font=(family, 9),
    )
    style.map(
        "OSYN.Treeview",
        background=[("selected", palette.accent_dark)],
        foreground=[("selected", palette.accent)],
    )
    style.configure(
        "OSYN.Treeview.Heading",
        background=palette.surface_alt,
        foreground=palette.muted,
        borderwidth=0,
        relief="flat",
        padding=(8, 7),
        font=(family, 8, "bold"),
    )
    style.map(
        "OSYN.Treeview.Heading",
        background=[("active", palette.surface_alt)],
        foreground=[("active", palette.text)],
    )
    style.configure("Compact.OSYN.Treeview", rowheight=31, font=(family, 8))
    style.configure(
        "OSYN.TNotebook",
        background=palette.background,
        borderwidth=0,
        tabmargins=(0, 0, 0, 0),
    )
    style.configure(
        "OSYN.TNotebook.Tab",
        background=palette.surface_alt,
        foreground=palette.muted,
        padding=(14, 6),
        font=(family, 9, "bold"),
    )
    style.map(
        "OSYN.TNotebook.Tab",
        background=[("selected", palette.accent_dark)],
        foreground=[("selected", palette.accent)],
    )

    for visual in all_status_visuals():
        style.configure(
            f"Badge.{visual.key}.TLabel", background=visual.background,
            foreground=visual.foreground, font=(family, 8, "bold"),
            padding=(8, 4), anchor="center",
        )
    return style


def apply_native_widget_theme(parent: tk.Misc, theme_id: str = "osyn") -> None:
    """Apply the shared palette to classic Tk widgets that ttk cannot style."""

    palette = theme_palette(theme_id)
    for child in parent.winfo_children():
        if isinstance(child, tk.Text):
            child.configure(
                background=palette.header,
                foreground=palette.text_soft,
                insertbackground=palette.accent,
                selectbackground=palette.accent_dark,
                selectforeground=palette.text,
                highlightbackground=palette.border,
                highlightcolor=palette.accent,
            )
        apply_native_widget_theme(child, theme_id)


def _button_style(
    style: ttk.Style,
    name: str,
    background: str,
    foreground: str,
    active_background: str,
    active_foreground: str,
    padding: tuple[int, int],
    font: tuple[object, ...],
    *,
    anchor: str = "center",
    bordercolor: str | None = None,
    borderwidth: int = 0,
) -> None:
    style.configure(
        name, background=background, foreground=foreground, borderwidth=max(1, borderwidth),
        bordercolor=bordercolor or background, focuscolor=active_foreground,
        focusthickness=1, anchor=anchor,
        padding=padding, font=font,
    )
    style.map(
        name,
        background=[("pressed", active_background), ("active", active_background)],
        foreground=[("pressed", active_foreground), ("active", active_foreground)],
        bordercolor=[("focus", active_foreground)],
    )


def _font_family(root: Tk) -> str:
    try:
        families = set(root.tk.call("font", "families"))
    except Exception:
        return "TkDefaultFont"
    for candidate in ("Segoe UI", "Inter", "DejaVu Sans", "Liberation Sans"):
        if candidate in families:
            return candidate
    return "TkDefaultFont"
