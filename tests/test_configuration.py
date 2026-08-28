import tempfile
import unittest
from pathlib import Path

from app.configuration import ConfigError, load_config


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.directory = Path(self.temporary_directory.name)

    def write_config(self, content: str, name: str = "osyn.toml") -> Path:
        path = self.directory / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_missing_file_uses_safe_defaults(self):
        config = load_config(self.directory / "missing.toml")

        self.assertEqual(config.device_name, "OSYN")
        self.assertEqual(config.logging.level, "INFO")
        self.assertTrue(config.logging.file_enabled)
        self.assertEqual(config.modules, {
            "pico": False,
            "proxmark": False,
            "subghz": False,
            "infrared": False,
            "ibutton": False,
        })
        self.assertIsNone(config.source_path)

    def test_partial_file_keeps_other_defaults(self):
        path = self.write_config(
            'device_name = "OSYN-LAB"\n\n[modules]\npico = true\n'
        )

        config = load_config(path)

        self.assertEqual(config.device_name, "OSYN-LAB")
        self.assertTrue(config.modules["pico"])
        self.assertFalse(config.modules["proxmark"])
        self.assertEqual(config.logging.max_bytes, 1_048_576)
        self.assertEqual(config.source_path, path)

    def test_reads_complete_logging_configuration(self):
        path = self.write_config(
            """
device_name = "OSYN-TEST"
language = "en"

[logging]
level = "debug"
console_enabled = false
file_enabled = true
directory = "test-logs"
max_bytes = 2048
backup_count = 2

[modules]
pico = true
proxmark = false
subghz = true
infrared = false
ibutton = true
"""
        )

        config = load_config(path)

        self.assertEqual(config.logging.level, "DEBUG")
        self.assertFalse(config.logging.console_enabled)
        self.assertEqual(config.logging.directory, "test-logs")
        self.assertEqual(config.logging.max_bytes, 2048)
        self.assertEqual(config.logging.backup_count, 2)
        self.assertTrue(config.modules["subghz"])

    def test_effective_config_is_serializable_data(self):
        effective = load_config(self.directory / "missing.toml").to_dict()

        self.assertNotIn("source_path", effective)
        self.assertEqual(effective["logging"]["directory"], "logs")

    def test_invalid_toml_has_controlled_error(self):
        path = self.write_config("[logging\nlevel = 'INFO'")

        with self.assertRaisesRegex(ConfigError, "TOML invalide"):
            load_config(path)

    def test_invalid_utf8_has_controlled_error(self):
        path = self.directory / "invalid-encoding.toml"
        path.write_bytes(b"device_name = \"\xff\"\n")

        with self.assertRaisesRegex(ConfigError, "TOML invalide"):
            load_config(path)

    def test_invalid_value_type_has_clear_error(self):
        path = self.write_config("[modules]\npico = 'yes'\n")

        with self.assertRaisesRegex(ConfigError, "modules.pico doit etre un booleen"):
            load_config(path)

    def test_invalid_log_level_is_rejected(self):
        path = self.write_config("[logging]\nlevel = 'VERBOSE'\n")

        with self.assertRaisesRegex(ConfigError, "logging.level invalide"):
            load_config(path)

    def test_excessive_log_retention_is_rejected(self):
        path = self.write_config("[logging]\nbackup_count = 1000\n")

        with self.assertRaisesRegex(ConfigError, "entre 1 et 5"):
            load_config(path)

    def test_unknown_key_is_rejected_to_expose_typos(self):
        path = self.write_config("device_nam = 'typo'\n")

        with self.assertRaisesRegex(ConfigError, "device_nam"):
            load_config(path)

    def test_directory_instead_of_file_is_rejected(self):
        with self.assertRaisesRegex(ConfigError, "n'est pas un fichier"):
            load_config(self.directory)


if __name__ == "__main__":
    unittest.main()
