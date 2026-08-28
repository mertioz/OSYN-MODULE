import unittest

from app.network.command import CommandResult
from app.network.errors import NetworkBackendError
from app.network.models import NetworkInterface, SecretText
from app.network.networkmanager import (
    NetworkManagerBackend,
    parse_connection_profiles,
    parse_device_details,
    parse_device_status,
    parse_nmcli_records,
    parse_wifi_scan,
    split_nmcli_escaped,
)


class FakeRunner:
    def __init__(self, outputs=()):
        self.outputs = list(outputs)
        self.calls = []

    def run(self, args, **kwargs):
        self.calls.append((tuple(args), dict(kwargs)))
        if not self.outputs:
            return CommandResult("")
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return CommandResult(output)


class NetworkManagerParsingTests(unittest.TestCase):
    def test_escaped_terse_fields_preserve_ssid_and_bssid(self):
        fields = split_nmcli_escaped(
            r"*:Home\:Lab:AA\:BB\:CC\:DD\:EE\:FF:87:2412:1:WPA2"
        )

        self.assertEqual(fields[1], "Home:Lab")
        self.assertEqual(fields[2], "AA:BB:CC:DD:EE:FF")

    def test_wifi_scan_maps_signal_band_security_and_saved_state(self):
        results = parse_wifi_scan(
            "*:Home:AA\\:BB\\:CC\\:DD\\:EE\\:FF:87:2412:1:WPA2\n"
            ":Cafe:11\\:22\\:33\\:44\\:55\\:66:35:5180:36:--\n",
            ("Home",),
        )

        self.assertEqual(results[0].ssid, "Home")
        self.assertEqual(results[0].bssid, "AA:BB:CC:DD:EE:FF")
        self.assertEqual(results[0].band, "2.4 GHz")
        self.assertTrue(results[0].active)
        self.assertTrue(results[0].saved)
        self.assertEqual(results[1].security, "OPEN")
        self.assertEqual(results[1].band, "5 GHz")

    def test_multiline_profiles_include_wifi_and_lan_settings(self):
        output = (
            "connection.id:Maison\nconnection.uuid:11111111-1111-1111-1111-111111111111\n"
            "connection.type:802-11-wireless\nconnection.interface-name:wlan0\n"
            "connection.autoconnect:yes\n802-11-wireless.ssid:Maison\nipv4.method:auto\n\n"
            "connection.id:USB LAN\nconnection.uuid:22222222-2222-2222-2222-222222222222\n"
            "connection.type:802-3-ethernet\nconnection.interface-name:enx123\n"
            "connection.autoconnect:no\nipv4.method:manual\nipv4.addresses:192.0.2.5/24\n"
            "ipv4.gateway:192.0.2.1\nipv4.dns:1.1.1.1,9.9.9.9\n"
        )

        profiles = parse_connection_profiles(output)

        self.assertEqual(len(profiles), 2)
        self.assertEqual(profiles[0].ssid, "Maison")
        self.assertEqual(profiles[1].interface, "enx123")
        self.assertEqual(profiles[1].ipv4_method, "manual")
        self.assertEqual(profiles[1].dns, ("1.1.1.1", "9.9.9.9"))

    def test_device_status_and_details_do_not_assume_interface_names(self):
        interfaces = parse_device_status(
            "wlp2s0:wifi:connected:Maison\n"
            "enx00e04c:ethernet:disconnected:\nlo:loopback:connected:lo\n"
        )
        details = parse_device_details(
            interfaces[1],
            "GENERAL.DEVICE:enx00e04c\nGENERAL.STATE:disconnected\n"
            "GENERAL.HWADDR:00\\:E0\\:4C\\:00\\:00\\:01\n"
            "IP6.ADDRESS:fe80\\:\\:1/64\nIP6.ROUTE:fe80\\:\\:/64\n",
        )

        self.assertEqual(interfaces[0].name, "wlp2s0")
        self.assertEqual(interfaces[1].name, "enx00e04c")
        self.assertEqual(details.mac, "00:E0:4C:00:00:01")
        self.assertEqual(details.ipv6, ("fe80::1/64",))

    def test_record_parser_starts_new_profile_when_id_repeats(self):
        records = parse_nmcli_records(
            "connection.id:one\nconnection.uuid:a\n"
            "connection.id:two\nconnection.uuid:b\n"
        )
        self.assertEqual(len(records), 2)


class NetworkManagerActionTests(unittest.TestCase):
    def test_secured_wifi_secret_never_appears_in_argv(self):
        runner = FakeRunner(("added", "modified", "activated"))
        backend = NetworkManagerBackend(runner)
        secret = SecretText("dont-log-this")

        result = backend.connect_wifi(
            ssid="Maison",
            bssid="AA:BB:CC:DD:EE:FF",
            interface="wlan0",
            security="WPA2",
            password=secret,
        )

        all_args = " ".join(item for call, _kwargs in runner.calls for item in call)
        self.assertNotIn("dont-log-this", all_args)
        activation, kwargs = runner.calls[-1]
        self.assertIn("/dev/stdin", activation)
        self.assertEqual(kwargs["secret_format"], "802-11-wireless-security.psk:{}\n")
        self.assertEqual(secret.reveal(), "")
        self.assertEqual(result["status"], "CONNECTED")

    def test_saved_profile_can_activate_without_resupplying_secret(self):
        runner = FakeRunner(("activated",))
        backend = NetworkManagerBackend(runner)

        result = backend.connect_wifi(
            ssid="Maison",
            bssid="AA:BB:CC:DD:EE:FF",
            interface="wlan0",
            security="WPA2",
            profile_uuid="11111111-1111-1111-1111-111111111111",
        )

        self.assertEqual(len(runner.calls), 1)
        self.assertEqual(result["status"], "CONNECTED")

    def test_enterprise_and_wep_are_explicitly_unsupported(self):
        backend = NetworkManagerBackend(FakeRunner())
        for security in ("WEP", "WPA2 802.1X"):
            with self.subTest(security=security), self.assertRaises(NetworkBackendError) as raised:
                backend.connect_wifi(
                    ssid="Legacy",
                    bssid="AA:BB:CC:DD:EE:FF",
                    interface="wlan0",
                    security=security,
                    password=SecretText("secret-value"),
                )
            self.assertEqual(raised.exception.code, "UNSUPPORTED_SECURITY")

    def test_dynamic_ethernet_dhcp_and_static_profiles(self):
        runner = FakeRunner(("saved", "saved"))
        backend = NetworkManagerBackend(runner)

        backend.configure_ethernet(
            interface="enx9cebe8",
            profile_name="OSYN USB DHCP",
            method="auto",
        )
        backend.configure_ethernet(
            interface="enp0s20u1",
            profile_name="OSYN USB statique",
            method="manual",
            address="192.0.2.10/24",
            gateway="192.0.2.1",
            dns=("1.1.1.1", "9.9.9.9"),
        )

        self.assertIn("enx9cebe8", runner.calls[0][0])
        self.assertIn("enp0s20u1", runner.calls[1][0])
        self.assertIn("ipv4.addresses", runner.calls[1][0])

    def test_invalid_identifiers_never_reach_subprocess(self):
        runner = FakeRunner()
        backend = NetworkManagerBackend(runner)
        with self.assertRaises(ValueError):
            backend.disconnect("wlan0;reboot")
        with self.assertRaises(ValueError):
            backend.forget_profile("not-a-uuid")
        self.assertEqual(runner.calls, [])

    def test_status_handles_absent_ethernet_without_eth0_assumption(self):
        runner = FakeRunner(("", "wlan9:wifi:disconnected:\n"))
        backend = NetworkManagerBackend(runner)
        # first output is profiles, second is device status, third details defaults empty
        runner.outputs.append("")

        payload = backend.status()

        self.assertTrue(payload["wifi"]["available"])
        self.assertFalse(payload["lan"]["available"])


if __name__ == "__main__":
    unittest.main()
