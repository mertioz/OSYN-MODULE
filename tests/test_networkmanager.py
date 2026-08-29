import unittest

from app.network.command import CommandResult
from app.network.errors import NetworkBackendError
from app.network.models import NetworkInterface, SecretText
from app.network.networkmanager import (
    PROFILE_LIST_FIELDS,
    NetworkManagerBackend,
    parse_busctl_int64,
    parse_busctl_object_path,
    parse_connection_profile_list,
    parse_connection_profiles,
    parse_device_details,
    parse_device_status,
    parse_nmcli_records,
    parse_wifi_radio,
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


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class ScanRunner:
    DEVICE_PATH = "/org/freedesktop/NetworkManager/Devices/2"

    def __init__(
        self,
        last_scans,
        *,
        stale_cache="",
        complete_cache="",
    ):
        self.last_scans = list(last_scans)
        self.stale_cache = stale_cache
        self.complete_cache = complete_cache
        self.calls = []
        self.cache_reads = 0
        self.cache_reads_before_completion = 0
        self._initial_last_scan = None
        self._completed = False

    def run(self, args, **kwargs):
        command = tuple(args)
        self.calls.append((command, dict(kwargs)))
        if command[-2:] == ("device", "status"):
            return CommandResult("wlan0:wifi:connected:Maison\n")
        if "GetDeviceByIpIface" in command:
            return CommandResult(f'o "{self.DEVICE_PATH}"\n')
        if "LastScan" in command:
            if len(self.last_scans) > 1:
                value = self.last_scans.pop(0)
            else:
                value = self.last_scans[0]
            if self._initial_last_scan is None:
                self._initial_last_scan = value
            elif value > self._initial_last_scan:
                self._completed = True
            return CommandResult(f"x {value}\n")
        if "wifi" in command and "rescan" in command:
            return CommandResult("")
        if "wifi" in command and "list" in command:
            self.cache_reads += 1
            if not self._completed:
                self.cache_reads_before_completion += 1
            return CommandResult(
                self.complete_cache if self._completed else self.stale_cache
            )
        if command[-2:] == ("connection", "show"):
            return CommandResult("")
        return CommandResult("")


class NetworkManagerParsingTests(unittest.TestCase):
    def test_wifi_radio_state_is_strictly_parsed(self):
        self.assertTrue(parse_wifi_radio("enabled\n"))
        self.assertFalse(parse_wifi_radio("disabled\n"))
        self.assertIsNone(parse_wifi_radio("unknown\n"))

    def test_escaped_terse_fields_preserve_ssid_and_bssid(self):
        fields = split_nmcli_escaped(
            r"*:Home\:Lab:AA\:BB\:CC\:DD\:EE\:FF:87:2412:1:WPA2"
        )

        self.assertEqual(fields[1], "Home:Lab")
        self.assertEqual(fields[2], "AA:BB:CC:DD:EE:FF")

    def test_wifi_scan_maps_signal_band_security_and_saved_state(self):
        results = parse_wifi_scan(
            "*:Home:AA\\:BB\\:CC\\:DD\\:EE\\:FF:87:2437 MHz:6:WPA2\n"
            ":Cafe:11\\:22\\:33\\:44\\:55\\:66:35:5200 MHz:40:--\n",
            ("Home",),
        )

        self.assertEqual(results[0].ssid, "Home")
        self.assertEqual(results[0].bssid, "AA:BB:CC:DD:EE:FF")
        self.assertEqual(results[0].band, "2.4 GHz")
        self.assertEqual(results[0].frequency_mhz, 2437)
        self.assertEqual(results[0].channel, 6)
        self.assertTrue(results[0].active)
        self.assertTrue(results[0].saved)
        self.assertEqual(results[1].security, "OPEN")
        self.assertEqual(results[1].band, "5 GHz")
        self.assertEqual(results[1].frequency_mhz, 5200)
        self.assertEqual(results[1].channel, 40)

    def test_busctl_scan_state_values_are_strictly_parsed(self):
        path = "/org/freedesktop/NetworkManager/Devices/7"
        self.assertEqual(parse_busctl_object_path(f'o "{path}"'), path)
        self.assertEqual(parse_busctl_int64("x 123456"), 123456)
        self.assertEqual(parse_busctl_int64("x -1"), -1)
        self.assertIsNone(parse_busctl_object_path('o "/tmp/not-network-manager"'))
        self.assertIsNone(parse_busctl_int64("t 123456"))

    def test_generic_profile_rows_preserve_escaped_names(self):
        profiles = parse_connection_profile_list(
            "Maison\\: fibre:11111111-1111-1111-1111-111111111111:"
            "802-11-wireless:wlan0:yes\n"
            "USB\\\\LAN:22222222-2222-2222-2222-222222222222:"
            "802-3-ethernet:--:no\n"
        )

        self.assertEqual(profiles[0].name, "Maison: fibre")
        self.assertEqual(profiles[0].interface, "wlan0")
        self.assertTrue(profiles[0].autoconnect)
        self.assertEqual(profiles[1].name, r"USB\LAN")
        self.assertIsNone(profiles[1].interface)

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
    def test_wifi_radio_action_sets_and_reloads_real_state(self):
        runner = FakeRunner(("", "enabled\n"))

        result = NetworkManagerBackend(runner).set_wifi_enabled(True)

        self.assertTrue(result["enabled"])
        self.assertEqual(runner.calls[0][0], ("nmcli", "radio", "wifi", "on"))
        self.assertEqual(runner.calls[1][0], ("nmcli", "radio", "wifi"))

    def test_scan_waits_for_last_scan_then_reads_complete_multi_band_cache(self):
        stale = ":Old:00\\:11\\:22\\:33\\:44\\:55:20:2437 MHz:6:WPA2\n"
        complete = (
            "*:Maison\\: principale:AA\\:BB\\:CC\\:DD\\:EE\\:01:"
            "91:2437 MHz:6:WPA2\n"
            ":Maison\\: principale:AA\\:BB\\:CC\\:DD\\:EE\\:02:"
            "75:5200 MHz:40:WPA2\n"
            ":Invites:AA\\:BB\\:CC\\:DD\\:EE\\:03:"
            "62:5500 MHz:100:WPA2\n"
        )
        clock = FakeClock()
        runner = ScanRunner(
            (10_000, 10_000, 10_000, 20_000),
            stale_cache=stale,
            complete_cache=complete,
        )
        backend = NetworkManagerBackend(
            runner,
            clock=clock.monotonic,
            sleeper=clock.sleep,
            scan_completion_timeout=5,
            scan_poll_interval=0.5,
        )

        access_points = backend.scan_wifi()

        self.assertEqual(len(access_points), 3)
        self.assertEqual(runner.cache_reads, 1)
        self.assertEqual(runner.cache_reads_before_completion, 0)
        self.assertEqual(len(clock.sleeps), 2)
        self.assertEqual(access_points[0].ssid, "Maison: principale")
        self.assertEqual(access_points[0].bssid, "AA:BB:CC:DD:EE:01")
        self.assertEqual(access_points[0].frequency_mhz, 2437)
        self.assertEqual(access_points[0].band, "2.4 GHz")
        self.assertEqual(access_points[1].frequency_mhz, 5200)
        self.assertEqual(access_points[1].band, "5 GHz")
        self.assertEqual(access_points[2].channel, 100)
        commands = [call[0] for call in runner.calls]
        request_index = next(
            index
            for index, command in enumerate(commands)
            if "wifi" in command and "rescan" in command
        )
        cache_index = next(
            index
            for index, command in enumerate(commands)
            if "wifi" in command and "list" in command
        )
        last_scan_indexes = [
            index
            for index, command in enumerate(commands)
            if "LastScan" in command
        ]
        self.assertLess(request_index, cache_index)
        self.assertGreater(len(last_scan_indexes), 2)
        self.assertLess(last_scan_indexes[-1], cache_index)
        self.assertTrue(
            any("GetDeviceByIpIface" in command for command in commands)
        )
        self.assertIn("ifname", commands[cache_index])
        self.assertEqual(commands[cache_index][-2:], ("--rescan", "no"))
        serialized_calls = repr(runner.calls).casefold()
        for forbidden in ("--show-secrets", "password", "security.psk"):
            self.assertNotIn(forbidden, serialized_calls)

    def test_scan_completion_timeout_is_bounded_and_never_reads_stale_cache(self):
        clock = FakeClock()
        runner = ScanRunner(
            (50_000,),
            stale_cache=":Stale:00\\:11\\:22\\:33\\:44\\:55:10:2437 MHz:6:--\n",
        )
        backend = NetworkManagerBackend(
            runner,
            clock=clock.monotonic,
            sleeper=clock.sleep,
            scan_completion_timeout=1,
            scan_poll_interval=0.25,
        )

        with self.assertRaises(NetworkBackendError) as raised:
            backend.scan_wifi()

        self.assertEqual(raised.exception.code, "TIMEOUT")
        self.assertEqual(raised.exception.operation, "wifi.scan.wait")
        self.assertTrue(raised.exception.retryable)
        self.assertEqual(raised.exception.details["previous_last_scan"], 50_000)
        self.assertLessEqual(clock.now, 1)
        self.assertEqual(clock.sleeps, [0.25, 0.25, 0.25, 0.25])
        self.assertEqual(runner.cache_reads, 0)

    def test_pi_profile_table_rejects_setting_fields_but_explicit_scan_succeeds(self):
        exact_error = (
            "Error: invalid field 'connection.id'; allowed fields: "
            "NAME,UUID,TYPE,TIMESTAMP,TIMESTAMP-REAL,AUTOCONNECT,"
            "AUTOCONNECT-PRIORITY,READONLY,DBUS-PATH,ACTIVE,DEVICE,STATE,"
            "ACTIVE-PATH,SLAVE,FILENAME."
        )

        class RaspberryPiNmcliRunner(ScanRunner):
            def __init__(self):
                super().__init__(
                    (1_000, 2_000),
                    complete_cache=(
                        ":Maison\\: 5G:AA\\:BB\\:CC\\:DD\\:EE\\:FF:"
                        "73:5180 MHz:36:WPA2\n"
                    ),
                )

            def run(self, args, **kwargs):
                command = tuple(args)
                selected_fields = (
                    command[command.index("-f") + 1]
                    if "-f" in command
                    else ""
                )
                if command[-2:] == ("connection", "show"):
                    self.calls.append((command, dict(kwargs)))
                    if "connection.id" in selected_fields:
                        raise NetworkBackendError(
                            "COMMAND_FAILED",
                            "NetworkManager",
                            "profiles.list",
                            exact_error,
                        )
                    return CommandResult(
                        "Profil\\: maison:11111111-1111-1111-1111-111111111111:"
                        "802-11-wireless:wlan0:yes\n"
                    )
                if "uuid" in command and "connection" in command:
                    self.calls.append((command, dict(kwargs)))
                    return CommandResult(
                        "connection.id:Profil\\: maison\n"
                        "connection.uuid:11111111-1111-1111-1111-111111111111\n"
                        "connection.type:802-11-wireless\n"
                        "connection.interface-name:wlan0\n"
                        "connection.autoconnect:yes\n"
                        "802-11-wireless.ssid:Maison\\: 5G\n"
                        "ipv4.method:auto\n"
                    )
                return super().run(args, **kwargs)

        runner = RaspberryPiNmcliRunner()
        with self.assertRaises(NetworkBackendError) as raised:
            runner.run(
                (
                    "nmcli",
                    "-t",
                    "-f",
                    "connection.id,connection.uuid,connection.type",
                    "connection",
                    "show",
                ),
                operation="profiles.list",
            )
        self.assertEqual(str(raised.exception), exact_error)
        runner.calls.clear()

        access_points = NetworkManagerBackend(runner).scan_wifi()

        self.assertEqual(len(access_points), 1)
        self.assertEqual(access_points[0].ssid, "Maison: 5G")
        self.assertTrue(access_points[0].saved)
        commands = [call[0] for call in runner.calls]
        profile_list = next(
            command
            for command in commands
            if command[-2:] == ("connection", "show")
        )
        self.assertEqual(profile_list[profile_list.index("-f") + 1], PROFILE_LIST_FIELDS)
        self.assertNotIn("connection.id", PROFILE_LIST_FIELDS)
        self.assertIn("-t", profile_list)
        self.assertEqual(profile_list[profile_list.index("-e") + 1], "yes")
        self.assertNotIn("--show-secrets", profile_list)
        detail_command = next(
            command
            for command in commands
            if "connection" in command and "uuid" in command
        )
        self.assertEqual(detail_command[-2:], ("uuid", "11111111-1111-1111-1111-111111111111"))
        self.assertNotIn("--show-secrets", detail_command)
        self.assertNotIn("802-11-wireless-security.psk", detail_command)
        request_command = next(
            command
            for command in commands
            if "wifi" in command and "rescan" in command
        )
        self.assertEqual(request_command[-2:], ("ifname", "wlan0"))
        cache_command = next(
            command
            for command in commands
            if "wifi" in command and "list" in command
        )
        self.assertEqual(cache_command[-2:], ("--rescan", "no"))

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

    def test_new_profile_uses_uuid_and_is_removed_after_failed_activation(self):
        failure = NetworkBackendError(
            "COMMAND_FAILED",
            "NetworkManager",
            "wifi.connect",
            "activation failed",
        )
        runner = FakeRunner(("added", "modified", failure, "removed"))
        backend = NetworkManagerBackend(runner)
        secret = SecretText("wrong-but-private")

        with self.assertRaises(NetworkBackendError):
            backend.connect_wifi(
                ssid="Hotspot test",
                bssid="AA:BB:CC:DD:EE:FF",
                interface="wlan0",
                security="WPA2 WPA3",
                password=secret,
            )

        add, modify, activate, rollback = (call[0] for call in runner.calls)
        created_uuid = add[add.index("connection.uuid") + 1]
        self.assertEqual(modify[2:5], ("modify", "uuid", created_uuid))
        self.assertIn(created_uuid, activate)
        self.assertEqual(rollback[-2:], ("uuid", created_uuid))
        self.assertNotIn("wrong-but-private", repr(runner.calls))
        self.assertEqual(secret.reveal(), "")

    def test_missing_wifi_secret_does_not_create_a_profile(self):
        runner = FakeRunner()

        with self.assertRaises(NetworkBackendError) as raised:
            NetworkManagerBackend(runner).connect_wifi(
                ssid="Hotspot test",
                bssid="AA:BB:CC:DD:EE:FF",
                interface="wlan0",
                security="WPA3",
            )

        self.assertEqual(raised.exception.code, "SECRET_REQUIRED")
        self.assertEqual(runner.calls, [])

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

    def test_radio_status_failure_does_not_hide_network_interfaces(self):
        runner = FakeRunner(
            (
                "",
                "wlan9:wifi:disconnected:\n",
                "",
                "",
                NetworkBackendError(
                    "COMMAND_FAILED",
                    "NetworkManager",
                    "wifi.radio.status",
                    "radio query unavailable",
                ),
            )
        )

        payload = NetworkManagerBackend(runner).status()

        self.assertTrue(payload["wifi"]["available"])
        self.assertIsNone(payload["wifi"]["radio_enabled"])
        self.assertIn("radio_error", payload["wifi"])


if __name__ == "__main__":
    unittest.main()
