from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk


@dataclass(frozen=True, slots=True)
class RoundedControlSpec:
    radius: int = 10
    border_width: int = 1

    def __post_init__(self) -> None:
        if self.radius < 1:
            raise ValueError("radius doit etre positif")
        if not 0 <= self.border_width < self.radius:
            raise ValueError("border_width doit etre inferieur au radius")


def rounded_mask(
    size: int = 32,
    *,
    radius: int = 10,
    border_width: int = 1,
) -> tuple[tuple[int, ...], ...]:
    """Return 0=transparent, 1=border and 2=fill for a rounded tile."""

    if size < 4 or radius < 1 or radius * 2 > size:
        raise ValueError("dimensions arrondies invalides")
    if not 0 <= border_width < radius:
        raise ValueError("bordure arrondie invalide")
    rows: list[tuple[int, ...]] = []
    for y in range(size):
        row = []
        for x in range(size):
            if not _inside_rounded_box(x, y, size, radius):
                row.append(0)
            elif border_width and not _inside_rounded_box(
                x - border_width,
                y - border_width,
                size - (border_width * 2),
                radius - border_width,
            ):
                row.append(1)
            else:
                row.append(2)
        rows.append(tuple(row))
    return tuple(rows)


def install_rounded_button_style(
    root: tk.Misc,
    style: ttk.Style,
    style_name: str,
    *,
    normal: str,
    active: str,
    pressed: str,
    disabled: str,
    border: str,
    focus_border: str | None = None,
    radius: int = 10,
) -> None:
    generation = int(getattr(root, "_osyn_rounded_generation", 0)) + 1
    setattr(root, "_osyn_rounded_generation", generation)
    safe_name = style_name.replace(".", "_")
    element = f"OSYN_RoundedButton_{safe_name}_{generation}"
    images = (
        _rounded_image(root, normal, border, radius),
        _rounded_image(root, active, border, radius),
        _rounded_image(root, pressed, border, radius),
        _rounded_image(root, disabled, border, radius),
        _rounded_image(root, normal, focus_border or border, radius),
    )
    style.element_create(
        element,
        "image",
        images[0],
        ("disabled", images[3]),
        ("pressed", images[2]),
        ("active", images[1]),
        ("focus", images[4]),
        border=(radius, radius, radius, radius),
        sticky="nsew",
    )
    style.layout(
        style_name,
        [
            (
                element,
                {
                    "sticky": "nsew",
                    "children": [
                        (
                            "Button.padding",
                            {
                                "sticky": "nsew",
                                "children": [("Button.label", {"sticky": "nsew"})],
                            },
                        )
                    ],
                },
            )
        ],
    )
    _retain_images(root, images)


def install_rounded_frame_style(
    root: tk.Misc,
    style: ttk.Style,
    style_name: str,
    *,
    fill: str,
    border: str,
    radius: int = 12,
) -> None:
    generation = int(getattr(root, "_osyn_rounded_generation", 0)) + 1
    setattr(root, "_osyn_rounded_generation", generation)
    safe_name = style_name.replace(".", "_")
    element = f"OSYN_RoundedFrame_{safe_name}_{generation}"
    image = _rounded_image(root, fill, border, radius)
    style.element_create(
        element,
        "image",
        image,
        border=(radius, radius, radius, radius),
        sticky="nsew",
    )
    style.layout(style_name, [(element, {"sticky": "nsew"})])
    _retain_images(root, (image,))


def _inside_rounded_box(x: int, y: int, size: int, radius: int) -> bool:
    if size <= 0 or radius <= 0 or not 0 <= x < size or not 0 <= y < size:
        return False
    if radius <= x < size - radius or radius <= y < size - radius:
        return True
    center_x = radius - 0.5 if x < radius else size - radius - 0.5
    center_y = radius - 0.5 if y < radius else size - radius - 0.5
    return ((x - center_x) ** 2 + (y - center_y) ** 2) <= radius**2


def _rounded_image(
    root: tk.Misc,
    fill: str,
    border: str,
    radius: int,
    size: int = 32,
) -> tk.PhotoImage:
    mask = rounded_mask(size, radius=radius, border_width=1)
    image = tk.PhotoImage(master=root, width=size, height=size)
    rows = []
    for row in mask:
        colors = [border if pixel == 1 else fill for pixel in row]
        rows.append("{" + " ".join(colors) + "}")
    image.put(" ".join(rows))
    for y, row in enumerate(mask):
        for x, pixel in enumerate(row):
            if pixel == 0:
                image.transparency_set(x, y, True)
    return image


def _retain_images(root: tk.Misc, images: tuple[tk.PhotoImage, ...]) -> None:
    retained = list(getattr(root, "_osyn_rounded_images", ()))
    retained.extend(images)
    setattr(root, "_osyn_rounded_images", retained[-96:])
