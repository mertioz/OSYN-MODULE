"""Allowlisted V1 capture commands; all work finishes before its response."""
from .protocol import ProtocolFailure


def integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ProtocolFailure("INVALID_ARGUMENT", "valeur entière hors limites")
    return value


def pulses(value, maximum):
    if not isinstance(value, list) or not 3 <= len(value) <= 1024 or len(value) % 2 != 1:
        raise ProtocolFailure("INVALID_ARGUMENT", "signal attendu : 3–1023 durées, fin sur une impulsion")
    for item in value:
        integer(item, 50, 30000)
    if sum(value) > maximum:
        raise ProtocolFailure("INVALID_ARGUMENT", "durée totale du signal dépassée")
    return value


class ToolHardware:
    def __init__(self, machine, clock):
        self.machine = machine
        self.clock = clock
        self.instances = {}

    def _get(self, name):
        if name not in self.instances:
            if name == "ir":
                from .infrared import Infrared
                instance = Infrared(self.machine, self.clock)
            elif name == "ibutton":
                from .ibutton import IButton
                instance = IButton(self.machine, clock=self.clock)
            else:
                from .cc1101 import CC1101
                instance = CC1101(self.machine, self.clock)
            self.instances[name] = instance
        return self.instances[name]

    def dispatch(self, command, payload):
        if command in ("ir.observe", "subghz.observe"):
            if payload:
                raise ProtocolFailure("INVALID_ARGUMENT", "payload vide requis")
            return self._get("ir" if command.startswith("ir.") else "radio").observe()
        if command in ("ir.capture", "subghz.capture"):
            if set(payload) != {"duration_ms"}:
                raise ProtocolFailure("INVALID_ARGUMENT", "duration_ms requis")
            duration = integer(payload["duration_ms"], 50, 700)
            return self._get("ir" if command.startswith("ir.") else "radio").capture(duration)
        if command in ("ir.transmit", "subghz.transmit"):
            if set(payload) != {"pulses_us"}:
                raise ProtocolFailure("INVALID_ARGUMENT", "pulses_us requis")
            values = pulses(payload["pulses_us"], 200000 if command.startswith("ir.") else 100000)
            return self._get("ir" if command.startswith("ir.") else "radio").transmit(values)
        if command == "ibutton.read":
            if payload:
                raise ProtocolFailure("INVALID_ARGUMENT", "payload vide requis")
            return self._get("ibutton").read()
        if command in ("ibutton.read_page", "ibutton.write_page"):
            expected = {"rom", "page"} if command.endswith("read_page") else {"rom", "page", "data", "confirmed"}
            if set(payload) != expected or not isinstance(payload["rom"], str) or len(payload["rom"]) != 16:
                raise ProtocolFailure("INVALID_ARGUMENT", "ROM et page requises")
            integer(payload["page"], 0, 15)
            if command.endswith("read_page"):
                return self._get("ibutton").read_page(payload["rom"], payload["page"])
            if payload["confirmed"] is not True:
                raise ProtocolFailure("CONFIRM_REQUIRED", "Confirmation explicite requise")
            return self._get("ibutton").write_page(payload["rom"], payload["page"], payload["data"])
        if command == "subghz.check":
            if payload:
                raise ProtocolFailure("INVALID_ARGUMENT", "payload vide requis")
            return self._get("radio").check()
        if command == "tools.stop":
            if payload:
                raise ProtocolFailure("INVALID_ARGUMENT", "payload vide requis")
            self.stop()
            return {"active": False}
        raise ProtocolFailure("UNSUPPORTED_COMMAND", "commande non prise en charge")

    def stop(self):
        for instance in self.instances.values():
            stop = getattr(instance, "stop", None)
            if stop:
                stop()

    def start_passive(self):
        # IR has no SPI dependency. Radio preflight is performed on host request.
        try:
            self._get("ir").observe()
        except Exception:
            pass  # Optional hardware must not prevent the controller handshake.

    def service(self):
        for name in ("ir", "radio"):
            instance = self.instances.get(name)
            if instance is not None:
                try:
                    instance.service()
                except Exception:
                    instance.stop()

    def status(self):
        values = {}
        ir = self.instances.get("ir")
        if ir is not None:
            values["infrared"] = {"initialized": True, "rx_gpio": 13, "tx_gpio": 14,
                                  "receiving": ir.receiver.pin is not None or ir.observer.enabled,
                                  "observer_dropped": ir.observer.dropped, "observer_queued": len(ir.observer.frames), "pwm_active": ir.pwm is not None,
                                  "tx_level": ir.tx.value()}
        ibutton = self.instances.get("ibutton")
        if ibutton is not None:
            values["ibutton"] = {"initialized": True, "data_gpio": 15, "line_level": ibutton.pin.value()}
        radio = self.instances.get("radio")
        if radio is not None:
            values["cc1101_433"] = dict(radio.last_health)
            values["cc1101_433"].update({"receiving": radio.receiver.pin is not None or radio.observer.enabled,
                                        "transmitting": radio.transmitting, "cs_high": bool(radio.cs.value())})
            if radio.verified:
                try:
                    values["cc1101_433"]["current_marcstate"] = radio.read_status(0x35) & 0x1F
                except Exception as error:
                    values["cc1101_433"].update({"verified": False, "status": "unavailable", "error": getattr(error, "code", "SPI_ERROR")})
        return values
