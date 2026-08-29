import unittest
from datetime import datetime, timezone

from app.ui.design import status_visual
from app.ui.viewmodels import build_ui_snapshot, format_bytes, format_timestamp


def sample_payloads(simulation=True):
    status = {
        "application": {
            "device_name": "OSYN-UI",
            "status": "AVAILABLE",
        },
        "system": {
            "Hostname": "osyn-test",
            "Python": "3.13.7",
            "Systeme": "Windows Test",
            "Machine": "AMD64",
        },
        "health": {
            "temperature": "temp=42.0'C",
            "throttled": "throttled=0x0",
            "disk_free_gb": 51.2,
            "ram_total_mb": 512.0,
            "ram_available_mb": 256.0,
        },
    }
    modules = {
        "modules": [
            {
                "identifier": state.lower(),
                "display_name": state.title(),
                "description": f"Module {state}",
                "status": state,
                "message": f"Etat {state}",
            }
            for state in (
                "AVAILABLE",
                "UNKNOWN",
                "UNAVAILABLE",
                "DISABLED",
                "ERROR",
            )
        ]
    }
    runtime = {
        "status": "AVAILABLE",
        "jobs": {
            "workers": 2,
            "workers_alive": 2,
            "running": 1,
            "queued": 2,
        },
        "storage": {
            "status": "AVAILABLE",
            "backend": "sqlite",
            "schema_version": 1,
            "size_bytes": 1_048_576,
        },
        "simulation": {
            "enabled": simulation,
            "label": "SIMULATION - AUCUN MATERIEL" if simulation else "DISABLED",
        },
    }
    jobs = {
        "jobs": [
            {
                "id": "1234567890abcdef",
                "name": "simulation.progress",
                "state": "RUNNING",
                "simulation": True,
                "resources": [],
                "created_at": "2026-08-28T10:00:00.000Z",
                "finished_at": None,
                "progress": {"percent": 40.0, "message": "Etape 2/5"},
                "error": None,
            },
            {
                "id": "failed-job",
                "name": "job.failure",
                "state": "FAILED",
                "simulation": False,
                "resources": ["pico"],
                "created_at": "2026-08-28T09:00:00.000Z",
                "finished_at": "2026-08-28T09:01:00.000Z",
                "progress": None,
                "error": {"message": "Echec structure"},
            },
        ]
    }
    events = {
        "events": [
            {
                "id": "event-1",
                "type": "job.started",
                "source": "jobs",
                "occurred_at": "2026-08-28T10:00:00.000Z",
                "simulation": True,
                "payload": {
                    "name": "simulation.progress",
                    "state": "RUNNING",
                },
            }
        ]
    }
    config = {
        "device_name": "OSYN-UI",
        "hardware": {"discovery_enabled": False},
    }
    return status, modules, runtime, jobs, events, config


def build_sample_snapshot(simulation=True):
    status, modules, runtime, jobs, events, config = sample_payloads(simulation)
    return build_ui_snapshot(
        status_payload=status,
        modules_payload=modules,
        runtime_payload=runtime,
        jobs_payload=jobs,
        events_payload=events,
        config_payload=config,
        now=datetime(2026, 8, 28, 12, 34, 56, tzinfo=timezone.utc),
    )


class StatusStyleTests(unittest.TestCase):
    def test_required_module_states_have_distinct_styles(self):
        states = ("AVAILABLE", "UNKNOWN", "UNAVAILABLE", "DISABLED", "ERROR")
        visuals = [status_visual(state) for state in states]

        self.assertEqual([visual.key for visual in visuals], list(states))
        self.assertEqual(len({visual.foreground for visual in visuals}), len(states))

    def test_job_and_simulation_states_are_supported(self):
        for state in ("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED", "SIMULATION"):
            with self.subTest(state=state):
                self.assertEqual(status_visual(state).key, state)

    def test_unknown_style_falls_back_safely(self):
        self.assertEqual(status_visual("future-state").key, "UNKNOWN")
        self.assertEqual(status_visual(None).label, "INCONNU")


class FormattingTests(unittest.TestCase):
    def test_timestamp_is_compact_and_human_readable(self):
        formatted = format_timestamp("2026-08-28T10:05:06.000Z")
        expected_time = datetime(2026, 8, 28, 10, 5, 6, tzinfo=timezone.utc).astimezone().strftime("%H:%M:%S")

        self.assertIn("28/08", formatted)
        self.assertIn(expected_time, formatted)

    def test_invalid_timestamp_is_preserved_and_missing_is_explicit(self):
        self.assertEqual(format_timestamp("not-a-date"), "not-a-date")
        self.assertEqual(format_timestamp(None), "Horodatage indisponible")

    def test_byte_formatting_is_bounded_and_portable(self):
        self.assertEqual(format_bytes(0), "0 o")
        self.assertEqual(format_bytes(1_048_576), "1.0 Mio")
        self.assertEqual(format_bytes(-1), "Indisponible")


class ViewModelTests(unittest.TestCase):
    def test_dashboard_combines_application_runtime_jobs_and_health(self):
        snapshot = build_sample_snapshot()

        self.assertEqual(snapshot.device_name, "OSYN-UI")
        self.assertEqual(snapshot.dashboard.core_status, "AVAILABLE")
        self.assertEqual(snapshot.dashboard.runtime_status, "AVAILABLE")
        self.assertEqual([metric.value for metric in snapshot.dashboard.metrics], ["DISPONIBLE", "1 / 5", "1", "2"])
        expected_time = datetime(2026, 8, 28, 12, 34, 56, tzinfo=timezone.utc).astimezone().strftime("%H:%M:%S")
        self.assertEqual(snapshot.generated_at, expected_time)

    def test_all_module_states_remain_distinguishable(self):
        snapshot = build_sample_snapshot()

        self.assertEqual(
            [module.status for module in snapshot.modules],
            ["AVAILABLE", "UNKNOWN", "UNAVAILABLE", "DISABLED", "ERROR"],
        )
        counts = {row.label: row.value for row in snapshot.dashboard.module_counts}
        self.assertEqual(set(counts.values()), {"1"})

    def test_job_view_preserves_progress_errors_resources_and_simulation(self):
        running, failed = build_sample_snapshot().jobs

        self.assertTrue(running.simulation)
        self.assertEqual(running.short_id, "12345678")
        self.assertEqual(running.progress_percent, 40.0)
        self.assertEqual(failed.resources, "pico")
        self.assertEqual(failed.error, "Echec structure")

    def test_network_backend_error_context_is_visible_in_job_view(self):
        payloads = list(sample_payloads())
        payloads[3]["jobs"][0]["state"] = "FAILED"
        payloads[3]["jobs"][0]["error"] = {
            "code": "PRIVILEGE_DENIED",
            "message": "Operation not permitted",
            "details": {
                "backend": "BlueZ",
                "operation": "controller.rfkill_unblock",
                "retryable": False,
            },
        }

        snapshot = build_ui_snapshot(
            status_payload=payloads[0],
            modules_payload=payloads[1],
            runtime_payload=payloads[2],
            jobs_payload=payloads[3],
            events_payload=payloads[4],
            config_payload=payloads[5],
        )

        self.assertEqual(
            snapshot.jobs[0].error,
            "PRIVILEGE_DENIED · BlueZ · controller.rfkill_unblock · Operation not permitted",
        )

    def test_event_view_clearly_marks_simulation(self):
        event = build_sample_snapshot().events[0]

        self.assertTrue(event.simulation)
        self.assertEqual(event.summary, "simulation.progress · EN COURS")

    def test_system_panels_use_existing_diagnostics(self):
        panels = build_sample_snapshot().system_panels

        self.assertEqual([panel.title for panel in panels], ["Appareil", "Santé", "Runtime & stockage", "Interface"])
        runtime_rows = {row.label: row.value for row in panels[2].rows}
        self.assertEqual(runtime_rows["Backend"], "sqlite")
        self.assertEqual(runtime_rows["Taille base"], "1.0 Mio")

    def test_simulation_disabled_is_not_mislabeled(self):
        snapshot = build_sample_snapshot(simulation=False)

        self.assertFalse(snapshot.simulation_enabled)
        self.assertEqual(snapshot.dashboard.simulation_label, "Simulation désactivée")

    def test_missing_payloads_produce_safe_empty_view(self):
        snapshot = build_ui_snapshot(
            status_payload={},
            modules_payload={},
            runtime_payload={},
            jobs_payload={},
            events_payload={},
            config_payload={},
        )

        self.assertEqual(snapshot.device_name, "OSYN")
        self.assertEqual(snapshot.dashboard.core_status, "UNKNOWN")
        self.assertEqual(snapshot.modules, ())
        self.assertEqual(snapshot.jobs, ())
        self.assertEqual(snapshot.events, ())
        self.assertFalse(snapshot.usb.available)
        self.assertFalse(snapshot.battery.available)
        self.assertEqual(snapshot.battery.display, "BAT —")

    def test_invalid_battery_percentage_is_not_displayed(self):
        status, modules, runtime, jobs, events, config = sample_payloads()

        snapshot = build_ui_snapshot(
            status_payload=status,
            modules_payload=modules,
            runtime_payload=runtime,
            jobs_payload=jobs,
            events_payload=events,
            config_payload=config,
            battery_payload={"available": True, "percentage": 140, "source": "BAT0"},
        )

        self.assertFalse(snapshot.battery.available)
        self.assertEqual(snapshot.battery.display, "BAT —")

    def test_health_error_becomes_visible_error_row(self):
        payloads = list(sample_payloads())
        payloads[0] = dict(payloads[0])
        payloads[0]["health"] = {
            "error": {"type": "OSError", "message": "health unavailable"}
        }

        snapshot = build_ui_snapshot(
            status_payload=payloads[0],
            modules_payload=payloads[1],
            runtime_payload=payloads[2],
            jobs_payload=payloads[3],
            events_payload=payloads[4],
            config_payload=payloads[5],
        )

        self.assertEqual(snapshot.dashboard.health[0].status, "ERROR")
        self.assertIn("health unavailable", snapshot.dashboard.health[0].value)


if __name__ == "__main__":
    unittest.main()
