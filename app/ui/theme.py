from __future__ import annotations

from tkinter import Tk, ttk

from app.ui.design import all_status_visuals, theme_palette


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
        style, "Active.Touch.TButton", palette.accent_dark, palette.accent,
        palette.accent_dark, palette.accent, (12, 9), (family, 9, "bold"),
    )
    _button_style(
        style, "FileRow.TButton", palette.surface, palette.text_soft,
        palette.surface_alt, palette.text, (14, 9), (family, 9), anchor="w",
        bordercolor=palette.border, borderwidth=1,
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
    style.configure("OSYN.TSeparator", background=palette.border)

    for visual in all_status_visuals():
        style.configure(
            f"Badge.{visual.key}.TLabel", background=visual.background,
            foreground=visual.foreground, font=(family, 8, "bold"),
            padding=(8, 4), anchor="center",
        )
    return style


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
        name, background=background, foreground=foreground, borderwidth=borderwidth,
        bordercolor=bordercolor or background, focusthickness=0, anchor=anchor,
        padding=padding, font=font,
    )
    style.map(
        name,
        background=[("pressed", active_background), ("active", active_background)],
        foreground=[("pressed", active_foreground), ("active", active_foreground)],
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
