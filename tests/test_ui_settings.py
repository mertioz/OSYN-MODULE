import json
import tempfile
import unittest
from pathlib import Path

from app.ui.preferences import (
    DEFAULT_THEME,
    DEFAULT_WALLPAPER,
    UISettings,
    UISettingsStore,
    normalize_settings,
)


class UISettingsTests(unittest.TestCase):
    def test_settings_round_trip_persists_all_appearance_choices(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ui.json"
            store = UISettingsStore(path)
            expected = UISettings(
                theme="midnight",
                wallpaper="grid",
                clock_24h=False,
                show_seconds=True,
                ui_sounds=False,
            )

            saved = store.save(expected)
            loaded = store.load()

        self.assertEqual(saved, expected)
        self.assertEqual(loaded, expected)

    def test_unknown_theme_and_missing_wallpaper_fall_back_safely(self):
        settings = normalize_settings(
            {"theme": "neon", "wallpaper": "Z:/missing/osyn.png"}
        )

        self.assertEqual(settings.theme, DEFAULT_THEME)
        self.assertEqual(settings.wallpaper, DEFAULT_WALLPAPER)

    def test_corrupt_file_uses_dark_cyan_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ui.json"
            path.write_text("{not-json", encoding="utf-8")

            settings = UISettingsStore(path).load()

        self.assertEqual(settings, UISettings())

    def test_supported_local_wallpaper_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            wallpaper = Path(directory) / "wallpaper.png"
            wallpaper.write_bytes(b"not decoded until Tk displays it")

            settings = normalize_settings({"wallpaper": str(wallpaper)})

            self.assertEqual(settings.wallpaper, str(wallpaper.resolve()))

    def test_saved_payload_contains_no_machine_or_account_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ui.json"
            UISettingsStore(path).save(UISettings())

            payload = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(
            set(payload), {"theme", "wallpaper", "clock_24h", "show_seconds", "ui_sounds"}
        )


if __name__ == "__main__":
    unittest.main()
