import tempfile
import unittest
from pathlib import Path

from app.configuration import ConfigError, PROJECT_ROOT, load_config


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
        self.assertTrue(config.hardware.discovery_enabled)
        self.assertFalse(config.hardware.profiles["pico"].has_criteria)
        self.assertEqual(config.source_path, path)

    def test_reads_hardware_configuration_and_matchers(self):
        path = self.write_config(
            """
[hardware]
discovery_enabled = false
serial_timeout = 2.5
serial_baudrate = 9600

[hardware.profiles.pico]
vid = 0x1234
pid = 0x5678
manufacturer = "OSYN"
pattern = "ttyACM[0-9]+"

[hardware.profiles.proxmark]
serial_number = "PM3-001"
"""
        )

        config = load_config(path)

        self.assertFalse(config.hardware.discovery_enabled)
        self.assertEqual(config.hardware.serial_timeout, 2.5)
        self.assertEqual(config.hardware.serial_baudrate, 9600)
        self.assertEqual(config.hardware.profiles["pico"].vid, 0x1234)
        self.assertTrue(config.hardware.profiles["pico"].has_criteria)
        self.assertEqual(
            config.hardware.profiles["proxmark"].serial_number, "PM3-001"
        )

    def test_repository_example_configuration_is_valid(self):
        config = load_config(PROJECT_ROOT / "config" / "osyn.toml.example")

        self.assertTrue(config.hardware.discovery_enabled)
        self.assertFalse(config.hardware.profiles["pico"].has_criteria)
        self.assertFalse(config.hardware.profiles["proxmark"].has_criteria)

    def test_invalid_hardware_regex_is_controlled(self):
        path = self.write_config(
            '[hardware.profiles.pico]\npattern = "["\n'
        )

        with self.assertRaisesRegex(ConfigError, "regex invalide"):
            load_config(path)

    def test_invalid_usb_id_is_rejected(self):
        path = self.write_config(
            "[hardware.profiles.pico]\nvid = 999999\n"
        )

        with self.assertRaisesRegex(ConfigError, "entre 0 et 65535"):
            load_config(path)

    def test_invalid_serial_timeout_is_rejected(self):
        path = self.write_config("[hardware]\nserial_timeout = 0\n")

        with self.assertRaisesRegex(ConfigError, "serial_timeout"):
            load_config(path)

    def test_unknown_hardware_profile_is_rejected(self):
        path = self.write_config("[hardware.profiles.unknown]\nvid = 1\n")

        with self.assertRaisesRegex(ConfigError, "unknown"):
            load_config(path)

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
