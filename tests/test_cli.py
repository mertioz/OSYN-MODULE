import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from app.core.logging_setup import shutdown_logging
from app.main import main
from app.ui.launcher import UIUnavailableError


class CLITests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.config_path = Path(self.temporary_directory.name) / "osyn.toml"
        self.database_path = Path(self.temporary_directory.name) / "runtime.db"
        self.config_path.write_text(
            f"""
device_name = "OSYN-CLI-TEST"

[logging]
console_enabled = false
file_enabled = false

[hardware]
discovery_enabled = false

[runtime]
database_path = "{self.database_path.as_posix()}"
max_workers = 1
queue_capacity = 4
event_capacity = 20
job_retention = 50
event_retention = 100
""",
            encoding="utf-8",
        )

    def tearDown(self):
        shutdown_logging()

    def run_cli(self, *arguments: str):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            exit_code = main(["--config", str(self.config_path), *arguments])
        return exit_code, stdout.getvalue(), stderr.getvalue()

    def test_no_argument_preserves_human_system_display(self):
        exit_code, output, error = self.run_cli()

        self.assertEqual(exit_code, 0)
        self.assertTrue(output.startswith("=== OSYN MODULE V1 ==="))
        self.assertIn("[SYSTEM]", output)
        self.assertIn("[HEALTH]", output)
        self.assertIn("Status        : OSYN core OK", output)
        self.assertEqual(error, "")

    def test_status_command_has_module_summary(self):
        exit_code, output, _error = self.run_cli("status")

        self.assertEqual(exit_code, 0)
        self.assertIn("=== OSYN STATUS ===", output)
        self.assertIn("Total         : 5", output)

    def test_modules_command_lists_every_placeholder(self):
        exit_code, output, _error = self.run_cli("modules")

        self.assertEqual(exit_code, 0)
        for identifier in ("pico", "proxmark", "subghz", "infrared", "ibutton"):
            self.assertIn(identifier, output)
        self.assertNotIn("[AVAILABLE]", output)

    def test_config_command_shows_effective_device_name(self):
        exit_code, output, _error = self.run_cli("config")

        self.assertEqual(exit_code, 0)
        self.assertIn("OSYN-CLI-TEST", output)
        self.assertIn("Fichier       : False", output)

    def test_doctor_command_aggregates_all_sections(self):
        exit_code, output, _error = self.run_cli("doctor")

        self.assertEqual(exit_code, 0)
        self.assertIn("=== OSYN DOCTOR ===", output)
        self.assertIn("=== CONFIGURATION OSYN ===", output)
        self.assertIn("=== MODULES OSYN ===", output)
        self.assertIn("Diagnostic global", output)

    def test_all_json_commands_emit_valid_json_only(self):
        for command in (
            "status",
            "modules",
            "hardware",
            "config",
            "doctor",
            "jobs",
            "events",
            "runtime",
            "network",
        ):
            with self.subTest(command=command):
                exit_code, output, error = self.run_cli(command, "--json")

                self.assertEqual(exit_code, 0)
                self.assertIsInstance(json.loads(output), dict)
                self.assertTrue(output.lstrip().startswith("{"))
                self.assertEqual(error, "")

    def test_modules_json_contains_five_non_available_modules(self):
        _exit_code, output, _error = self.run_cli("modules", "--json")

        payload = json.loads(output)

        self.assertEqual(payload["summary"]["total"], 5)
        self.assertEqual(
            {module["status"] for module in payload["modules"]}, {"DISABLED"}
        )

    def test_doctor_json_contains_configuration_and_health(self):
        _exit_code, output, _error = self.run_cli("doctor", "--json")

        payload = json.loads(output)

        self.assertEqual(payload["configuration"]["device_name"], "OSYN-CLI-TEST")
        self.assertIn("health", payload)
        self.assertIn("hardware", payload)
        self.assertIn("modules", payload)
        self.assertEqual(payload["runtime"]["storage"]["status"], "AVAILABLE")
        self.assertFalse(payload["runtime"]["simulation"]["enabled"])

    def test_hardware_command_displays_passive_inventory(self):
        exit_code, output, error = self.run_cli("hardware")

        self.assertEqual(exit_code, 0)
        self.assertIn("=== INVENTAIRE MATERIEL OSYN ===", output)
        self.assertIn("Etat          : DISABLED", output)
        self.assertIn("Ports serie   : 0", output)
        self.assertEqual(error, "")

    def test_hardware_json_is_valid_and_unpolluted(self):
        exit_code, output, error = self.run_cli("hardware", "--json")

        payload = json.loads(output)

        self.assertEqual(exit_code, 0)
        self.assertFalse(payload["inventory"]["discovery_enabled"])
        self.assertEqual(payload["summary"]["serial_ports"], 0)
        self.assertEqual(error, "")

    def test_invalid_config_returns_controlled_human_error(self):
        self.config_path.write_text("[invalid\n", encoding="utf-8")

        exit_code, output, error = self.run_cli("status")

        self.assertEqual(exit_code, 2)
        self.assertEqual(output, "")
        self.assertIn("Erreur de configuration", error)

    def test_invalid_config_in_json_mode_stays_valid_json(self):
        self.config_path.write_text("[invalid\n", encoding="utf-8")

        exit_code, output, error = self.run_cli("doctor", "--json")

        self.assertEqual(exit_code, 2)
        self.assertEqual(json.loads(output)["error"]["type"], "configuration")
        self.assertEqual(error, "")

    def test_runtime_command_is_human_readable_and_simulation_is_off(self):
        exit_code, output, error = self.run_cli("runtime")

        self.assertEqual(exit_code, 0)
        self.assertIn("=== RUNTIME OSYN ===", output)
        self.assertIn("Stockage      : AVAILABLE (sqlite)", output)
        self.assertIn("Simulation    : DISABLED", output)
        self.assertEqual(error, "")

    def test_network_command_is_safe_when_system_backends_are_absent(self):
        exit_code, output, error = self.run_cli("network")

        self.assertEqual(exit_code, 0)
        self.assertIn("=== CENTRE RESEAU OSYN ===", output)
        self.assertIn("Wi-Fi", output)
        self.assertIn("Bluetooth", output)
        self.assertEqual(error, "")

    @patch("app.network.networkmanager.NetworkManagerBackend.scan_wifi")
    @patch(
        "app.network.networkmanager.NetworkManagerBackend.status",
        return_value={
            "status": "AVAILABLE",
            "wifi": {"available": True, "interfaces": [], "saved": []},
            "lan": {"available": False, "interfaces": [], "profiles": []},
        },
    )
    @patch(
        "app.network.bluez.BlueZBackend.status",
        return_value={"status": "UNAVAILABLE", "devices": []},
    )
    def test_network_json_fresh_process_is_passive(
        self,
        _bluez_status,
        _network_status,
        scan_wifi,
    ):
        exit_code, output, error = self.run_cli("network", "--json")

        payload = json.loads(output)
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["wifi"]["access_points"], [])
        scan_wifi.assert_not_called()
        self.assertEqual(error, "")

    def test_simulation_success_json_is_explicit_and_clean(self):
        exit_code, output, error = self.run_cli("simulate", "success", "--json")

        payload = json.loads(output)

        self.assertEqual(exit_code, 0)
        self.assertTrue(payload["simulation"])
        self.assertEqual(payload["label"], "SIMULATION - AUCUN MATERIEL")
        self.assertEqual(payload["job"]["state"], "SUCCEEDED")
        self.assertEqual(payload["job"]["resources"], [])
        self.assertEqual(error, "")

    def test_simulation_progress_and_cancellation_scenarios(self):
        for scenario, state in (("progress", "SUCCEEDED"), ("cancellation", "CANCELLED")):
            with self.subTest(scenario=scenario):
                exit_code, output, error = self.run_cli(
                    "simulate", scenario, "--json"
                )
                self.assertEqual(exit_code, 0)
                self.assertEqual(json.loads(output)["job"]["state"], state)
                self.assertEqual(error, "")

    def test_simulation_failure_returns_nonzero_with_structured_job(self):
        exit_code, output, error = self.run_cli("simulate", "failure", "--json")

        payload = json.loads(output)

        self.assertEqual(exit_code, 1)
        self.assertEqual(payload["job"]["state"], "FAILED")
        self.assertEqual(payload["job"]["error"]["type"], "DemoFailure")
        self.assertEqual(error, "")

    def test_jobs_and_events_read_persisted_demo_history(self):
        self.run_cli("simulate", "success", "--json")

        jobs_code, jobs_output, jobs_error = self.run_cli("jobs", "--json")
        events_code, events_output, events_error = self.run_cli("events", "--json")
        jobs = json.loads(jobs_output)
        events = json.loads(events_output)

        self.assertEqual(jobs_code, 0)
        self.assertEqual(jobs["jobs"][0]["name"], "simulation.success")
        self.assertEqual(events_code, 0)
        self.assertIn("job.succeeded", {event["type"] for event in events["events"]})
        self.assertNotIn("job.progress", {event["type"] for event in events["events"]})
        self.assertEqual(jobs_error, "")
        self.assertEqual(events_error, "")

    def test_category_purge_is_explicit_and_json_serializable(self):
        self.run_cli("simulate", "success", "--json")

        jobs_code, jobs_output, _error = self.run_cli("jobs", "--purge", "--json")
        events_code, events_output, _error = self.run_cli(
            "events", "--purge", "--json"
        )

        self.assertEqual(jobs_code, 0)
        self.assertEqual(json.loads(jobs_output)["purged"], 1)
        self.assertEqual(events_code, 0)
        self.assertGreaterEqual(json.loads(events_output)["purged"], 3)

    def test_runtime_list_limit_is_validated_by_parser(self):
        with self.assertRaises(SystemExit):
            self.run_cli("jobs", "--limit", "0")

    @patch("app.ui.launcher.launch_ui", return_value=0)
    def test_ui_command_forwards_windowed_development_options(self, launch_ui):
        exit_code, output, error = self.run_cli(
            "ui",
            "--simulation",
            "--fullscreen",
            "--hide-cursor",
            "--refresh-ms",
            "750",
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(output, "")
        self.assertEqual(error, "")
        _config = launch_ui.call_args.args[0]
        self.assertEqual(_config.device_name, "OSYN-CLI-TEST")
        self.assertEqual(
            launch_ui.call_args.kwargs,
            {
                "fullscreen": True,
                "appliance": False,
                "simulation": True,
                "hide_cursor": True,
                "refresh_ms": 750,
            },
        )

    @patch(
        "app.ui.launcher.launch_ui",
        side_effect=UIUnavailableError("aucun affichage"),
    )
    def test_ui_command_fails_cleanly_without_graphical_environment(self, _launch_ui):
        exit_code, output, error = self.run_cli("ui")

        self.assertEqual(exit_code, 2)
        self.assertEqual(output, "")
        self.assertIn("Interface indisponible", error)
        self.assertIn("aucun affichage", error)

    def test_ui_refresh_interval_is_bounded(self):
        with self.assertRaises(SystemExit):
            self.run_cli("ui", "--refresh-ms", "100")


if __name__ == "__main__":
    unittest.main()
