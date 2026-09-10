from .protocol import ProtocolFailure
from binascii import hexlify, unhexlify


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
    def __init__(self, machine, bus_factory=None, clock=None):
        self.pin = machine.Pin(15, machine.Pin.IN)
        if bus_factory is None:
            from onewire import OneWire
            bus_factory = OneWire
        self.bus = bus_factory(self.pin)
        if clock is None:
            import time
            clock = time
        self.clock = clock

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

    def _target(self, rom, page):
        try:
            value = unhexlify(rom)
        except (ValueError, TypeError):
            raise ProtocolFailure("INVALID_ARGUMENT", "ROM invalide")
        pages = {6: 16, 8: 4}.get(value[0] if len(value) == 8 else -1)
        if len(value) != 8 or crc8(value) or pages is None:
            raise ProtocolFailure("IBUTTON_FAMILY", "Mémoire DS1992/DS1993 uniquement ; ROM non inscriptible")
        if type(page) is not int or not 0 <= page < pages:
            raise ProtocolFailure("INVALID_ARGUMENT", "page hors limites")
        if self.read().get("rom") != rom.upper():
            raise ProtocolFailure("IBUTTON_CHANGED", "Token absent ou remplacé")
        return value, page * 32

    def _select(self, rom):
        if not self.bus.reset():
            raise ProtocolFailure("IBUTTON_REMOVED", "Token retiré")
        self.bus.writebyte(0x55)
        for value in rom:
            self.bus.writebyte(value)

    def _memory(self, rom, offset):
        self._select(rom)
        self.bus.writebyte(0xF0)
        self.bus.writebyte(offset & 255)
        self.bus.writebyte(offset >> 8)
        return bytes(self.bus.readbyte() for _ in range(32))

    def read_page(self, rom, page):
        try:
            value, offset = self._target(rom, page)
            first = self._memory(value, offset)
            if first != self._memory(value, offset):
                raise ProtocolFailure("IBUTTON_MEMORY", "Lectures mémoire instables")
            self._target(rom, page)
            return {"rom": rom.upper(), "page": page, "data": hexlify(first).decode().upper(), "repeated_read_match": True}
        finally:
            self.bus.reset()

    def write_page(self, rom, page, data):
        # DS1992/3 SRAM is internally battery powered. No EEPROM strong pull-up
        # or generic writable-ROM command is used. Maximum one 32-byte page.
        try:
            try:
                data = unhexlify(data)
            except (ValueError, TypeError):
                raise ProtocolFailure("INVALID_ARGUMENT", "page hexadécimale invalide")
            if len(data) != 32:
                raise ProtocolFailure("INVALID_ARGUMENT", "page de 32 octets requise")
            value, offset = self._target(rom, page)
            self._select(value)
            for byte in (0x0F, offset & 255, offset >> 8):
                self.bus.writebyte(byte)
            for byte in data:
                self.bus.writebyte(byte)
            self._select(value)
            self.bus.writebyte(0xAA)
            ta1, ta2, es = (self.bus.readbyte() for _ in range(3))
            observed = bytes(self.bus.readbyte() for _ in range(32))
            if (ta1 | ta2 << 8) != offset or es != 31 or observed != data:
                raise ProtocolFailure("IBUTTON_SCRATCHPAD", "Vérification du scratchpad échouée ; copie refusée")
            self._select(value)
            for byte in (0x55, ta1, ta2, es):
                self.bus.writebyte(byte)
            # Datasheet copy completes independently of the host. Read-back is
            # always bounded and performed before reporting the page verified.
            self.clock.sleep_ms(5)
            result = self.read_page(rom, page)
            if result["data"] != hexlify(data).decode().upper():
                raise ProtocolFailure("IBUTTON_VERIFY", "Écriture non confirmée par relecture")
            return {"written": True, "verified": True, "page": page}
        finally:
            self.bus.reset()
