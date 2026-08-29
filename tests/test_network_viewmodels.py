import unittest

from app.ui.network_viewmodels import (
    bluetooth_control_presentation,
    bluetooth_device_action,
    build_network_center_view,
    saved_network_action,
    wifi_access_point_action,
    wifi_control_presentation,
)


class NetworkViewModelTests(unittest.TestCase):
    def test_maps_wifi_bluetooth_and_dynamic_lan_data(self):
        view = build_network_center_view(
            {
                "status": "AVAILABLE",
                "wifi": {
                    "available": True,
                    "radio_enabled": True,
                    "interfaces": [
                        {
                            "name": "wlan0",
                            "state": "connected",
                            "connection": "Maison",
                            "mac": "AA:BB:CC:DD:EE:FF",
                            "ipv4": ["192.0.2.10/24"],
                            "dns": ["1.1.1.1"],
                        }
                    ],
                    "access_points": [
                        {
                            "ssid": "Maison",
                            "bssid": "11:22:33:44:55:66",
                            "signal": 88,
                            "channel": 1,
                            "band": "2.4 GHz",
                            "security": "WPA2",
                            "active": True,
                            "saved": True,
                        }
                    ],
                    "saved": [
                        {
                            "name": "Maison",
                            "uuid": "uuid-wifi",
                            "ssid": "Maison",
                            "interface": "wlan0",
                        }
                    ],
                },
                "bluetooth": {
                    "status": "AVAILABLE",
                    "controller": {
                        "name": "OSYN",
                        "address": "B8:27:EB:11:22:33",
                        "powered": True,
                    },
                    "devices": [
                        {
                            "name": "Capteur",
                            "address": "22:33:44:55:66:77",
                            "rssi": -60,
                            "type": "BLE",
                            "icon": "input-mouse",
                            "paired": True,
                            "trusted": True,
                            "connected": True,
                            "blocked": False,
                            "uuids": ["180f"],
                            "manufacturer_data": {"0x004c": "01"},
                            "service_data": {"180f": "64"},
                        }
                    ],
                },
                "lan": {
                    "available": True,
                    "interfaces": [
                        {
                            "name": "enx123",
                            "state": "connected",
                            "connection": "USB LAN",
                            "mac": "00:E0:4C:01:02:03",
                            "ipv4": ["198.51.100.2/24"],
                            "ipv6": ["fe80::1/64"],
                            "gateway4": "198.51.100.1",
                            "dns": ["9.9.9.9"],
                            "routes": ["0.0.0.0/0"],
                            "ip_method": "auto",
                        }
                    ],
                    "profiles": [],
                },
            }
        )

        self.assertEqual(view.access_points[0].signal, 88)
        self.assertEqual(view.current_wifi.bssid, "11:22:33:44:55:66")
        self.assertTrue(view.saved_wifi[0].active)
        self.assertEqual(view.bluetooth_devices[0].device_type, "BLE")
        self.assertIn("fabricant", view.bluetooth_devices[0].metadata)
        self.assertEqual(view.bluetooth_devices[0].icon, "input-mouse")
        self.assertEqual(view.bluetooth_devices[0].uuids, ("180f",))
        self.assertEqual(
            view.bluetooth_devices[0].manufacturer_data,
            (("0x004c", "01"),),
        )
        self.assertEqual(view.bluetooth_devices[0].service_data, (("180f", "64"),))
        self.assertEqual(view.lan_interfaces[0].name, "enx123")
        self.assertEqual(view.lan_interfaces[0].ip_method, "AUTO")
        self.assertEqual(view.bluetooth.state, "POWERED_ON")
        self.assertEqual(wifi_control_presentation(view).label, "CONNECTÉ")
        self.assertEqual(wifi_access_point_action(view.access_points[0]), "Connecté")
        self.assertEqual(saved_network_action(view.saved_wifi[0]), "Connecté")
        self.assertEqual(bluetooth_device_action(view.bluetooth_devices[0]), "Déconnecter")

    def test_wifi_enabled_disabled_and_connected_presentations(self):
        cases = (
            (False, None, "DÉSACTIVÉ", "Activer"),
            (True, None, "ACTIVÉ", "Désactiver"),
            (True, "connected", "CONNECTÉ", "Désactiver"),
        )
        for enabled, state, label, action in cases:
            with self.subTest(label=label):
                interfaces = [] if state is None else [{"name": "wlan0", "state": state}]
                view = build_network_center_view(
                    {
                        "wifi": {
                            "available": True,
                            "radio_enabled": enabled,
                            "interfaces": interfaces,
                        }
                    }
                )
                presentation = wifi_control_presentation(view)
                self.assertEqual(presentation.label, label)
                self.assertEqual(presentation.action, action)

    def test_maps_all_explicit_bluetooth_controller_states(self):
        cases = (
            ("POWERED_ON", True, True),
            ("POWERED_OFF", False, True),
            ("SOFT_BLOCKED", False, True),
            ("HARD_BLOCKED", False, True),
            ("UNAVAILABLE", False, False),
        )
        for state, powered, available in cases:
            with self.subTest(state=state):
                view = build_network_center_view(
                    {
                        "bluetooth": {
                            "status": "AVAILABLE" if state != "UNAVAILABLE" else "UNAVAILABLE",
                            "controller": {
                                "address": (
                                    "B8:27:EB:11:22:33"
                                    if state != "UNAVAILABLE"
                                    else None
                                ),
                                "powered": powered,
                                "state": state,
                                "soft_blocked": state == "SOFT_BLOCKED",
                                "hard_blocked": state == "HARD_BLOCKED",
                            },
                        }
                    }
                )

                self.assertEqual(view.bluetooth.state, state)
                self.assertEqual(view.bluetooth.powered, powered)
                self.assertEqual(view.bluetooth.available, available)
                self.assertEqual(
                    view.bluetooth.soft_blocked,
                    state == "SOFT_BLOCKED",
                )
                self.assertEqual(
                    view.bluetooth.hard_blocked,
                    state == "HARD_BLOCKED",
                )
                presentation = bluetooth_control_presentation(view.bluetooth)
                expected = {
                    "POWERED_ON": ("ACTIVÉ", "Éteindre"),
                    "POWERED_OFF": ("DÉSACTIVÉ", "Allumer"),
                    "SOFT_BLOCKED": ("BLOCAGE LOGICIEL", "Débloquer"),
                    "HARD_BLOCKED": ("BLOCAGE MATÉRIEL", None),
                    "UNAVAILABLE": ("INDISPONIBLE", None),
                }[state]
                self.assertEqual((presentation.label, presentation.action), expected)

    def test_absent_hardware_and_errors_have_clear_empty_state(self):
        view = build_network_center_view(
            {
                "status": "UNAVAILABLE",
                "wifi": {
                    "available": False,
                    "error": {"message": "nmcli absent"},
                },
                "bluetooth": {
                    "status": "UNAVAILABLE",
                    "error": {"message": "aucun controleur"},
                    "rfkill": {
                        "error": {
                            "code": "PRIVILEGE_DENIED",
                            "backend": "BlueZ",
                            "operation": "controller.rfkill_status",
                            "message": "acces /dev/rfkill refuse",
                        },
                    },
                },
                "lan": {"available": False},
            }
        )

        self.assertFalse(view.wifi_available)
        self.assertFalse(view.bluetooth.available)
        self.assertFalse(view.lan_available)
        self.assertEqual(view.access_points, ())
        self.assertEqual(
            view.errors,
            (
                "nmcli absent",
                "aucun controleur",
                "PRIVILEGE_DENIED · BlueZ · controller.rfkill_status · acces /dev/rfkill refuse",
            ),
        )

    def test_malformed_payload_is_bounded_and_safe(self):
        view = build_network_center_view(
            {
                "wifi": {"access_points": [{"signal": "bad"}]},
                "bluetooth": {"devices": [None]},
                "lan": {"interfaces": "not-a-list"},
            }
        )

        self.assertEqual(view.access_points[0].signal, 0)
        self.assertEqual(view.lan_interfaces, ())


if __name__ == "__main__":
    unittest.main()
