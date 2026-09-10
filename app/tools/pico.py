from __future__ import annotations

import time

from app.captures.analysis import analyze, decode_ibutton, validate_pulses
from app.captures.models import Capture, ToolKind
from app.devices.models import DeviceCapability
from app.microcontrol.ownership import PicoTransportMode
from app.tools.models import ToolError

CAPABILITIES = {ToolKind.INFRARED: "ir_rx", ToolKind.IBUTTON: "ibutton", ToolKind.SUBGHZ: "cc1101_433"}


class PicoToolAdapter:
    def __init__(self, microcontrol, *, allow_radio_transmit=False, monotonic=time.monotonic):
        self.micro = microcontrol
        self.allow_radio_transmit = allow_radio_transmit
        self.monotonic = monotonic

    def _device(self, kind, capability=None):
        required = capability or CAPABILITIES[ToolKind(kind)]
        return next((item for item in self.micro.devices.list()
                     if item.connected and DeviceCapability.OSYN_CONTROLLER in item.capabilities
                     and required in item.metadata.get("controller", {}).get("capabilities", ())), None)

    def status(self, kind):
        kind = ToolKind(kind)
        device = self._device(kind)
        state = self.micro.snapshot()["current"]
        if device is None:
            reason = ("Branchez le Pico." if not state.get("connected") else
                      "Connectez le Pico depuis Plus." if not state.get("controller_ready") else
                      "Le firmware Pico installé ne prend pas encore en charge cet outil.")
            return {"available": False, "state": "UNAVAILABLE", "message": reason, "can_transmit": False}
        health = self.micro.module_health(device.identifier).get(CAPABILITIES[kind], {})
        if kind is ToolKind.SUBGHZ:
            verified = health.get("verified") is True
            return {"available": verified, "state": "READY" if verified else "ERROR" if health else "UNKNOWN",
                    "message": "Prêt à écouter" if verified else "Communication radio à vérifier" if health else "Vérifiez le module radio avant d’écouter",
                    "device_id": device.identifier, "can_check": True,
                    "can_transmit": self.allow_radio_transmit and verified, "diagnostics": health}
        return {"available": True, "state": "READY", "can_read_memory": bool(self._device(kind, "ibutton_memory")) if kind is ToolKind.IBUTTON else False,
                "can_restore": bool(self._device(kind, "ibutton_memory")) if kind is ToolKind.IBUTTON else False,
                "message": "Prêt à écouter" if kind is not ToolKind.IBUTTON else "Posez un iButton sur la sonde",
                "device_id": device.identifier, "can_transmit": bool(self._device(kind, "ir_tx")) if kind is ToolKind.INFRARED else
                self.allow_radio_transmit and health.get("verified") is True if kind is ToolKind.SUBGHZ else False,
                "diagnostics": health}

    def _require(self, kind, capability=None):
        device = self._device(kind, capability)
        if device is None:
            raise ToolError("PICO_UNAVAILABLE", "Pico déconnecté ou capacité firmware non validée")
        return device

    def _request(self, device, kind, command, payload=None):
        current = self.micro.devices.get(device.identifier, require_connected=True)
        if current is None or current.endpoints != device.endpoints:
            raise ToolError("DEVICE_DISCONNECTED", "Le Pico a été déconnecté ou son port a changé.")
        try:
            result = self.micro.controller_client.request(current, command, payload or {})
        except Exception as error:
            self.micro.record_link_failure(device.identifier, error)
            details = getattr(error, "details", {}).get("remote", {}).get("details", {})
            self.micro.record_module_health(device.identifier, CAPABILITIES[kind],
                                             {**details, "status": "unavailable", "verified": False, "error": getattr(error, "code", "TOOL_ERROR")})
            raise
        return result

    def capture(self, kind, context):
        kind = ToolKind(kind)
        device = self._require(kind)
        raw = None
        decoded = {}
        deadline = self.monotonic() + 10.0
        command = {ToolKind.INFRARED: "ir.capture", ToolKind.SUBGHZ: "subghz.capture", ToolKind.IBUTTON: "ibutton.read"}[kind]
        with self.micro.transport_ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            # Every firmware window is <=700 ms. No listener survives a lost host.
            for index in range(16):
                context.check_cancelled()
                if self.monotonic() >= deadline:
                    break
                context.progress(index, 16, "Écoute en cours…" if kind is not ToolKind.IBUTTON else "En attente d’un iButton…")
                result = self._request(device, kind, command, {} if kind is ToolKind.IBUTTON else {"duration_ms": 700})
                context.check_cancelled()
                if kind is ToolKind.SUBGHZ:
                    self.micro.record_module_health(device.identifier, "cc1101_433", {"verified": True, "status": "spi_ok", "rssi_dbm": result.get("rssi_dbm")})
                if result.get("status") == "read" and kind is ToolKind.IBUTTON:
                    decoded = decode_ibutton(result.get("rom"))
                    if not decoded["crc_valid"]:
                        raise ToolError("IBUTTON_CRC", "Identifiant invalide · reposez le bouton sur la sonde")
                    raw = {"rom": decoded["rom"]}
                    self.micro.record_module_health(device.identifier, "ibutton", {"status": "rom_read", "crc_valid": True})
                    break
                if result.get("status") == "captured" and kind in {ToolKind.INFRARED, ToolKind.SUBGHZ}:
                    values = validate_pulses(result.get("pulses_us"))
                    raw = {"pulses_us": values, "truncated": bool(result.get("truncated", True))}
                    if raw["truncated"]:
                        continue
                    raw.update({"carrier_hz": 38000} if kind is ToolKind.INFRARED else {"frequency_hz": 433920000, "modulation": "OOK", "rssi_dbm": result.get("rssi_dbm")})
                    if kind is ToolKind.INFRARED:
                        self.micro.record_module_health(device.identifier, "ir_rx", {"status": "signal_received", "pulse_count": len(values)})
                    decoded = {}
                    break
                context.sleep(0.05 if kind is not ToolKind.IBUTTON else 0.5)
            else:
                raise ToolError("NO_SIGNAL", "Aucun signal complet reçu · réessayez")
            if raw is None:
                raise ToolError("NO_SIGNAL", "Aucun signal complet reçu · réessayez")
        protocol = {ToolKind.INFRARED: "IR raw", ToolKind.SUBGHZ: "OOK raw", ToolKind.IBUTTON: "1-Wire ROM"}[kind]
        return analyze(Capture(kind, protocol, raw, title={ToolKind.INFRARED: "Télécommande", ToolKind.SUBGHZ: "Signal 433 MHz", ToolKind.IBUTTON: "iButton"}[kind],
                               decoded=decoded, hardware={"backend": "osyn-pico", "profile": "osyn-v1", "device": device.name}))

    def check_radio(self, context):
        device = self._require(ToolKind.SUBGHZ)
        with self.micro.transport_ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            context.check_cancelled()
            result = self._request(device, ToolKind.SUBGHZ, "subghz.check")
            if result.get("verified") is not True:
                raise ToolError("CC1101_ID", "Identité radio non confirmée")
            self.micro.record_module_health(device.identifier, "cc1101_433", dict(result))
        return dict(result)

    def observe(self, kind):
        """One short queue drain. Firmware owns continuous RX between requests."""
        kind = ToolKind(kind)
        device = self._require(kind)
        if "passive_observers" not in device.metadata.get("controller", {}).get("capabilities", ()):
            raise ToolError("PASSIVE_FIRMWARE", "Le firmware Pico doit prendre en charge l’observation passive")
        with self.micro.transport_ownership.reserve(device.identifier, "passive-observers", PicoTransportMode.CONTROLLER):
            result = self._request(device, kind, "ir.observe" if kind is ToolKind.INFRARED else "subghz.observe")
        if kind is ToolKind.SUBGHZ and result.get("verified") is not True:
            raise ToolError("CC1101_UNVERIFIED", "La communication radio n’est pas validée")
        health = {"status": "receiving" if result.get("receiving") else "paused", "receiving": result.get("receiving"),
                  "dropped": result.get("dropped", 0)}
        if kind is ToolKind.SUBGHZ:
            health["verified"] = True
        self.micro.record_module_health(device.identifier, CAPABILITIES[kind], health)
        return result

    def stop_observers(self):
        device = self._device(ToolKind.INFRARED, "passive_observers")
        if device is not None:
            with self.micro.transport_ownership.reserve(device.identifier, "passive-observers", PicoTransportMode.CONTROLLER):
                self._request(device, ToolKind.INFRARED, "tools.stop")

    def transmit(self, capture, context, *, confirmed=False):
        if not confirmed:
            raise ToolError("CONFIRM_REQUIRED", "Confirmez le signal à envoyer")
        kind = capture.kind
        if kind not in {ToolKind.INFRARED, ToolKind.SUBGHZ}:
            raise ToolError("UNSUPPORTED", "Cet outil ne propose pas d’écriture ou d’envoi")
        if kind is ToolKind.SUBGHZ and not self.allow_radio_transmit:
            raise ToolError("RADIO_POLICY", "L’envoi radio n’est pas activé dans la configuration")
        if kind is ToolKind.SUBGHZ:
            from app.captures.semantics import replay_compatibility
            compatibility = replay_compatibility(capture)
            if not compatibility["supported"]:
                raise ToolError("RADIO_PROTOCOL", compatibility["reason"])
        if capture.raw.get("truncated", True):
            raise ToolError("PARTIAL_CAPTURE", "Un signal incomplet ne peut pas être envoyé")
        pulses = validate_pulses(capture.raw.get("pulses_us"), max_duration_us=200000 if kind is ToolKind.INFRARED else 100000)
        if len(pulses) % 2 != 1:
            raise ToolError("INVALID_SIGNAL", "Le signal doit se terminer sur une impulsion")
        if kind is ToolKind.INFRARED and capture.raw.get("carrier_hz") != 38000:
            raise ToolError("INVALID_CARRIER", "Seule la porteuse IR 38 kHz est prise en charge")
        if kind is ToolKind.SUBGHZ and (capture.raw.get("frequency_hz") != 433920000 or capture.raw.get("modulation") != "OOK"):
            raise ToolError("RADIO_POLICY", "Seul le profil 433,92 MHz OOK est autorisé")
        device = self._require(kind, "ir_tx" if kind is ToolKind.INFRARED else None)
        with self.micro.transport_ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            context.check_cancelled()
            result = self._request(device, kind, "ir.transmit" if kind is ToolKind.INFRARED else "subghz.transmit", {"pulses_us": pulses})
        if result.get("sent") is not True or result.get("active") is not False:
            raise ToolError("SEND_FAILED", "L’arrêt de l’émetteur n’a pas été confirmé")
        return {"sent": True, "active": False}

    def read_memory(self, capture, context, publish=None):
        from app.tools.ibutton_memory import IButtonSession
        device = self._require(ToolKind.IBUTTON, "ibutton_memory")
        with self.micro.transport_ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            return IButtonSession(self, device).read_capture(capture, context, publish)

    def prepare_restore(self, source, context, keys=()):
        from app.tools.ibutton_memory import IButtonSession
        device = self._require(ToolKind.IBUTTON, "ibutton_memory")
        with self.micro.transport_ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            return IButtonSession(self, device).prepare(source, context)

    def execute_restore(self, plan, context, *, confirmed=False, publish=None):
        from app.tools.ibutton_memory import IButtonSession
        from app.tools.restore import execute_plan
        device = self._require(ToolKind.IBUTTON, "ibutton_memory")
        if plan.target.get("device_id") != device.identifier:
            raise ToolError("TARGET_CHANGED", "Le Pico a changé depuis le plan.")
        with self.micro.transport_ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            session = IButtonSession(self, device, plan.target["rom"])
            return execute_plan(plan, session, context, confirmed=confirmed, publish=publish)
