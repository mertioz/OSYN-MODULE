import threading
import time
import unittest
from unittest.mock import Mock

from dataclasses import replace

from app.ui.controller import RefreshController, diff_snapshots
from app.ui.data import OSYNUIDataProvider
from tests.test_ui_viewmodels import build_sample_snapshot, sample_payloads


def wait_for_result(controller: RefreshController, timeout: float = 1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = controller.poll()
        if result is not None:
            return result
        time.sleep(0.005)
    raise AssertionError("aucun resultat de rafraichissement")


class RefreshControllerTests(unittest.TestCase):
    def test_snapshot_diff_reports_only_changed_sections(self):
        first = build_sample_snapshot(False)
        second = replace(first, generated_at="later")

        changes = diff_snapshots(first, second)

        self.assertEqual(changes.changed, frozenset({"generated_at"}))
        self.assertFalse(changes.has_any("network", "usb", "devices"))

    def test_refresh_runs_outside_calling_thread(self):
        caller = threading.get_ident()
        worker_identifiers = []

        def load():
            worker_identifiers.append(threading.get_ident())
            return build_sample_snapshot()

        with RefreshController(load) as controller:
            self.assertTrue(controller.request_refresh())
            result = wait_for_result(controller)

        self.assertTrue(result.succeeded)
        self.assertNotEqual(worker_identifiers[0], caller)

    def test_only_one_refresh_can_be_pending(self):
        release = threading.Event()

        def load():
            release.wait(1)
            return build_sample_snapshot()

        controller = RefreshController(load)
        self.addCleanup(controller.close)

        self.assertTrue(controller.request_refresh())
        self.assertFalse(controller.request_refresh())
        self.assertTrue(controller.pending)
        release.set()
        self.assertTrue(wait_for_result(controller).succeeded)

    def test_explicit_refresh_during_pending_load_is_coalesced_into_one_rerun(self):
        release = threading.Event()
        calls = []

        def load():
            calls.append(len(calls) + 1)
            if len(calls) == 1:
                release.wait(1)
            return build_sample_snapshot()

        invalidator = Mock()
        controller = RefreshController(load, invalidator=invalidator)
        self.addCleanup(controller.close)
        controller.request_refresh()
        self.assertFalse(controller.request_refresh(invalidate=True))
        release.set()
        deadline = time.monotonic() + 1
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.005)

        self.assertEqual(len(calls), 2)
        invalidator.assert_called_once_with()

    def test_loader_exception_is_normalized(self):
        def fail():
            raise OSError("diagnostic failure")

        with RefreshController(fail) as controller:
            controller.request_refresh()
            result = wait_for_result(controller)

        self.assertFalse(result.succeeded)
        self.assertIsNone(result.snapshot)
        self.assertEqual(result.error, "OSError: diagnostic failure")

    def test_invalid_loader_result_is_reported(self):
        with RefreshController(lambda: {}) as controller:
            controller.request_refresh()
            result = wait_for_result(controller)

        self.assertIn("UISnapshot", result.error)

    def test_close_prevents_future_refreshes(self):
        controller = RefreshController(build_sample_snapshot)
        controller.close()

        self.assertTrue(controller.closed)
        self.assertFalse(controller.request_refresh())

    def test_latest_completed_result_replaces_unread_result(self):
        snapshots = [build_sample_snapshot(False), build_sample_snapshot(True)]
        controller = RefreshController(lambda: snapshots.pop(0))
        self.addCleanup(controller.close)

        controller.request_refresh()
        deadline = time.monotonic() + 1
        while controller.pending and time.monotonic() < deadline:
            time.sleep(0.005)
        controller.request_refresh()
        deadline = time.monotonic() + 1
        while controller.pending and time.monotonic() < deadline:
            time.sleep(0.005)
        result = controller.poll()

        self.assertTrue(result.snapshot.simulation_enabled)


class DataProviderTests(unittest.TestCase):
    def test_stable_and_slow_metadata_are_cached_between_fast_ui_ticks(self):
        status, modules, runtime_health, jobs, events, config = sample_payloads()
        application = Mock()
        application.status.return_value = status
        application.modules.return_value = modules
        application.effective_config.return_value = config
        runtime = Mock()
        runtime.health.return_value = runtime_health
        runtime.list_jobs.return_value = jobs
        runtime.list_events.return_value = events
        network = Mock(return_value={})
        battery = Mock(return_value={})
        clock = [0.0]
        provider = OSYNUIDataProvider(
            application,
            runtime,
            network_provider=network,
            battery_provider=battery,
            monotonic=lambda: clock[0],
        )

        provider.load()
        clock[0] = 1.0
        provider.load()

        application.status.assert_called_once_with()
        application.modules.assert_called_once_with()
        application.effective_config.assert_called_once_with()
        network.assert_called_once_with()
        battery.assert_called_once_with()
        self.assertEqual(runtime.list_jobs.call_count, 2)

    def test_explicit_action_invalidation_refreshes_dynamic_providers(self):
        status, modules, runtime_health, jobs, events, config = sample_payloads()
        application = Mock()
        application.status.return_value = status
        application.modules.return_value = modules
        application.effective_config.return_value = config
        runtime = Mock()
        runtime.health.return_value = runtime_health
        runtime.list_jobs.return_value = jobs
        runtime.list_events.return_value = events
        network = Mock(return_value={})
        provider = OSYNUIDataProvider(
            application,
            runtime,
            network_provider=network,
            monotonic=lambda: 1.0,
        )

        provider.load()
        provider.invalidate_dynamic()
        provider.load()

        self.assertEqual(application.status.call_count, 2)
        self.assertEqual(network.call_count, 2)
    def test_provider_consumes_existing_public_apis(self):
        status, modules, runtime_health, jobs, events, config = sample_payloads()
        application = Mock()
        application.status.return_value = status
        application.modules.return_value = modules
        application.effective_config.return_value = config
        runtime = Mock()
        runtime.health.return_value = runtime_health
        runtime.list_jobs.return_value = jobs
        runtime.list_events.return_value = events
        provider = OSYNUIDataProvider(application, runtime, history_limit=7)

        snapshot = provider.load()

        self.assertEqual(snapshot.device_name, "OSYN-UI")
        application.status.assert_called_once_with()
        application.modules.assert_called_once_with()
        application.effective_config.assert_called_once_with()
        runtime.health.assert_called_once_with()
        runtime.list_jobs.assert_called_once_with(7)
        runtime.list_events.assert_called_once_with(7)

    def test_provider_rejects_unbounded_or_empty_history(self):
        with self.assertRaises(ValueError):
            OSYNUIDataProvider(Mock(), Mock(), history_limit=0)

    def test_provider_includes_optional_network_center_data(self):
        status, modules, runtime_health, jobs, events, config = sample_payloads()
        application = Mock()
        application.status.return_value = status
        application.modules.return_value = modules
        application.effective_config.return_value = config
        runtime = Mock()
        runtime.health.return_value = runtime_health
        runtime.list_jobs.return_value = jobs
        runtime.list_events.return_value = events
        network_provider = Mock(
            return_value={
                "status": "AVAILABLE",
                "wifi": {"available": True},
                "bluetooth": {"status": "UNAVAILABLE"},
                "lan": {"available": False},
            }
        )

        snapshot = OSYNUIDataProvider(
            application,
            runtime,
            network_provider=network_provider,
        ).load()

        self.assertTrue(snapshot.network.wifi_available)
        network_provider.assert_called_once_with()

    def test_provider_includes_passive_battery_data(self):
        status, modules, runtime_health, jobs, events, config = sample_payloads()
        application = Mock()
        application.status.return_value = status
        application.modules.return_value = modules
        application.effective_config.return_value = config
        runtime = Mock()
        runtime.health.return_value = runtime_health
        runtime.list_jobs.return_value = jobs
        runtime.list_events.return_value = events
        battery_provider = Mock(
            return_value={
                "available": True,
                "percentage": 81,
                "state": "DISCHARGING",
                "source": "BAT0",
            }
        )

        snapshot = OSYNUIDataProvider(
            application,
            runtime,
            battery_provider=battery_provider,
        ).load()

        self.assertEqual(snapshot.battery.display, "BAT 81%")
        battery_provider.assert_called_once_with()

    def test_provider_includes_passive_usb_center_data(self):
        status, modules, runtime_health, jobs, events, config = sample_payloads()
        application = Mock()
        application.status.return_value = status
        application.modules.return_value = modules
        application.effective_config.return_value = config
        runtime = Mock()
        runtime.health.return_value = runtime_health
        runtime.list_jobs.return_value = jobs
        runtime.list_events.return_value = events
        usb_provider = Mock(
            return_value={
                "status": "AVAILABLE",
                "available": True,
                "devices": [],
                "serial": {},
            }
        )

        snapshot = OSYNUIDataProvider(
            application,
            runtime,
            usb_provider=usb_provider,
        ).load()

        self.assertTrue(snapshot.usb.available)
        self.assertEqual(snapshot.usb.devices, ())
        usb_provider.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
