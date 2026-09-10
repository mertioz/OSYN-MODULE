"""OSYN V1 SPI0 CC1101: one fixed 433.92 MHz OOK profile.

TI SWRS061I sections 10, 16, 27 and 29. No arbitrary register command,
continuous TX, frequency sweep or high-band profile is exposed.
"""
from .protocol import ProtocolFailure
from .pulses import PulseReceiver

FREQUENCY_HZ = 433920000
# 26 MHz crystal, ~4.8 kBaud, 270 kHz RX bandwidth, asynchronous OOK.
PROFILE = ((0x00, 0x2E), (0x02, 0x0D), (0x07, 0x00), (0x08, 0x30),
           (0x0B, 0x06), (0x0D, 0x10), (0x0E, 0xB0), (0x0F, 0x71),
           (0x10, 0x67), (0x11, 0x83), (0x12, 0x30), (0x13, 0x22),
           (0x14, 0xF8), (0x18, 0x18), (0x19, 0x16), (0x1B, 0x07),
           (0x1C, 0x00), (0x1D, 0x91), (0x21, 0x56), (0x22, 0x11),
           (0x23, 0xE9), (0x24, 0x2A), (0x25, 0x00), (0x26, 0x1F),
           (0x2C, 0x81), (0x2D, 0x35), (0x2E, 0x09))


class CC1101:
    def __init__(self, machine, clock):
        self.machine = machine
        self.clock = clock
        self.cs = machine.Pin(17, machine.Pin.OUT, value=1)
        self.miso = machine.Pin(16, machine.Pin.IN)
        self.gdo = machine.Pin(20, machine.Pin.IN)
        self.gdo2 = machine.Pin(21, machine.Pin.IN)
        self.spi = machine.SPI(0, baudrate=1000000, polarity=0, phase=0,
                               sck=machine.Pin(18), mosi=machine.Pin(19), miso=self.miso)
        self.receiver = PulseReceiver(machine, clock)
        self.verified = False
        self.last_tx_ms = None
        self.transmitting = False
        self.last_health = {"verified": False, "status": "not_checked"}
        from .observer import EdgeObserver, ActivityDetector
        self.observer = EdgeObserver(machine, clock, self.gdo, active_level=1, gap_us=15000)
        self.activity = ActivityDetector()
        self.activity_events = []
        self.last_sample = None

    def observe(self):
        if not self.observer.enabled:
            self.configure()  # Only a real successful register preflight permits RX.
            self.gdo.init(self.machine.Pin.IN)
            self.strobe(0x34)
            self.clock.sleep_ms(3)
            if self.read_status(0x35) & 0x1F != 13:
                self.stop()
                raise ProtocolFailure("CC1101_RX_STATE", "La radio ne confirme pas RX")
            self.observer.start()
        self.service()
        result = self.observer.poll()
        result["activity"] = self.activity_events[:4]
        self.activity_events = self.activity_events[4:]
        result.update(frequency_hz=FREQUENCY_HZ, modulation="OOK", verified=self.verified)
        return result

    def service(self):
        if not self.observer.enabled:
            return
        self.observer.service()
        now = self.clock.ticks_ms()
        if self.last_sample is not None and self.clock.ticks_diff(now, self.last_sample) < 50:
            return
        self.last_sample = now
        try:
            if self.read_status(0x35) & 0x1F != 13:
                raise ProtocolFailure("CC1101_RX_STATE", "État RX radio perdu")
            value = self.read_status(0x34)
            rssi = (value - 256 if value >= 128 else value) / 2 - 74
            event = self.activity.sample(rssi, now, self.clock.ticks_diff)
            if event is not None:
                self.activity_events = (self.activity_events + [event])[-8:]
        except Exception:
            self.stop()
            self.verified = False
            raise

    def _transfer(self, data):
        reply = bytearray(len(data))
        self.cs.value(0)
        try:
            start = self.clock.ticks_us()
            while self.miso.value():
                if self.clock.ticks_diff(self.clock.ticks_us(), start) > 10000:
                    raise ProtocolFailure("CC1101_TIMEOUT", "CC1101 ne répond pas sur SPI0")
                self.clock.sleep_us(10)
            self.spi.write_readinto(bytes(data), reply)
            return reply
        finally:
            self.cs.value(1)

    def strobe(self, value):
        return self._transfer((value,))[0]

    def read_status(self, address):
        return self._transfer((address | 0xC0, 0))[1]

    def write(self, address, value):
        self._transfer((address, value))

    def check(self):
        self.observer.stop()
        self.verified = False
        readings = []
        try:
            part = self.read_status(0x30)
            version = self.read_status(0x31)
            readings.append([part, version])
            if part != 0 or version in (0, 255):
                # TI manual reset sequence. Keep both observations so diagnostics
                # distinguish an initialization problem from a stuck SPI bus.
                self.cs.value(1)
                self.clock.sleep_us(40)
                self.cs.value(0)
                self.clock.sleep_us(10)
                self.cs.value(1)
                self.clock.sleep_us(40)
                self.strobe(0x30)
                self.clock.sleep_ms(1)
                part = self.read_status(0x30)
                version = self.read_status(0x31)
                readings.append([part, version])
            if part != 0 or version in (0, 255):
                reason = "Réponse SPI nulle" if part == 0 and version == 0 else "Identité CC1101 non prise en charge"
                raise ProtocolFailure("CC1101_ID", reason,
                                      details={"identity_reads": readings, "spi_hz": 1000000, "expected_partnum": 0,
                                               "classification": "zero_response" if part == 0 and version == 0 else "unsupported_identity"})
            repeated = [self.read_status(0x30), self.read_status(0x31)]
            if repeated != [part, version]:
                raise ProtocolFailure("CC1101_UNSTABLE", "Réponses SPI instables",
                                      details={"identity_reads": readings + [repeated]})
            self.strobe(0x36)
            self.clock.sleep_ms(1)
            state = self.read_status(0x35) & 0x1F
            if state != 1:
                raise ProtocolFailure("CC1101_STATE", "La radio ne confirme pas son état de repos",
                                      details={"partnum": part, "version": version, "marcstate": state})
            # Verify the register interface even for stable clone revision IDs.
            # CHANNR is restored, and RF remains IDLE throughout this check.
            channel = self._transfer((0x8A, 0))[1]
            try:
                for value in (0x55, 0xAA):
                    self.write(0x0A, value)
                    observed = self._transfer((0x8A, 0))[1]
                    if observed != value:
                        raise ProtocolFailure("CC1101_REGISTERS", "Lecture/écriture SPI incohérente",
                                              details={"partnum": part, "version": version, "expected": value, "observed": observed})
            finally:
                self.write(0x0A, channel)
            self.verified = True
            self.last_health = {"verified": True, "status": "spi_ok", "partnum": part, "version": version,
                                "identity_reads": readings + [repeated], "register_roundtrip": True, "marcstate": state}
            return dict(self.last_health)
        except Exception as error:
            self.last_health = {"verified": False, "status": "unavailable", "identity_reads": readings,
                                "error": getattr(error, "code", "SPI_ERROR")}
            raise

    def configure(self):
        self.check()
        self.strobe(0x36)  # IDLE before changing profile.
        self.strobe(0x30)  # Reset, bounded CHIP_RDYn wait on the next transfer.
        for address, value in PROFILE:
            self.write(address, value)
        # ASK low/high PA entries: 0 and -10 dBm at 433 MHz (TI table 39).
        self._transfer((0x7E, 0x00, 0x34))

    def capture(self, duration_ms):
        resume = self.observer.enabled
        self.observer.stop()
        try:
            self.configure()
            self.gdo.init(self.machine.Pin.IN)
            self.strobe(0x34)  # RX, never TX during listen or diagnostics.
            self.clock.sleep_ms(3)
            raw_rssi = self.read_status(0x34)
            rssi = (raw_rssi - 256 if raw_rssi >= 128 else raw_rssi) // 2 - 74
            result = self.receiver.capture(self.gdo, duration_ms, active_level=1, gap_us=15000)
            result.update({"frequency_hz": FREQUENCY_HZ, "modulation": "OOK", "rssi_dbm": rssi})
            return result
        finally:
            self.stop()
            if resume:
                self.observe()

    def transmit(self, pulses):
        now = self.clock.ticks_ms()
        if self.last_tx_ms is not None and self.clock.ticks_diff(now, self.last_tx_ms) < 10000:
            raise ProtocolFailure("RADIO_COOLDOWN", "attendre dix secondes entre deux envois")
        resume = self.observer.enabled
        self.observer.stop()
        try:
            self.configure()
            # High impedance GDO before changing Pico input to output.
            self.write(0x02, 0x2E)
            self.gdo.init(self.machine.Pin.OUT, value=0)
            self.transmitting = True
            self.last_tx_ms = now
            self.strobe(0x35)
            self.clock.sleep_ms(2)
            for index, duration in enumerate(pulses):
                self.gdo.value(1 if index % 2 == 0 else 0)
                self.clock.sleep_us(duration)
            return {"sent": True, "active": False, "frequency_hz": FREQUENCY_HZ,
                    "power_dbm": -10, "duration_us": sum(pulses)}
        finally:
            self.stop()
            if resume:
                self.observe()

    def stop(self):
        self.observer.stop()
        self.receiver.stop()
        was_transmitting = self.transmitting
        if was_transmitting:
            self.gdo.value(0)  # PATABLE[0]=0 even if the SPI stop fails.
        try:
            if self.verified:
                self.strobe(0x36)
            self.transmitting = False
        finally:
            if not self.transmitting:
                self.gdo.init(self.machine.Pin.IN)
            self.cs.value(1)
