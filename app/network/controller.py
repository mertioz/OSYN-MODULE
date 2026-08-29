from __future__ import annotations

from app.network.models import (
    BluetoothPairingConfirmation,
    BluetoothPairingRequest,
    PairingMode,
)
from app.network.service import NetworkService
from app.runtime.models import JobRecord


class NetworkActionController:
    """UI-independent explicit action facade for the Network Center."""

    def __init__(self, service: NetworkService) -> None:
        self.service = service

    def scan_wifi(self) -> JobRecord:
        return self.service.submit_wifi_scan()

    def set_wifi_power(self, enabled: bool, *, confirmed: bool) -> JobRecord:
        return self.service.submit_wifi_power(
            enabled,
            acknowledge_disconnect=confirmed,
        )

    def connect_wifi(
        self,
        *,
        ssid: str,
        bssid: str,
        interface: str,
        security: str,
        password: str | None,
        profile_uuid: str | None = None,
        confirmed: bool,
    ) -> JobRecord:
        return self.service.submit_wifi_connect(
            ssid=ssid,
            bssid=bssid,
            interface=interface,
            security=security,
            password=password,
            profile_uuid=profile_uuid,
            acknowledge_disconnect=confirmed,
        )

    def disconnect_wifi(self, interface: str, *, confirmed: bool) -> JobRecord:
        return self.service.submit_wifi_disconnect(
            interface,
            acknowledge_disconnect=confirmed,
        )

    def activate_profile(self, profile_uuid: str, interface: str, *, confirmed: bool) -> JobRecord:
        return self.service.submit_profile_activate(
            profile_uuid,
            interface,
            acknowledge_disconnect=confirmed,
        )

    def forget_profile(self, profile_uuid: str) -> JobRecord:
        return self.service.submit_profile_forget(profile_uuid)

    def scan_bluetooth(self, duration: int = 8) -> JobRecord:
        return self.service.submit_bluetooth_scan(duration)

    def set_bluetooth_power(self, powered: bool) -> JobRecord:
        return self.service.submit_bluetooth_power(powered)

    def unblock_bluetooth(self) -> JobRecord:
        return self.service.submit_bluetooth_unblock()

    def pair_bluetooth(
        self,
        address: str,
        *,
        mode: str,
        accepted: bool,
        pin_or_passkey: str | None = None,
        confirmation: BluetoothPairingConfirmation | None = None,
    ) -> JobRecord:
        from app.network.models import SecretText

        selected = PairingMode(mode)
        secret = SecretText(pin_or_passkey) if pin_or_passkey else None
        return self.service.submit_bluetooth_pair(
            BluetoothPairingRequest(
                address,
                selected,
                accepted,
                secret,
                confirmation,
            )
        )

    def trust_bluetooth(self, address: str, trusted: bool) -> JobRecord:
        return self.service.submit_bluetooth_trust(address, trusted)

    def connect_bluetooth(self, address: str, connected: bool) -> JobRecord:
        return self.service.submit_bluetooth_connect(address, connected)

    def remove_bluetooth(self, address: str) -> JobRecord:
        return self.service.submit_bluetooth_remove(address)

    def configure_lan(
        self,
        *,
        interface: str,
        profile_name: str,
        method: str,
        address: str | None = None,
        gateway: str | None = None,
        dns: tuple[str, ...] = (),
        confirmed: bool,
    ) -> JobRecord:
        return self.service.submit_lan_profile(
            interface=interface,
            profile_name=profile_name,
            method=method,
            address=address,
            gateway=gateway,
            dns=dns,
            acknowledge_disconnect=confirmed,
        )

    def activate_lan_profile(
        self,
        profile_uuid: str,
        interface: str,
        *,
        confirmed: bool,
    ) -> JobRecord:
        return self.service.submit_lan_activate(
            profile_uuid,
            interface,
            acknowledge_disconnect=confirmed,
        )

    def forget_lan_profile(self, profile_uuid: str) -> JobRecord:
        return self.service.submit_lan_forget(profile_uuid)
