import logging
import unittest
from unittest.mock import patch

from app.configuration import RuntimeSettings
from app.network.controller import NetworkActionController
from app.network.errors import NetworkBackendError
from app.network.models import (
    BluetoothController,
    BluetoothDevice,
    BluetoothPairingConfirmation,
    BluetoothPairingRequest,
    PairingMode,
    SecretText,
    WifiAccessPoint,
)
from app.network.service import NetworkService
from app.runtime.models import JobState
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore


class FakeNetworkManager:
    def __init__(self):
        self.password_seen = None
        self.fail_status = None
        self.wifi_enabled = True

    def status(self):
        if self.fail_status:
            raise self.fail_status
        return {
            "status": "AVAILABLE",
            "wifi": {
                "available": True,
                "radio_enabled": self.wifi_enabled,
                "interfaces": [],
                "saved": [],
            },
            "lan": {"available": False, "interfaces": [], "profiles": []},
        }

    def scan_wifi(self):
        return (
            WifiAccessPoint("Home", "AA:BB:CC:DD:EE:FF", 90, 2412, 1, "2.4 GHz", "WPA2"),
        )

    def set_wifi_enabled(self, enabled):
        self.wifi_enabled = enabled
        return {"operation": "wifi.radio.set", "enabled": enabled}

    def connect_wifi(self, **kwargs):
        password = kwargs["password"]
        self.password_seen = password.reveal() if password else None
        return {"operation": "wifi.connect", "status": "CONNECTED", "ssid": kwargs["ssid"]}

    def disconnect(self, interface):
        return {"operation": "wifi.disconnect", "interface": interface}

    def activate_profile(self, profile_uuid, interface):
        return {"operation": "activate", "uuid": profile_uuid, "interface": interface}

    def forget_profile(self, profile_uuid):
        return {"operation": "forget", "uuid": profile_uuid}

    def configure_ethernet(self, **kwargs):
        return {"operation": "lan", "name": kwargs["profile_name"]}


class FakeBlueZ:
    def status(self):
        return {
            "status": "AVAILABLE",
            "controller": BluetoothController(
                "B8:27:EB:11:22:33", "OSYN", True, False, True, False
            ).to_dict(),
            "devices": [],
        }

    def scan(self, duration):
        return (BluetoothDevice("11:22:33:44:55:66", "Headphones", -50, "CLASSIC"),)

    def set_powered(self, powered):
        return {"operation": "power", "powered": powered}

    def unblock_soft(self):
        return {"operation": "rfkill_unblock", "status": "UNBLOCKED"}

    def pair(self, request):
        return {"operation": "pair", "address": request.address}

    def trust(self, address, trusted):
        return {"operation": "trust", "trusted": trusted}

    def connect(self, address, connected):
        return {"operation": "connect", "connected": connected}

    def remove(self, address):
        return {"operation": "remove", "address": address}


class NetworkServiceTests(unittest.TestCase):
    def setUp(self):
        self.runtime = RuntimeService(
            RuntimeSettings(max_workers=2, queue_capacity=8),
            store=MemoryStore(),
        )
        self.addCleanup(self.runtime.close)
        self.network_manager = FakeNetworkManager()
        self.service = NetworkService(
            self.runtime,
            network_manager=self.network_manager,
            bluez=FakeBlueZ(),
        )

    def wait(self, record):
        return self.runtime.jobs_manager.wait(record.id, timeout=3)

    def test_scans_run_as_runtime_jobs_and_results_stay_in_memory(self):
        wifi = self.wait(self.service.submit_wifi_scan())
        bluetooth = self.wait(self.service.submit_bluetooth_scan(3))
        snapshot = self.service.snapshot()

        self.assertEqual(wifi.state, JobState.SUCCEEDED)
        self.assertEqual(bluetooth.state, JobState.SUCCEEDED)
        self.assertEqual(snapshot["wifi"]["access_points"][0]["ssid"], "Home")
        self.assertEqual(snapshot["bluetooth"]["devices"][0]["name"], "Headphones")
        persisted = self.runtime.store.list_jobs(10)
        self.assertTrue(all("access_points" not in str(item.result) for item in persisted))

    def test_snapshot_is_non_scanning_until_explicit_wifi_job_completes(self):
        class CountingManager(FakeNetworkManager):
            def __init__(self):
                super().__init__()
                self.scan_calls = 0

            def scan_wifi(self):
                self.scan_calls += 1
                return super().scan_wifi()

        manager = CountingManager()
        service = NetworkService(
            self.runtime,
            network_manager=manager,
            bluez=FakeBlueZ(),
        )

        initial = service.snapshot()
        self.assertEqual(manager.scan_calls, 0)
        self.assertEqual(initial["wifi"]["access_points"], [])

        scan = self.wait(service.submit_wifi_scan())
        updated = service.snapshot()
        self.assertEqual(scan.state, JobState.SUCCEEDED)
        self.assertEqual(scan.result["count"], 1)
        self.assertEqual(manager.scan_calls, 1)
        self.assertEqual(updated["wifi"]["access_points"][0]["ssid"], "Home")

    def test_wifi_radio_action_requires_confirmation_and_refreshes_state(self):
        with self.assertRaises(ValueError):
            self.service.submit_wifi_power(False, acknowledge_disconnect=False)

        disabled = self.wait(
            self.service.submit_wifi_power(False, acknowledge_disconnect=True)
        )
        snapshot = self.service.snapshot()

        self.assertEqual(disabled.state, JobState.SUCCEEDED)
        self.assertFalse(snapshot["wifi"]["radio_enabled"])

    def test_snapshot_reconciles_scan_cache_with_current_wifi_after_switch(self):
        class SwitchingManager(FakeNetworkManager):
            def __init__(self):
                super().__init__()
                self.current_ssid = "Maintenance"
                self.current_bssid = "AA:BB:CC:DD:EE:01"
                self.current_ip = "192.0.2.10/24"

            def status(self):
                return {
                    "status": "AVAILABLE",
                    "wifi": {
                        "available": True,
                        "interfaces": [
                            {
                                "name": "wlan0",
                                "type": "wifi",
                                "state": "connected",
                                "connection": self.current_ssid,
                                "ipv4": [self.current_ip],
                            }
                        ],
                        "saved": [],
                        "current": {
                            "ssid": self.current_ssid,
                            "bssid": self.current_bssid,
                            "signal": 80,
                            "frequency_mhz": 2437,
                            "channel": 6,
                            "band": "2.4 GHz",
                            "security": "WPA2",
                            "active": True,
                        },
                    },
                    "lan": {"available": False, "interfaces": [], "profiles": []},
                }

            def scan_wifi(self):
                return (
                    WifiAccessPoint(
                        "Maintenance",
                        "AA:BB:CC:DD:EE:01",
                        90,
                        2437,
                        6,
                        "2.4 GHz",
                        "WPA2",
                        active=True,
                    ),
                    WifiAccessPoint(
                        "OSYN-M45-TEST",
                        "AA:BB:CC:DD:EE:02",
                        80,
                        5180,
                        36,
                        "5 GHz",
                        "WPA2 WPA3",
                    ),
                )

        manager = SwitchingManager()
        service = NetworkService(
            self.runtime,
            network_manager=manager,
            bluez=FakeBlueZ(),
        )
        self.wait(service.submit_wifi_scan())
        manager.current_ssid = "OSYN-M45-TEST"
        manager.current_bssid = "AA:BB:CC:DD:EE:02"
        manager.current_ip = "192.0.2.20/24"

        snapshot = service.snapshot()

        access_points = snapshot["wifi"]["access_points"]
        self.assertFalse(access_points[0]["active"])
        self.assertTrue(access_points[1]["active"])
        self.assertEqual(snapshot["wifi"]["current"]["ssid"], "OSYN-M45-TEST")
        self.assertEqual(
            snapshot["wifi"]["interfaces"][0]["ipv4"],
            ["192.0.2.20/24"],
        )

    def test_wifi_password_is_not_in_job_event_store_or_logs(self):
        password = "never-persist-this-password"
        with self.assertLogs("osyn.network", logging.INFO) as logs:
            job = self.wait(
                self.service.submit_wifi_connect(
                    ssid="Home",
                    bssid="AA:BB:CC:DD:EE:FF",
                    interface="wlan0",
                    security="WPA2",
                    password=password,
                    acknowledge_disconnect=True,
                )
            )

        serialized = str(job.to_dict())
        serialized += str([item.to_dict() for item in self.runtime.store.list_jobs(10)])
        serialized += str([item.to_dict() for item in self.runtime.store.list_events(30)])
        serialized += "\n".join(logs.output)
        self.assertEqual(self.network_manager.password_seen, password)
        self.assertNotIn(password, serialized)

    def test_pairing_secret_is_cleared_when_job_submission_is_rejected(self):
        secret = SecretText("0420")
        request = BluetoothPairingRequest(
            "11:22:33:44:55:66",
            PairingMode.PIN,
            True,
            secret,
        )

        with patch.object(
            self.service,
            "_submit_action",
            side_effect=RuntimeError("Bluetooth occupé"),
        ):
            with self.assertRaises(RuntimeError):
                self.service.submit_bluetooth_pair(request)

        self.assertEqual(secret.reveal(), "")

    def test_disruptive_actions_require_explicit_confirmation(self):
        with self.assertRaises(ValueError):
            self.service.submit_wifi_disconnect("wlan0", acknowledge_disconnect=False)
        with self.assertRaises(ValueError):
            self.service.submit_lan_profile(
                interface="enx1",
                profile_name="LAN",
                method="auto",
                acknowledge_disconnect=False,
            )
        self.assertEqual(self.runtime.list_jobs()["summary"]["total"], 0)

    def test_backend_failure_becomes_structured_failed_job(self):
        class FailingManager(FakeNetworkManager):
            def scan_wifi(self):
                raise NetworkBackendError(
                    "TIMEOUT", "NetworkManager", "wifi.scan", "scan expired", True
                )

        service = NetworkService(
            self.runtime,
            network_manager=FailingManager(),
            bluez=FakeBlueZ(),
        )

        job = self.wait(service.submit_wifi_scan())

        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error.code, "TIMEOUT")
        self.assertEqual(job.error.error_type, "NetworkBackendError")
        self.assertEqual(job.error.details["backend"], "NetworkManager")
        self.assertEqual(job.error.details["operation"], "wifi.scan")
        self.assertTrue(job.error.details["retryable"])
        self.assertNotIn("password", str(job.error.to_dict()).casefold())

    def test_bluetooth_actions_refresh_cached_device_state_and_remove_it(self):
        class StatefulBlueZ(FakeBlueZ):
            def __init__(self):
                self.device = BluetoothDevice(
                    "11:22:33:44:55:66",
                    "Headphones",
                    -50,
                    "CLASSIC",
                )

            def scan(self, duration):
                return (self.device,)

            def pair(self, request):
                self.device = BluetoothDevice(
                    self.device.address,
                    self.device.name,
                    paired=True,
                )
                return {
                    "operation": "bluetooth.pair",
                    "status": "PAIRED",
                    "address": request.address,
                }

            def trust(self, address, trusted):
                self.device = BluetoothDevice(
                    self.device.address,
                    self.device.name,
                    paired=True,
                    trusted=trusted,
                )
                return {"operation": "trust", "trusted": trusted}

            def connect(self, address, connected):
                self.device = BluetoothDevice(
                    self.device.address,
                    self.device.name,
                    paired=True,
                    trusted=self.device.trusted,
                    connected=connected,
                )
                return {"operation": "connect", "connected": connected}

            def info(self, address):
                return self.device

        bluez = StatefulBlueZ()
        service = NetworkService(
            self.runtime,
            network_manager=self.network_manager,
            bluez=bluez,
        )
        self.wait(service.submit_bluetooth_scan(3))
        self.wait(
            service.submit_bluetooth_pair(
                BluetoothPairingRequest(
                    bluez.device.address,
                    PairingMode.JUST_WORKS,
                    True,
                )
            )
        )
        self.assertTrue(service.snapshot()["bluetooth"]["devices"][0]["paired"])

        self.wait(service.submit_bluetooth_trust(bluez.device.address, True))
        self.assertTrue(service.snapshot()["bluetooth"]["devices"][0]["trusted"])
        self.wait(service.submit_bluetooth_trust(bluez.device.address, False))
        self.assertFalse(service.snapshot()["bluetooth"]["devices"][0]["trusted"])
        self.wait(service.submit_bluetooth_trust(bluez.device.address, True))
        self.wait(service.submit_bluetooth_connect(bluez.device.address, True))
        self.assertTrue(service.snapshot()["bluetooth"]["devices"][0]["connected"])
        self.wait(service.submit_bluetooth_connect(bluez.device.address, False))
        self.assertFalse(service.snapshot()["bluetooth"]["devices"][0]["connected"])
        self.wait(service.submit_bluetooth_connect(bluez.device.address, True))
        self.assertTrue(service.snapshot()["bluetooth"]["devices"][0]["connected"])
        self.wait(service.submit_bluetooth_remove(bluez.device.address))
        self.assertEqual(service.snapshot()["bluetooth"]["devices"], [])

    def test_authoritative_bluetooth_state_overrides_stale_scan_cache(self):
        class CurrentBlueZ(FakeBlueZ):
            def status(self):
                payload = super().status()
                payload["devices"] = [
                    BluetoothDevice(
                        "11:22:33:44:55:66",
                        "Headphones",
                        paired=True,
                        trusted=True,
                        connected=False,
                    ).to_dict()
                ]
                return payload

            def scan(self, duration):
                return (
                    BluetoothDevice(
                        "11:22:33:44:55:66",
                        "Headphones",
                        rssi=-44,
                        paired=True,
                        trusted=True,
                        connected=True,
                    ),
                )

        service = NetworkService(
            self.runtime,
            network_manager=self.network_manager,
            bluez=CurrentBlueZ(),
        )
        self.wait(service.submit_bluetooth_scan(3))

        device = service.snapshot()["bluetooth"]["devices"][0]

        self.assertFalse(device["connected"])
        self.assertEqual(device["rssi"], -44)

    def test_removed_bluetooth_device_stays_hidden_until_explicit_rescan(self):
        class StickyBlueZ(FakeBlueZ):
            def __init__(self):
                self.device = BluetoothDevice(
                    "11:22:33:44:55:66",
                    "Sticky headphones",
                    paired=False,
                )

            def status(self):
                payload = super().status()
                payload["devices"] = [self.device.to_dict()]
                return payload

            def scan(self, duration):
                return (self.device,)

        bluez = StickyBlueZ()
        service = NetworkService(
            self.runtime,
            network_manager=self.network_manager,
            bluez=bluez,
        )
        self.wait(service.submit_bluetooth_scan(3))
        self.wait(service.submit_bluetooth_remove(bluez.device.address))

        removed = service.snapshot()["bluetooth"]["devices"]

        self.assertEqual(removed, [])
        self.wait(service.submit_bluetooth_scan(3))
        rediscovered = service.snapshot()["bluetooth"]["devices"]
        self.assertEqual(len(rediscovered), 1)
        self.assertEqual(rediscovered[0]["address"], bluez.device.address)
        self.assertFalse(rediscovered[0]["paired"])

    def test_absent_backend_is_visible_without_crashing_snapshot(self):
        self.network_manager.fail_status = NetworkBackendError(
            "BACKEND_UNAVAILABLE",
            "NetworkManager",
            "status",
            "nmcli absent",
        )

        snapshot = self.service.snapshot()

        self.assertEqual(snapshot["wifi"]["access_points"], [])
        self.assertEqual(snapshot["lan"]["available"], False)
        self.assertEqual(snapshot["status"], "AVAILABLE")  # Bluetooth is still available.

    def test_controller_forwards_pairing_and_lan_actions(self):
        controller = NetworkActionController(self.service)
        paired = self.wait(
            controller.pair_bluetooth(
                "11:22:33:44:55:66",
                mode=PairingMode.JUST_WORKS.value,
                accepted=True,
            )
        )
        lan = self.wait(
            controller.configure_lan(
                interface="enx1",
                profile_name="OSYN LAN",
                method="auto",
                confirmed=True,
            )
        )
        unblock = self.wait(controller.unblock_bluetooth())
        wifi = self.wait(controller.set_wifi_power(False, confirmed=True))
        confirmation = BluetoothPairingConfirmation()
        confirmed = self.wait(
            controller.pair_bluetooth(
                "11:22:33:44:55:66",
                mode=PairingMode.CONFIRM.value,
                accepted=True,
                confirmation=confirmation,
            )
        )
        self.assertEqual(paired.state, JobState.SUCCEEDED)
        self.assertEqual(confirmed.state, JobState.SUCCEEDED)
        self.assertTrue(confirmation.closed)
        self.assertEqual(lan.state, JobState.SUCCEEDED)
        self.assertEqual(unblock.state, JobState.SUCCEEDED)
        self.assertEqual(wifi.state, JobState.SUCCEEDED)
        self.assertEqual(unblock.result["status"], "UNBLOCKED")


if __name__ == "__main__":
    unittest.main()
