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
                instance = IButton(self.machine)
            else:
                from .cc1101 import CC1101
                instance = CC1101(self.machine, self.clock)
            self.instances[name] = instance
        return self.instances[name]

    def dispatch(self, command, payload):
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
