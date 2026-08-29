import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.ui.network_screen import NetworkScreen
from app.ui.network_viewmodels import NetworkInterfaceView, WifiAccessPointView


class NetworkUIScreenStateTests(unittest.TestCase):
    def bare_screen(self):
        screen = object.__new__(NetworkScreen)
        screen._message = Mock()
        screen.request_refresh = Mock(return_value=True)
        return screen

    def test_successful_action_requests_immediate_authoritative_refresh(self):
        screen = self.bare_screen()

        screen._call(lambda: SimpleNamespace(id="1234567890"), "Action soumise")

        screen.request_refresh.assert_called_once_with()
        self.assertIn("#12345678", screen._message.configure.call_args.kwargs["text"])

    @patch("app.ui.network_screen.DetailsDialog.show")
    def test_wifi_details_navigation_includes_active_ip_context(self, show):
        screen = self.bare_screen()
        access_point = WifiAccessPointView(
            ssid="OSYN",
            bssid="AA:BB:CC:DD:EE:FF",
            signal=90,
            frequency_mhz=2437,
            channel_band="Canal 6 · 2.4 GHz",
            security="WPA2",
            active=True,
            saved=True,
        )
        interface = NetworkInterfaceView(
            name="wlan0",
            state="connected",
            connection="OSYN",
            mac="11:22:33:44:55:66",
            ipv4="192.0.2.10/24",
            ipv6="fe80::1/64",
            gateway="192.0.2.1",
            dns="1.1.1.1",
            routes="0.0.0.0/0",
            ip_method="AUTO",
        )

        screen._wifi_details(access_point, interface)

        show.assert_called_once()
        serialized = repr(show.call_args.args[1:])
        self.assertIn("192.0.2.10/24", serialized)
        self.assertIn("2437 MHz", serialized)
        self.assertNotIn("password", serialized.casefold())


if __name__ == "__main__":
    unittest.main()
