from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping


DEFAULT_THEME = "osyn"
DEFAULT_WALLPAPER = "horizon"
THEME_IDS = ("osyn", "graphite", "midnight")
BUILTIN_WALLPAPERS = ("none", "horizon", "grid")
SUPPORTED_WALLPAPER_SUFFIXES = {".gif", ".png", ".pgm", ".ppm"}


@dataclass(frozen=True, slots=True)
class UISettings:
    theme: str = DEFAULT_THEME
    wallpaper: str = DEFAULT_WALLPAPER
    clock_24h: bool = True
    show_seconds: bool = False
    ui_sounds: bool = True


def default_settings_path() -> Path:
    if os.name == "posix":
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    else:
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".config"))
    return base / "osyn" / "ui-settings.json"


class UISettingsStore:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = default_settings_path() if path is None else Path(path)

    def load(self) -> UISettings:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError):
            return UISettings()
        return normalize_settings(payload)

    def save(self, settings: UISettings) -> UISettings:
        normalized = normalize_settings(asdict(settings))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(f"{self.path.suffix}.tmp")
        try:
            temporary.write_text(
                json.dumps(asdict(normalized), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            temporary.replace(self.path)
        except OSError:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return normalized


def normalize_settings(payload: Mapping[str, Any] | object) -> UISettings:
    values = payload if isinstance(payload, Mapping) else {}
    theme = values.get("theme")
    normalized_theme = theme if isinstance(theme, str) and theme in THEME_IDS else DEFAULT_THEME
    wallpaper = _normalize_wallpaper(values.get("wallpaper"))
    clock_24h = values.get("clock_24h")
    show_seconds = values.get("show_seconds")
    return UISettings(
        theme=normalized_theme,
        wallpaper=wallpaper,
        clock_24h=clock_24h if isinstance(clock_24h, bool) else True,
        show_seconds=show_seconds if isinstance(show_seconds, bool) else False,
        ui_sounds=values.get("ui_sounds") if isinstance(values.get("ui_sounds"), bool) else True,
    )


def _normalize_wallpaper(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        return DEFAULT_WALLPAPER
    selected = value.strip()
    if selected in BUILTIN_WALLPAPERS:
        return selected
    path = Path(selected).expanduser()
    if path.is_file() and path.suffix.casefold() in SUPPORTED_WALLPAPER_SUFFIXES:
        try:
            return str(path.resolve())
        except OSError:
            return DEFAULT_WALLPAPER
    return DEFAULT_WALLPAPER
