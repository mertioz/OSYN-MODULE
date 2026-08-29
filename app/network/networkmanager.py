from __future__ import annotations

import ipaddress
import re
import shlex
import time
import uuid as uuid_module
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from typing import Any

from app.network.command import CommandExecutor, SubprocessCommandRunner
from app.network.errors import NetworkBackendError
from app.network.models import (
    NetworkInterface,
    SavedNetwork,
    SecretText,
    WifiAccessPoint,
)


INTERFACE_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
MAX_PROFILES = 100
MAX_PROFILE_DETAILS = 8
SCAN_COMPLETION_TIMEOUT_SECONDS = 20.0
SCAN_POLL_INTERVAL_SECONDS = 0.5
NETWORK_MANAGER_SERVICE = "org.freedesktop.NetworkManager"
NETWORK_MANAGER_PATH = "/org/freedesktop/NetworkManager"
NETWORK_MANAGER_WIRELESS_INTERFACE = (
    "org.freedesktop.NetworkManager.Device.Wireless"
)
# Generic `connection show` accepts table columns, not setting.property names.
PROFILE_LIST_FIELDS = "NAME,UUID,TYPE,DEVICE,AUTOCONNECT"
# Per-profile details are requested by UUID and deliberately exclude secrets.
PROFILE_DETAIL_FIELDS = (
    "connection.id,connection.uuid,connection.type,"
    "connection.interface-name,connection.autoconnect,"
    "802-11-wireless.ssid,ipv4.method,ipv4.addresses,"
    "ipv4.gateway,ipv4.dns"
)


def split_nmcli_escaped(value: str, separator: str = ":") -> list[str]:
    fields: list[str] = []
    current: list[str] = []
    escaped = False
    for character in value.rstrip("\r\n"):
        if escaped:
            current.append(character)
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == separator:
            fields.append("".join(current))
            current = []
        else:
            current.append(character)
    if escaped:
        current.append("\\")
    fields.append("".join(current))
    return fields


def parse_nmcli_records(value: str) -> list[dict[str, list[str]]]:
    records: list[dict[str, list[str]]] = []
    current: dict[str, list[str]] = {}
    for raw_line in value.splitlines():
        line = raw_line.strip()
        if not line:
            if current:
                records.append(current)
                current = {}
            continue
        parts = split_nmcli_escaped(raw_line)
        if len(parts) < 2:
            continue
        key = parts[0]
        if key == "connection.id" and key in current:
            records.append(current)
            current = {}
        item = ":".join(parts[1:])
        current.setdefault(key, []).append(item)
    if current:
        records.append(current)
    return records


def parse_wifi_scan(value: str, saved_ssids: Iterable[str] = ()) -> tuple[WifiAccessPoint, ...]:
    saved = {item for item in saved_ssids if item}
    access_points: list[WifiAccessPoint] = []
    for line in value.splitlines():
        if not line.strip():
            continue
        fields = split_nmcli_escaped(line)
        if len(fields) != 7:
            continue
        active, ssid, bssid, signal, frequency, channel, security = fields
        if not bssid or not ssid:
            continue
        try:
            signal_value = max(0, min(100, int(signal)))
        except ValueError:
            signal_value = 0
        frequency_value = _optional_int(frequency)
        channel_value = _optional_int(channel)
        access_points.append(
            WifiAccessPoint(
                ssid=ssid,
                bssid=bssid.upper(),
                signal=signal_value,
                frequency_mhz=frequency_value,
                channel=channel_value,
                band=_frequency_band(frequency_value),
                security=_normalize_security(security),
                active=active.strip() in {"*", "yes"},
                saved=ssid in saved,
            )
        )
    return tuple(
        sorted(access_points, key=lambda item: (not item.active, -item.signal, item.ssid.casefold()))
    )


def parse_busctl_object_path(value: str) -> str | None:
    try:
        fields = shlex.split(value.strip())
    except ValueError:
        return None
    if len(fields) != 2 or fields[0] != "o":
        return None
    path = fields[1]
    if not re.fullmatch(r"/org/freedesktop/NetworkManager/Devices/[0-9]+", path):
        return None
    return path


def parse_busctl_int64(value: str) -> int | None:
    fields = value.strip().split()
    if len(fields) != 2 or fields[0] != "x":
        return None
    try:
        return int(fields[1])
    except ValueError:
        return None


def parse_device_status(value: str) -> tuple[NetworkInterface, ...]:
    interfaces: list[NetworkInterface] = []
    for line in value.splitlines():
        fields = split_nmcli_escaped(line)
        if len(fields) != 4:
            continue
        name, interface_type, state, connection = fields
        if not name:
            continue
        interfaces.append(
            NetworkInterface(
                name=name,
                interface_type=interface_type,
                state=state,
                connection=None if connection in {"", "--"} else connection,
            )
        )
    return tuple(interfaces)


def parse_wifi_radio(value: str) -> bool | None:
    normalized = value.strip().casefold()
    if normalized in {"enabled", "on", "yes"}:
        return True
    if normalized in {"disabled", "off", "no"}:
        return False
    return None


def parse_connection_profiles(value: str) -> tuple[SavedNetwork, ...]:
    profiles: list[SavedNetwork] = []
    for record in parse_nmcli_records(value)[:MAX_PROFILES]:
        name = _first(record, "connection.id")
        identifier = _first(record, "connection.uuid")
        network_type = _first(record, "connection.type")
        if not name or not identifier or not network_type:
            continue
        profiles.append(
            SavedNetwork(
                name=name,
                uuid=identifier,
                network_type=network_type,
                interface=_none_value(_first(record, "connection.interface-name")),
                autoconnect=_first(record, "connection.autoconnect").casefold()
                in {"yes", "true", "1"},
                ssid=_none_value(_first(record, "802-11-wireless.ssid")),
                ipv4_method=_none_value(_first(record, "ipv4.method")),
                ipv4_addresses=_values(record, "ipv4.addresses"),
                ipv4_gateway=_none_value(_first(record, "ipv4.gateway")),
                dns=_split_list_values(_values(record, "ipv4.dns")),
            )
        )
    return tuple(profiles)


def parse_connection_profile_list(value: str) -> tuple[SavedNetwork, ...]:
    profiles: list[SavedNetwork] = []
    for line in value.splitlines()[:MAX_PROFILES]:
        if not line.strip():
            continue
        fields = split_nmcli_escaped(line)
        if len(fields) != 5:
            continue
        name, identifier, network_type, device, autoconnect = fields
        if not name or not identifier or not network_type:
            continue
        profiles.append(
            SavedNetwork(
                name=name,
                uuid=identifier,
                network_type=network_type,
                interface=_none_value(device),
                autoconnect=autoconnect.casefold() in {"yes", "true", "1"},
            )
        )
    return tuple(profiles)


def parse_device_details(
    base: NetworkInterface,
    value: str,
    profiles: Sequence[SavedNetwork] = (),
) -> NetworkInterface:
    records = parse_nmcli_records(value)
    record = records[0] if records else {}
    connection = _none_value(_first(record, "GENERAL.CONNECTION")) or base.connection
    profile = next((item for item in profiles if item.name == connection), None)
    dns = _split_list_values(
        _values(record, "IP4.DNS") + _values(record, "IP6.DNS")
    )
    routes = _values(record, "IP4.ROUTE") + _values(record, "IP6.ROUTE")
    return NetworkInterface(
        name=_first(record, "GENERAL.DEVICE") or base.name,
        interface_type=base.interface_type,
        state=_first(record, "GENERAL.STATE") or base.state,
        connection=connection,
        mac=_none_value(_first(record, "GENERAL.HWADDR")),
        ipv4=_values(record, "IP4.ADDRESS"),
        ipv6=_values(record, "IP6.ADDRESS"),
        gateway4=_none_value(_first(record, "IP4.GATEWAY")),
        gateway6=_none_value(_first(record, "IP6.GATEWAY")),
        dns=dns,
        routes=routes,
        ip_method=profile.ipv4_method if profile and profile.ipv4_method else "unknown",
    )


class NetworkManagerBackend:
    backend_name = "NetworkManager"

    def __init__(
        self,
        runner: CommandExecutor | None = None,
        *,
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], None] | None = None,
        scan_completion_timeout: float = SCAN_COMPLETION_TIMEOUT_SECONDS,
        scan_poll_interval: float = SCAN_POLL_INTERVAL_SECONDS,
    ) -> None:
        if not 1 <= scan_completion_timeout <= 60:
            raise ValueError("timeout de completion Wi-Fi attendu entre 1 et 60 secondes")
        if not 0.1 <= scan_poll_interval <= 5:
            raise ValueError("intervalle de polling Wi-Fi attendu entre 0.1 et 5 secondes")
        self._runner = runner or SubprocessCommandRunner()
        self._clock = clock or time.monotonic
        self._sleeper = sleeper or time.sleep
        self._scan_completion_timeout = float(scan_completion_timeout)
        self._scan_poll_interval = float(scan_poll_interval)

    def status(self) -> dict[str, Any]:
        profiles = self._enrich_active_profiles(self.list_profiles())
        base_interfaces = parse_device_status(
            self._run(
                ("nmcli", "-t", "-e", "yes", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"),
                operation="status",
                timeout=4,
            )
        )
        interfaces = tuple(
            self._details(interface, profiles)
            for interface in base_interfaces
            if interface.interface_type in {"wifi", "ethernet", "802-11-wireless", "802-3-ethernet"}
        )
        wifi_interfaces = tuple(
            item for item in interfaces if item.interface_type in {"wifi", "802-11-wireless"}
        )
        lan_interfaces = tuple(
            item for item in interfaces if item.interface_type in {"ethernet", "802-3-ethernet"}
        )
        saved_wifi = tuple(
            item for item in profiles if item.network_type in {"wifi", "802-11-wireless"}
        )
        saved_lan = tuple(
            item for item in profiles if item.network_type in {"ethernet", "802-3-ethernet"}
        )
        cached_access_points: tuple[WifiAccessPoint, ...] = ()
        if wifi_interfaces:
            cached_output = self._run(
                (
                    "nmcli",
                    "-t",
                    "-e",
                    "yes",
                    "-f",
                    "IN-USE,SSID,BSSID,SIGNAL,FREQ,CHAN,SECURITY",
                    "device",
                    "wifi",
                    "list",
                    "--rescan",
                    "no",
                ),
                operation="wifi.current",
                timeout=5,
            )
            cached_access_points = parse_wifi_scan(
                cached_output,
                (item.ssid or "" for item in saved_wifi),
            )
        current = next((item for item in cached_access_points if item.active), None)
        radio_error = None
        try:
            radio_enabled = parse_wifi_radio(
                self._run(
                    ("nmcli", "radio", "wifi"),
                    operation="wifi.radio.status",
                    timeout=4,
                )
            )
        except NetworkBackendError as exc:
            radio_enabled = None
            radio_error = exc.to_dict()
        return {
            "status": "AVAILABLE",
            "backend": self.backend_name,
            "wifi": {
                "available": bool(wifi_interfaces),
                "radio_enabled": radio_enabled,
                **({"radio_error": radio_error} if radio_error else {}),
                "interfaces": [item.to_dict() for item in wifi_interfaces],
                "saved": [item.to_dict() for item in saved_wifi],
                "current": current.to_dict() if current else None,
            },
            "lan": {
                "available": bool(lan_interfaces),
                "interfaces": [item.to_dict() for item in lan_interfaces],
                "profiles": [item.to_dict() for item in saved_lan],
            },
        }

    def set_wifi_enabled(self, enabled: bool) -> dict[str, Any]:
        if not isinstance(enabled, bool):
            raise TypeError("enabled doit être un booléen")
        self._run(
            ("nmcli", "radio", "wifi", "on" if enabled else "off"),
            operation="wifi.radio.set",
            timeout=10,
        )
        actual = parse_wifi_radio(
            self._run(
                ("nmcli", "radio", "wifi"),
                operation="wifi.radio.status",
                timeout=4,
            )
        )
        return {
            "operation": "wifi.radio.set",
            "enabled": actual,
            "requested": enabled,
        }

    def scan_wifi(self) -> tuple[WifiAccessPoint, ...]:
        interface = self._wifi_scan_interface()
        device_path = self._network_manager_device_path(interface)
        previous_last_scan = self._last_scan(device_path, timeout=3)
        self._run(
            (
                "nmcli",
                "--wait",
                "5",
                "device",
                "wifi",
                "rescan",
                "ifname",
                interface,
            ),
            operation="wifi.scan.request",
            timeout=8,
        )
        self._wait_for_scan_completion(
            device_path,
            previous_last_scan,
            interface,
        )
        output = self._run(
            (
                "nmcli",
                "-t",
                "-e",
                "yes",
                "-f",
                "IN-USE,SSID,BSSID,SIGNAL,FREQ,CHAN,SECURITY",
                "device",
                "wifi",
                "list",
                "ifname",
                interface,
                "--rescan",
                "no",
            ),
            operation="wifi.scan.results",
            timeout=8,
        )
        try:
            profiles = self.list_profiles()
            saved_ssids = self._saved_wifi_ssids(profiles)
        except NetworkBackendError:
            saved_ssids = ()
        return parse_wifi_scan(output, saved_ssids)

    def list_profiles(self) -> tuple[SavedNetwork, ...]:
        output = self._run(
            (
                "nmcli",
                "-t",
                "-e",
                "yes",
                "-f",
                PROFILE_LIST_FIELDS,
                "connection",
                "show",
            ),
            operation="profiles.list",
            timeout=5,
        )
        return parse_connection_profile_list(output)

    def profile_details(self, profile: SavedNetwork) -> SavedNetwork:
        """Read non-secret settings for one unambiguous profile UUID."""

        _validate_uuid(profile.uuid)
        output = self._run(
            (
                "nmcli",
                "-t",
                "-e",
                "yes",
                "-m",
                "multiline",
                "-f",
                PROFILE_DETAIL_FIELDS,
                "connection",
                "show",
                "uuid",
                profile.uuid,
            ),
            operation="profile.details",
            timeout=5,
        )
        parsed = parse_connection_profiles(output)
        if not parsed:
            return profile
        details = parsed[0]
        return replace(
            details,
            name=profile.name,
            uuid=profile.uuid,
            network_type=profile.network_type,
            interface=details.interface or profile.interface,
        )

    def connect_wifi(
        self,
        *,
        ssid: str,
        bssid: str,
        interface: str,
        security: str,
        password: SecretText | None = None,
        profile_uuid: str | None = None,
    ) -> dict[str, Any]:
        try:
            return self._connect_wifi_impl(
                ssid=ssid,
                bssid=bssid,
                interface=interface,
                security=security,
                password=password,
                profile_uuid=profile_uuid,
            )
        finally:
            if password is not None:
                password.clear()

    def _connect_wifi_impl(
        self,
        *,
        ssid: str,
        bssid: str,
        interface: str,
        security: str,
        password: SecretText | None,
        profile_uuid: str | None,
    ) -> dict[str, Any]:
        _validate_ssid(ssid)
        _validate_interface(interface)
        _validate_bssid(bssid)
        key_management = _key_management(security)
        secured = _normalize_security(security) != "OPEN"
        if secured and password is None and profile_uuid is None:
            raise NetworkBackendError(
                "SECRET_REQUIRED",
                self.backend_name,
                "wifi.connect",
                "mot de passe Wi-Fi requis",
            )
        created_profile_uuid: str | None = None
        if profile_uuid is not None:
            _validate_uuid(profile_uuid)
            profile_reference = ("uuid", profile_uuid)
        else:
            profile_name = _profile_name(ssid, bssid)
            new_profile_uuid = str(uuid_module.uuid4())
            self._run(
                (
                    "nmcli",
                    "--wait",
                    "10",
                    "connection",
                    "add",
                    "type",
                    "wifi",
                    "ifname",
                    interface,
                    "con-name",
                    profile_name,
                    "ssid",
                    ssid,
                    "connection.uuid",
                    new_profile_uuid,
                ),
                operation="wifi.profile.create",
                timeout=12,
            )
            created_profile_uuid = new_profile_uuid
            profile_reference = ("uuid", created_profile_uuid)
        command = (
            "nmcli",
            "--wait",
            "45",
            "connection",
            "up",
            *profile_reference,
            "ifname",
            interface,
            "ap",
            bssid,
        )
        if password is not None:
            command = (*command, "passwd-file", "/dev/stdin")
        try:
            if key_management and created_profile_uuid is not None:
                self._run(
                    (
                        "nmcli",
                        "connection",
                        "modify",
                        *profile_reference,
                        "802-11-wireless-security.key-mgmt",
                        key_management,
                    ),
                    operation="wifi.profile.security",
                    timeout=8,
                )
            self._runner.run(
                command,
                timeout=50,
                backend=self.backend_name,
                operation="wifi.connect",
                secret_input=password,
                secret_format="802-11-wireless-security.psk:{}\n",
            )
        except Exception as exc:
            if created_profile_uuid is not None:
                try:
                    self._run(
                        (
                            "nmcli",
                            "connection",
                            "delete",
                            "uuid",
                            created_profile_uuid,
                        ),
                        operation="wifi.profile.rollback",
                        timeout=12,
                    )
                except Exception as rollback_error:
                    if isinstance(exc, NetworkBackendError):
                        exc.details["profile_rollback_error"] = (
                            rollback_error.to_dict()
                            if isinstance(rollback_error, NetworkBackendError)
                            else {
                                "code": "ROLLBACK_FAILED",
                                "message": str(rollback_error)
                                or type(rollback_error).__name__,
                            }
                        )
            raise
        return {"operation": "wifi.connect", "status": "CONNECTED", "ssid": ssid}

    def disconnect(self, interface: str) -> dict[str, Any]:
        _validate_interface(interface)
        self._run(
            ("nmcli", "--wait", "15", "device", "disconnect", interface),
            operation="wifi.disconnect",
            timeout=18,
        )
        return {"operation": "wifi.disconnect", "status": "DISCONNECTED", "interface": interface}

    def activate_profile(self, profile_uuid: str, interface: str) -> dict[str, Any]:
        _validate_uuid(profile_uuid)
        _validate_interface(interface)
        self._run(
            (
                "nmcli",
                "--wait",
                "45",
                "connection",
                "up",
                "uuid",
                profile_uuid,
                "ifname",
                interface,
            ),
            operation="profile.activate",
            timeout=50,
        )
        return {"operation": "profile.activate", "status": "CONNECTED", "uuid": profile_uuid}

    def forget_profile(self, profile_uuid: str) -> dict[str, Any]:
        _validate_uuid(profile_uuid)
        self._run(
            ("nmcli", "connection", "delete", "uuid", profile_uuid),
            operation="profile.forget",
            timeout=12,
        )
        return {"operation": "profile.forget", "status": "REMOVED", "uuid": profile_uuid}

    def configure_ethernet(
        self,
        *,
        interface: str,
        profile_name: str,
        method: str,
        address: str | None = None,
        gateway: str | None = None,
        dns: Sequence[str] = (),
    ) -> dict[str, Any]:
        _validate_interface(interface)
        _validate_profile_name(profile_name)
        normalized_method = method.casefold()
        if normalized_method not in {"auto", "manual"}:
            raise ValueError("methode IPv4 attendue: auto ou manual")
        command: list[str] = [
            "nmcli",
            "connection",
            "add",
            "type",
            "ethernet",
            "ifname",
            interface,
            "con-name",
            profile_name,
            "ipv4.method",
            normalized_method,
            "ipv6.method",
            "auto",
        ]
        if normalized_method == "manual":
            if address is None:
                raise ValueError("adresse statique requise")
            interface_address = ipaddress.ip_interface(address)
            if interface_address.version != 4:
                raise ValueError("une adresse IPv4/prefixe est requise")
            command.extend(("ipv4.addresses", address))
            if gateway:
                gateway_address = ipaddress.ip_address(gateway)
                if gateway_address.version != 4:
                    raise ValueError("une passerelle IPv4 est requise")
                command.extend(("ipv4.gateway", gateway))
            dns_addresses = tuple(ipaddress.ip_address(value) for value in dns)
            if any(item.version != 4 for item in dns_addresses):
                raise ValueError("les DNS de ce profil IPv4 doivent etre IPv4")
            valid_dns = tuple(str(item) for item in dns_addresses)
            if valid_dns:
                command.extend(("ipv4.dns", ",".join(valid_dns)))
        self._run(tuple(command), operation="lan.profile.create", timeout=15)
        return {"operation": "lan.profile.create", "status": "SAVED", "name": profile_name}

    def _details(
        self,
        interface: NetworkInterface,
        profiles: Sequence[SavedNetwork],
    ) -> NetworkInterface:
        _validate_interface(interface.name)
        output = self._run(
            (
                "nmcli",
                "-t",
                "-e",
                "yes",
                "-f",
                (
                    "GENERAL.DEVICE,GENERAL.STATE,GENERAL.CONNECTION,GENERAL.HWADDR,"
                    "IP4.ADDRESS,IP4.GATEWAY,IP4.DNS,IP4.ROUTE,"
                    "IP6.ADDRESS,IP6.GATEWAY,IP6.DNS,IP6.ROUTE"
                ),
                "device",
                "show",
                interface.name,
            ),
            operation="device.details",
            timeout=4,
        )
        return parse_device_details(interface, output, profiles)

    def _wifi_scan_interface(self) -> str:
        interfaces = parse_device_status(
            self._run(
                (
                    "nmcli",
                    "-t",
                    "-e",
                    "yes",
                    "-f",
                    "DEVICE,TYPE,STATE,CONNECTION",
                    "device",
                    "status",
                ),
                operation="wifi.scan.interfaces",
                timeout=4,
            )
        )
        interface = next(
            (
                item.name
                for item in interfaces
                if item.interface_type in {"wifi", "802-11-wireless"}
            ),
            None,
        )
        if interface is None:
            raise NetworkBackendError(
                "WIFI_UNAVAILABLE",
                self.backend_name,
                "wifi.scan.interfaces",
                "aucune interface Wi-Fi geree par NetworkManager",
            )
        _validate_interface(interface)
        return interface

    def _network_manager_device_path(self, interface: str) -> str:
        output = self._run(
            (
                "busctl",
                "--system",
                "call",
                NETWORK_MANAGER_SERVICE,
                NETWORK_MANAGER_PATH,
                NETWORK_MANAGER_SERVICE,
                "GetDeviceByIpIface",
                "s",
                interface,
            ),
            operation="wifi.scan.device_path",
            timeout=3,
        )
        path = parse_busctl_object_path(output)
        if path is None:
            raise NetworkBackendError(
                "INVALID_RESPONSE",
                self.backend_name,
                "wifi.scan.device_path",
                "chemin D-Bus NetworkManager Wi-Fi invalide",
            )
        return path

    def _last_scan(self, device_path: str, *, timeout: float) -> int:
        output = self._run(
            (
                "busctl",
                "--system",
                "get-property",
                NETWORK_MANAGER_SERVICE,
                device_path,
                NETWORK_MANAGER_WIRELESS_INTERFACE,
                "LastScan",
            ),
            operation="wifi.scan.last_scan",
            timeout=timeout,
        )
        value = parse_busctl_int64(output)
        if value is None:
            raise NetworkBackendError(
                "INVALID_RESPONSE",
                self.backend_name,
                "wifi.scan.last_scan",
                "timestamp LastScan NetworkManager invalide",
            )
        return value

    def _wait_for_scan_completion(
        self,
        device_path: str,
        previous_last_scan: int,
        interface: str,
    ) -> int:
        deadline = self._clock() + self._scan_completion_timeout
        while True:
            remaining = deadline - self._clock()
            if remaining <= 0:
                self._raise_scan_timeout(interface, previous_last_scan)
            current = self._last_scan(
                device_path,
                timeout=max(0.1, min(2.0, remaining)),
            )
            if current > previous_last_scan:
                return current
            remaining = deadline - self._clock()
            if remaining <= 0:
                self._raise_scan_timeout(interface, previous_last_scan)
            self._sleeper(min(self._scan_poll_interval, remaining))

    def _raise_scan_timeout(self, interface: str, previous_last_scan: int) -> None:
        raise NetworkBackendError(
            "TIMEOUT",
            self.backend_name,
            "wifi.scan.wait",
            "le scan Wi-Fi NetworkManager n'a pas signale sa completion",
            retryable=True,
            details={
                "interface": interface,
                "previous_last_scan": previous_last_scan,
                "timeout_seconds": self._scan_completion_timeout,
            },
        )

    def _enrich_active_profiles(
        self,
        profiles: Sequence[SavedNetwork],
    ) -> tuple[SavedNetwork, ...]:
        enriched: list[SavedNetwork] = []
        detail_count = 0
        for profile in profiles:
            if (
                profile.interface is None
                or detail_count >= MAX_PROFILE_DETAILS
            ):
                enriched.append(profile)
                continue
            detail_count += 1
            try:
                enriched.append(self.profile_details(profile))
            except NetworkBackendError:
                enriched.append(profile)
        return tuple(enriched)

    def _saved_wifi_ssids(
        self,
        profiles: Sequence[SavedNetwork],
    ) -> tuple[str, ...]:
        saved: list[str] = []
        detail_count = 0
        for profile in profiles:
            if profile.network_type not in {"wifi", "802-11-wireless"}:
                continue
            if detail_count >= MAX_PROFILE_DETAILS:
                break
            detail_count += 1
            try:
                details = self.profile_details(profile)
            except NetworkBackendError:
                continue
            if details.ssid:
                saved.append(details.ssid)
        return tuple(dict.fromkeys(saved))

    def _run(self, args: Sequence[str], *, operation: str, timeout: float) -> str:
        return self._runner.run(
            args,
            timeout=timeout,
            backend=self.backend_name,
            operation=operation,
        ).stdout


def _first(record: dict[str, list[str]], key: str) -> str:
    values = record.get(key, ())
    return values[0] if values else ""


def _values(record: dict[str, list[str]], key: str) -> tuple[str, ...]:
    return tuple(value for value in record.get(key, ()) if value not in {"", "--"})


def _none_value(value: str) -> str | None:
    return None if value in {"", "--"} else value


def _split_list_values(values: Sequence[str]) -> tuple[str, ...]:
    result: list[str] = []
    for value in values:
        result.extend(item.strip() for item in value.split(",") if item.strip())
    return tuple(dict.fromkeys(result))


def _optional_int(value: str) -> int | None:
    match = re.fullmatch(r"\s*([+-]?[0-9]+)(?:\s*MHz)?\s*", value, re.IGNORECASE)
    if match is None:
        return None
    return int(match.group(1))


def _frequency_band(frequency: int | None) -> str:
    if frequency is None:
        return "INCONNU"
    if frequency < 3_000:
        return "2.4 GHz"
    if frequency < 5_925:
        return "5 GHz"
    return "6 GHz"


def _normalize_security(value: str) -> str:
    normalized = value.strip().upper()
    if normalized in {"", "--", "NONE", "OPEN"}:
        return "OPEN"
    return normalized.replace("  ", " ")


def _key_management(security: str) -> str | None:
    normalized = _normalize_security(security)
    if normalized == "OPEN":
        return None
    if "802.1X" in normalized or "ENTERPRISE" in normalized:
        raise NetworkBackendError(
            "UNSUPPORTED_SECURITY",
            "NetworkManager",
            "wifi.connect",
            "les reseaux Wi-Fi entreprise exigent un profil 802.1X dedie",
        )
    if "WEP" in normalized:
        raise NetworkBackendError(
            "UNSUPPORTED_SECURITY",
            "NetworkManager",
            "wifi.connect",
            "WEP n'est pas pris en charge par OSYN",
        )
    return "sae" if "WPA3" in normalized or "SAE" in normalized else "wpa-psk"


def _validate_ssid(value: str) -> None:
    if (
        not isinstance(value, str)
        or not value
        or len(value.encode("utf-8")) > 32
        or any(ord(character) < 32 for character in value)
    ):
        raise ValueError("SSID invalide")


def _validate_bssid(value: str) -> None:
    fields = value.split(":")
    if len(fields) != 6 or any(len(item) != 2 or not all(c in "0123456789abcdefABCDEF" for c in item) for item in fields):
        raise ValueError("BSSID invalide")


def _validate_interface(value: str) -> None:
    if not INTERFACE_PATTERN.fullmatch(value):
        raise ValueError("nom d'interface invalide")


def _validate_uuid(value: str) -> None:
    try:
        uuid_module.UUID(value)
    except (ValueError, AttributeError) as exc:
        raise ValueError("UUID de profil invalide") from exc


def _validate_profile_name(value: str) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > 80 or "\0" in value:
        raise ValueError("nom de profil invalide")


def _profile_name(ssid: str, bssid: str) -> str:
    suffix = bssid.replace(":", "")[-4:]
    return f"OSYN WiFi {ssid[:48]} {suffix}"
