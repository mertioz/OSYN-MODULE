import io
import logging
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from logging.handlers import RotatingFileHandler
from pathlib import Path
from unittest.mock import patch

from app.configuration import LoggingSettings
from app.core.logging_setup import configure_logging, shutdown_logging
from app.main import main


class LoggingSetupTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary_directory.name)

    def tearDown(self):
        shutdown_logging()
        self.temporary_directory.cleanup()

    def test_configures_console_level(self):
        logger = configure_logging(
            LoggingSettings(level="DEBUG", file_enabled=False),
            self.directory,
        )

        self.assertEqual(logger.level, logging.DEBUG)
        self.assertEqual(len(logger.handlers), 1)
        self.assertIs(type(logger.handlers[0]), logging.StreamHandler)
        self.assertFalse(logger.propagate)

    def test_writes_formatted_log_file_in_selected_directory(self):
        configure_logging(
            LoggingSettings(console_enabled=False, directory="runtime-logs"),
            self.directory,
        )

        logging.getLogger("osyn.test").warning("diagnostic test")
        shutdown_logging()
        content = (self.directory / "runtime-logs" / "osyn.log").read_text(
            encoding="utf-8"
        )

        self.assertIn("WARNING | osyn.test | diagnostic test", content)

    def test_rotates_small_log_files(self):
        configure_logging(
            LoggingSettings(
                console_enabled=False,
                directory="rotation",
                max_bytes=128,
                backup_count=2,
            ),
            self.directory,
        )
        logger = logging.getLogger("osyn.rotation")

        for index in range(20):
            logger.warning("ligne %02d %s", index, "x" * 40)
        shutdown_logging()

        self.assertTrue((self.directory / "rotation" / "osyn.log").is_file())
        self.assertTrue((self.directory / "rotation" / "osyn.log.1").is_file())

    def test_disabled_file_logging_does_not_create_directory(self):
        configure_logging(
            LoggingSettings(file_enabled=False),
            self.directory / "unused",
        )

        self.assertFalse((self.directory / "unused").exists())

    def test_reconfiguration_does_not_duplicate_handlers(self):
        settings = LoggingSettings(file_enabled=False)

        first_logger = configure_logging(settings, self.directory)
        first_handler = first_logger.handlers[0]
        second_logger = configure_logging(settings, self.directory)

        self.assertIs(first_logger, second_logger)
        self.assertEqual(len(second_logger.handlers), 1)
        self.assertIsNot(second_logger.handlers[0], first_handler)

    @patch("app.core.logging_setup.Path.mkdir", side_effect=OSError("lecture seule"))
    def test_file_failure_falls_back_to_console(self, _mock_mkdir):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            logger = configure_logging(
                LoggingSettings(console_enabled=False, file_enabled=True),
                self.directory,
            )

        self.assertEqual(len(logger.handlers), 1)
        self.assertIs(type(logger.handlers[0]), logging.StreamHandler)
        self.assertIn("Journal fichier indisponible", stderr.getvalue())

    def test_uses_rotating_file_handler(self):
        logger = configure_logging(
            LoggingSettings(console_enabled=False),
            self.directory,
        )

        self.assertTrue(
            any(isinstance(handler, RotatingFileHandler) for handler in logger.handlers)
        )

    def test_normal_cli_launch_writes_real_startup_events(self):
        log_directory = self.directory / "cli-logs"
        config_path = self.directory / "osyn.toml"
        config_path.write_text(
            f"""
[logging]
console_enabled = false
file_enabled = true
directory = "{log_directory.as_posix()}"

[hardware]
discovery_enabled = false
""",
            encoding="utf-8",
        )

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            exit_code = main(["--config", str(config_path), "config"])
        shutdown_logging()
        content = (log_directory / "osyn.log").read_text(encoding="utf-8")

        self.assertEqual(exit_code, 0)
        self.assertIn("Demarrage OSYN", content)
        self.assertIn("Configuration chargee", content)


if __name__ == "__main__":
    unittest.main()
