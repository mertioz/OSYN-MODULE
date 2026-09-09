from .protocol import ProtocolFailure


def crc8(data):
    crc = 0
    for value in data:
        for _ in range(8):
            mix = (crc ^ value) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
            value >>= 1
    return crc


class IButton:
    def __init__(self, machine, bus_factory=None):
        self.pin = machine.Pin(15, machine.Pin.IN)
        if bus_factory is None:
            from onewire import OneWire
            bus_factory = OneWire
        self.bus = bus_factory(self.pin)

    def read(self):
        # One physical probe / one token. A bus collision is rejected by CRC;
        # READ ROM does not read memory or imply that the token is writable.
        try:
            if not self.bus.reset():
                return {"status": "idle"}
            self.bus.writebyte(0x33)
            rom = bytes(self.bus.readbyte() for _ in range(8))
            if rom in (bytes(8), b"\xff" * 8) or crc8(rom):
                raise ProtocolFailure("IBUTTON_CRC", "ROM invalide ou plusieurs composants sur la sonde")
            return {"status": "read", "rom": "".join("%02X" % b for b in rom), "memory_read": False}
        finally:
            self.bus.reset()
