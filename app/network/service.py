from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.network.bluez import BlueZBackend
from app.network.errors import NetworkBackendError
from app.network.models import BluetoothPairingRequest, SecretText, normalize_mac
from app.network.networkmanager import NetworkManagerBackend
from app.runtime.jobs import JobContext
from app.runtime.models import JobRecord, LogicalResource
from app.runtime.service import RuntimeService


class NetworkService:
    """Coordinates unprivileged system backends through bounded runtime jobs."""

    def __init__(
        self,
        runtime: RuntimeService,
        *,
        network_manager: NetworkManagerBackend | None = None,
        bluez: BlueZBackend | None = None,
    ) -> None:
        self.runtime = runtime
        self.network_manager = network_manager or NetworkManagerBackend()
        self.bluez = bluez or BlueZBackend()
        self._wifi_scan: list[dict[str, Any]] = []
        self._bluetooth_scan: list[dict[str, Any]] = []
        self._removed_bluetooth_devices: set[str] = set()
        self._lock = threading.RLock()
        self._logger = logging.getLogger("osyn.network")

    def snapshot(self) -> dict[str, Any]:
        manager = self._safe_status("NetworkManager", self.network_manager.status)
        bluez = self._safe_status("BlueZ", self.bluez.status)
        with self._lock:
            wifi_scan = [dict(item) for item in self._wifi_scan]
            bluetooth_scan = [dict(item) for item in self._bluetooth_scan]
            removed_bluetooth_devices = set(self._removed_bluetooth_devices)
        wifi = dict(manager.get("wifi", {})) if isinstance(manager.get("wifi"), Mapping) else {}
        wifi["access_points"] = _reconcile_wifi_scan(
            wifi_scan,
            wifi.get("current"),
            wifi.get("saved"),
        )
        bluetooth = dict(bluez)
        known_devices = {
            str(item.get("address", "")).upper(): dict(item)
            for item in bluez.get("devices", ())
            if isinstance(item, Mapping)
            and str(item.get("address", "")).upper()
            not in removed_bluetooth_devices
        }
        for item in bluetooth_scan:
            if not isinstance(item, Mapping):
                continue
            address = str(item.get("address", "")).upper()
            if not address or address in removed_bluetooth_devices:
                continue
            authoritative = known_devices.get(address)
            known_devices[address] = (
                _merge_bluetooth_device(item, authoritative)
                if authoritative is not None
                else dict(item)
            )
        bluetooth["devices"] = list(known_devices.values())
        overall = (
            "AVAILABLE"
            if manager.get("status") == "AVAILABLE" or bluez.get("status") == "AVAILABLE"
            else "UNAVAILABLE"
        )
        return {
            "status": overall,
            "wifi": wifi,
            "bluetooth": bluetooth,
            "lan": manager.get("lan", {"available": False, "interfaces": [], "profiles": []}),
            "privilege": {
                "ui_runs_as_root": (
                    os.name == "posix"
                    and hasattr(os, "geteuid")
                    and os.geteuid() == 0
                ),
                "mechanism": "NetworkManager/BlueZ D-Bus via system clients and polkit",
            },
        }

    def submit_wifi_scan(self) -> JobRecord:
        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 3, "Demande de scan NetworkManager")
            results = self.network_manager.scan_wifi()
            context.progress(2, 3, "Normalisation des points d'accès")
            with self._lock:
                self._wifi_scan = [item.to_dict() for item in results]
            context.progress(3, 3, "Scan Wi-Fi terminé")
            return {"operation": "wifi.scan", "count": len(results)}

        return self._submit("network.wifi.scan", job, LogicalResource.WIFI)

    def submit_wifi_power(
        self,
        enabled: bool,
        *,
        acknowledge_disconnect: bool,
    ) -> JobRecord:
        if not enabled and not acknowledge_disconnect:
            raise ValueError("confirmation de coupure Wi-Fi requise")
        return self._submit_action(
            "network.wifi.radio",
            LogicalResource.WIFI,
            lambda: self.network_manager.set_wifi_enabled(enabled),
        )

    def submit_wifi_connect(
        self,
        *,
        ssid: str,
        bssid: str,
        interface: str,
        security: str,
        password: str | None,
        profile_uuid: str | None = None,
        acknowledge_disconnect: bool,
    ) -> JobRecord:
        if not acknowledge_disconnect:
            raise ValueError("confirmation de coupure SSH/IP requise")
        secret = SecretText(password) if password else None

        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 2, "Activation explicite du réseau Wi-Fi")
            try:
                result = self.network_manager.connect_wifi(
                    ssid=ssid,
                    bssid=bssid,
                    interface=interface,
                    security=security,
                    password=secret,
                    profile_uuid=profile_uuid,
                )
            finally:
                if secret is not None:
                    secret.clear()
            context.progress(2, 2, "Connexion Wi-Fi traitée")
            return result

        try:
            return self._submit("network.wifi.connect", job, LogicalResource.WIFI)
        except Exception:
            if secret is not None:
                secret.clear()
            raise

    def submit_wifi_disconnect(self, interface: str, *, acknowledge_disconnect: bool) -> JobRecord:
        if not acknowledge_disconnect:
            raise ValueError("confirmation de coupure SSH/IP requise")
        return self._submit_action(
            "network.wifi.disconnect",
            LogicalResource.WIFI,
            lambda: self.network_manager.disconnect(interface),
        )

    def submit_profile_activate(
        self,
        profile_uuid: str,
        interface: str,
        *,
        acknowledge_disconnect: bool,
    ) -> JobRecord:
        if not acknowledge_disconnect:
            raise ValueError("confirmation de changement réseau requise")
        return self._submit_action(
            "network.profile.activate",
            LogicalResource.WIFI,
            lambda: self.network_manager.activate_profile(profile_uuid, interface),
        )

    def submit_profile_forget(self, profile_uuid: str) -> JobRecord:
        return self._submit_action(
            "network.profile.forget",
            LogicalResource.WIFI,
            lambda: self.network_manager.forget_profile(profile_uuid),
        )

    def submit_bluetooth_scan(self, duration: int = 8) -> JobRecord:
        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 2, "Découverte Bluetooth Classic + BLE")
            results = self.bluez.scan(duration)
            with self._lock:
                self._bluetooth_scan = [item.to_dict() for item in results]
                self._removed_bluetooth_devices.difference_update(
                    item.address for item in results
                )
            context.progress(2, 2, "Découverte Bluetooth terminée")
            return {"operation": "bluetooth.scan", "count": len(results)}

        return self._submit("network.bluetooth.scan", job, LogicalResource.BLUETOOTH)

    def submit_bluetooth_power(self, powered: bool) -> JobRecord:
        return self._submit_action(
            "network.bluetooth.power",
            LogicalResource.BLUETOOTH,
            lambda: self.bluez.set_powered(powered),
        )

    def submit_bluetooth_unblock(self) -> JobRecord:
        return self._submit_action(
            "network.bluetooth.rfkill_unblock",
            LogicalResource.BLUETOOTH,
            self.bluez.unblock_soft,
        )

    def submit_bluetooth_pair(self, request: BluetoothPairingRequest) -> JobRecord:
        def action() -> dict[str, Any]:
            try:
                result = self.bluez.pair(request)
                if result.get("status") == "PAIRED":
                    self._refresh_bluetooth_device(
                        request.address,
                        fallback={"paired": True},
                    )
                return result
            finally:
                if request.confirmation is not None:
                    request.confirmation.close()

        try:
            return self._submit_action(
                "network.bluetooth.pair",
                LogicalResource.BLUETOOTH,
                action,
            )
        except Exception:
            if request.secret is not None:
                request.secret.clear()
            if request.confirmation is not None:
                request.confirmation.close()
            raise

    def submit_bluetooth_trust(self, address: str, trusted: bool) -> JobRecord:
        def action() -> dict[str, Any]:
            result = self.bluez.trust(address, trusted)
            self._refresh_bluetooth_device(
                address,
                fallback={"trusted": trusted},
            )
            return result

        return self._submit_action(
            "network.bluetooth.trust",
            LogicalResource.BLUETOOTH,
            action,
        )

    def submit_bluetooth_connect(self, address: str, connected: bool) -> JobRecord:
        def action() -> dict[str, Any]:
            result = self.bluez.connect(address, connected)
            self._refresh_bluetooth_device(
                address,
                fallback={"connected": connected},
            )
            return result

        return self._submit_action(
            "network.bluetooth.connect" if connected else "network.bluetooth.disconnect",
            LogicalResource.BLUETOOTH,
            action,
        )

    def submit_bluetooth_remove(self, address: str) -> JobRecord:
        def action() -> dict[str, Any]:
            result = self.bluez.remove(address)
            normalized = normalize_mac(address)
            with self._lock:
                self._removed_bluetooth_devices.add(normalized)
                self._bluetooth_scan = [
                    item
                    for item in self._bluetooth_scan
                    if str(item.get("address", "")).upper() != normalized
                ]
            return result

        return self._submit_action(
            "network.bluetooth.remove",
            LogicalResource.BLUETOOTH,
            action,
        )

    def _refresh_bluetooth_device(
        self,
        address: str,
        *,
        fallback: Mapping[str, Any],
    ) -> None:
        normalized = normalize_mac(address)
        try:
            refreshed = self.bluez.info(normalized).to_dict()
        except Exception as exc:
            self._logger.warning(
                "Etat Bluetooth non relu apres action (%s): %s",
                type(exc).__name__,
                exc,
            )
            refreshed = {}
        with self._lock:
            self._removed_bluetooth_devices.discard(normalized)
            existing = next(
                (
                    item
                    for item in self._bluetooth_scan
                    if str(item.get("address", "")).upper() == normalized
                ),
                {"address": normalized, "name": normalized},
            )
            updated = {**existing, **refreshed, **fallback}
            self._bluetooth_scan = [
                item
                for item in self._bluetooth_scan
                if str(item.get("address", "")).upper() != normalized
            ]
            self._bluetooth_scan.append(updated)

    def submit_lan_profile(
        self,
        *,
        interface: str,
        profile_name: str,
        method: str,
        address: str | None = None,
        gateway: str | None = None,
        dns: Sequence[str] = (),
        acknowledge_disconnect: bool,
    ) -> JobRecord:
        if not acknowledge_disconnect:
            raise ValueError("confirmation de changement d'adresse requise")
        return self._submit_action(
            "network.lan.profile",
            LogicalResource.LAN,
            lambda: self.network_manager.configure_ethernet(
                interface=interface,
                profile_name=profile_name,
                method=method,
                address=address,
                gateway=gateway,
                dns=dns,
            ),
        )

    def submit_lan_activate(
        self,
        profile_uuid: str,
        interface: str,
        *,
        acknowledge_disconnect: bool,
    ) -> JobRecord:
        if not acknowledge_disconnect:
            raise ValueError("confirmation de changement d'adresse requise")
        return self._submit_action(
            "network.lan.activate",
            LogicalResource.LAN,
            lambda: self.network_manager.activate_profile(profile_uuid, interface),
        )

    def submit_lan_forget(self, profile_uuid: str) -> JobRecord:
        return self._submit_action(
            "network.lan.forget",
            LogicalResource.LAN,
            lambda: self.network_manager.forget_profile(profile_uuid),
        )

    def _submit_action(
        self,
        name: str,
        resource: LogicalResource,
        action: Callable[[], dict[str, Any]],
    ) -> JobRecord:
        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 2, "Action réseau en cours")
            result = action()
            context.progress(2, 2, "Action réseau terminée")
            return result

        return self._submit(name, job, resource)

    def _submit(
        self,
        name: str,
        job: Callable[[JobContext], dict[str, Any]],
        resource: LogicalResource,
    ) -> JobRecord:
        if any(
            not record.state.terminal and resource.value in record.resources
            for record in self.runtime.jobs_manager.list()
        ):
            raise RuntimeError(
                f"une action {resource.value} est deja en cours ou en attente"
            )
        self._logger.info("Soumission action reseau %s", name)
        return self.runtime.submit_job(name, job, resources=(resource,))

    @staticmethod
    def _safe_status(backend: str, provider: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        try:
            return provider()
        except NetworkBackendError as exc:
            return {
                "status": "UNAVAILABLE" if exc.code == "BACKEND_UNAVAILABLE" else "ERROR",
                "backend": backend,
                "error": exc.to_dict(),
            }
        except Exception as exc:
            return {
                "status": "ERROR",
                "backend": backend,
                "error": {
                    "code": "UNEXPECTED_FAILURE",
                    "backend": backend,
                    "operation": "status",
                    "message": f"{type(exc).__name__}: {exc}",
                    "retryable": False,
                    "details": {},
                },
            }


def _reconcile_wifi_scan(
    access_points: Sequence[Mapping[str, Any]],
    current_value: object,
    saved_value: object = (),
) -> list[dict[str, Any]]:
    """Apply authoritative NetworkManager current state to the in-memory scan."""

    current = current_value if isinstance(current_value, Mapping) else {}
    current_bssid = str(current.get("bssid") or "").upper()
    current_ssid = str(current.get("ssid") or "")
    saved_items = saved_value if isinstance(saved_value, Sequence) else ()
    saved_ssids = {
        str(item.get("ssid") or "")
        for item in saved_items
        if isinstance(item, Mapping) and item.get("ssid")
    }
    active_index: int | None = None
    if current_bssid:
        active_index = next(
            (
                index
                for index, item in enumerate(access_points)
                if str(item.get("bssid") or "").upper() == current_bssid
            ),
            None,
        )
    if active_index is None and current_ssid:
        active_index = next(
            (
                index
                for index, item in enumerate(access_points)
                if str(item.get("ssid") or "") == current_ssid
            ),
            None,
        )
    return [
        {
            **dict(item),
            "active": index == active_index,
            "saved": str(item.get("ssid") or "") in saved_ssids,
        }
        for index, item in enumerate(access_points)
    ]


def _merge_bluetooth_device(
    cached: Mapping[str, Any],
    authoritative: Mapping[str, Any],
) -> dict[str, Any]:
    """Keep scan metadata while overlaying current BlueZ lifecycle flags."""

    merged = dict(cached)
    for key, value in authoritative.items():
        if key in {"paired", "trusted", "connected", "blocked"}:
            merged[key] = bool(value)
        elif value is not None and value != "" and value != () and value != [] and value != {}:
            merged[key] = value
    return merged
