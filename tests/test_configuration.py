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
        self.assertEqual(config.runtime.database_path, "data/osyn.db")
        self.assertEqual(config.runtime.max_workers, 2)
        self.assertFalse(config.runtime.simulation_enabled)
        self.assertEqual(config.python_runner.timeout_seconds, 60.0)
        self.assertEqual(config.python_runner.memory_limit_mb, 192)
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

    def test_reads_bounded_runtime_configuration(self):
        path = self.write_config(
            """
[runtime]
database_path = "data/test-runtime.db"
max_workers = 3
queue_capacity = 24
event_capacity = 300
job_retention = 700
event_retention = 3000
simulation_enabled = true
"""
        )

        runtime = load_config(path).runtime

        self.assertEqual(runtime.database_path, "data/test-runtime.db")
        self.assertEqual(runtime.max_workers, 3)
        self.assertEqual(runtime.queue_capacity, 24)
        self.assertEqual(runtime.event_capacity, 300)
        self.assertEqual(runtime.job_retention, 700)
        self.assertEqual(runtime.event_retention, 3000)
        self.assertTrue(runtime.simulation_enabled)

    def test_reads_python_runner_limits(self):
        path = self.write_config(
            """
[python_runner]
python_executable = "/opt/osyn/python"
working_directory = "/home/osyn"
timeout_seconds = 12.5
termination_grace_seconds = 0.75
output_limit_bytes = 65536
event_capacity = 64
history_capacity = 12
cpu_time_seconds = 8
memory_limit_mb = 128
process_limit = 12
file_descriptor_limit = 48
"""
        )

        settings = load_config(path).python_runner

        self.assertEqual(settings.python_executable, "/opt/osyn/python")
        self.assertEqual(settings.working_directory, "/home/osyn")
        self.assertEqual(settings.timeout_seconds, 12.5)
        self.assertEqual(settings.output_limit_bytes, 65536)
        self.assertEqual(settings.history_capacity, 12)
        self.assertEqual(settings.memory_limit_mb, 128)

    def test_invalid_python_runner_limit_is_rejected(self):
        path = self.write_config("[python_runner]\ntimeout_seconds = 0\n")

        with self.assertRaisesRegex(ConfigError, "timeout_seconds"):
            load_config(path)

    def test_excessive_runtime_worker_count_is_rejected(self):
        path = self.write_config("[runtime]\nmax_workers = 100\n")

        with self.assertRaisesRegex(ConfigError, "max_workers"):
            load_config(path)

    def test_invalid_runtime_retention_is_rejected(self):
        path = self.write_config("[runtime]\nevent_retention = 0\n")

        with self.assertRaisesRegex(ConfigError, "event_retention"):
            load_config(path)

    def test_runtime_simulation_requires_boolean(self):
        path = self.write_config("[runtime]\nsimulation_enabled = 'yes'\n")

        with self.assertRaisesRegex(ConfigError, "simulation_enabled"):
            load_config(path)

    def test_effective_config_is_serializable_data(self):
        effective = load_config(self.directory / "missing.toml").to_dict()

        self.assertNotIn("source_path", effective)
        self.assertEqual(effective["logging"]["directory"], "logs")
        self.assertFalse(effective["runtime"]["simulation_enabled"])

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
