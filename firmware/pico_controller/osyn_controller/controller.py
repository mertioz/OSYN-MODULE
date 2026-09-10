from .constants import (
    BUZZER_TONE, BUZZER_MIN_HZ, BUZZER_MAX_HZ, BUZZER_MIN_MS, BUZZER_MAX_MS,
    LED_BLINK,
    LED_GET,
    LED_SET,
    SYSTEM_GET_CAPABILITIES,
    SYSTEM_GET_HEALTH,
    SYSTEM_GET_INFO,
    SYSTEM_PING,
    SYSTEM_REBOOT,
)
from .protocol import ProtocolFailure


class PicoController:
    def __init__(self, hardware):
        self.hardware = hardware

    def dispatch(self, request):
        command = request["command"]
        payload = request["payload"]
        if command in ("ir.observe", "subghz.observe", "ir.capture", "ir.transmit", "ibutton.read", "ibutton.read_page", "ibutton.write_page", "subghz.check",
                       "subghz.capture", "subghz.transmit", "tools.stop"):
            return self.hardware.tool_command(command, payload), None
        if command == BUZZER_TONE:
            _require_keys(payload, ("frequency_hz", "duration_ms"), ())
            frequency = payload["frequency_hz"]
            duration = payload["duration_ms"]
            if type(frequency) is not int or not BUZZER_MIN_HZ <= frequency <= BUZZER_MAX_HZ:
                raise ProtocolFailure("INVALID_ARGUMENT", "fréquence buzzer hors limites")
            if type(duration) is not int or not BUZZER_MIN_MS <= duration <= BUZZER_MAX_MS:
                raise ProtocolFailure("INVALID_ARGUMENT", "durée buzzer hors limites")
            return self.hardware.buzzer_tone(frequency, duration), None
        if command == SYSTEM_PING:
            _require_keys(payload, (), ("sequence",))
            result = {"status": "ok"}
            if "sequence" in payload:
                result["sequence"] = payload["sequence"]
            return result, None
        if command == SYSTEM_GET_INFO:
            _require_empty(payload)
            return self.hardware.get_info(), None
        if command == SYSTEM_GET_HEALTH:
            _require_empty(payload)
            return self.hardware.get_health(), None
        if command == SYSTEM_GET_CAPABILITIES:
            _require_empty(payload)
            return self.hardware.get_capabilities(), None
        if command == SYSTEM_REBOOT:
            _require_empty(payload)
            return {"scheduled": True}, self.hardware.reboot
        if command == LED_GET:
            _require_empty(payload)
            return {"state": self.hardware.led_get()}, None
        if command == LED_SET:
            _require_keys(payload, ("state",), ())
            if type(payload["state"]) is not bool:
                raise ProtocolFailure("INVALID_ARGUMENT", "state booléen requis")
            return {"state": self.hardware.led_set(payload["state"])}, None
        if command == LED_BLINK:
            _require_keys(payload, (), ("count", "interval_ms"))
            count = payload.get("count", 2)
            interval_ms = payload.get("interval_ms", 150)
            if type(count) is not int or not 1 <= count <= 10:
                raise ProtocolFailure("INVALID_ARGUMENT", "count attendu entre 1 et 10")
            if type(interval_ms) is not int or not 20 <= interval_ms <= 1000:
                raise ProtocolFailure("INVALID_ARGUMENT", "interval_ms attendu entre 20 et 1000")
            if count * interval_ms * 2 > 5000:
                raise ProtocolFailure("INVALID_ARGUMENT", "diagnostic LED limité à 5 secondes")
            return self.hardware.led_blink(count, interval_ms), None
        raise ProtocolFailure("UNSUPPORTED_COMMAND", "commande non prise en charge")


def _require_empty(payload):
    if payload:
        raise ProtocolFailure("INVALID_ARGUMENT", "payload vide requis")


def _require_keys(payload, required, optional):
    keys = set(payload)
    if not set(required).issubset(keys) or not keys.issubset(set(required) | set(optional)):
        raise ProtocolFailure("INVALID_ARGUMENT", "arguments de commande invalides")
