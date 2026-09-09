from .pulses import PulseReceiver


class Infrared:
    def __init__(self, machine, clock):
        self.machine = machine
        self.clock = clock
        self.rx = machine.Pin(13, machine.Pin.IN)
        self.tx = machine.Pin(14, machine.Pin.OUT, value=0)
        self.receiver = PulseReceiver(machine, clock)
        self.pwm = None

    def capture(self, duration_ms):
        return self.receiver.capture(self.rx, duration_ms)

    def transmit(self, pulses):
        try:
            self.pwm = self.machine.PWM(self.tx, freq=38000, duty_u16=0)
            for index, duration in enumerate(pulses):
                self.pwm.duty_u16(21845 if index % 2 == 0 else 0)
                self.clock.sleep_us(duration)
            return {"sent": True, "pulse_count": len(pulses), "duration_us": sum(pulses), "active": False}
        finally:
            self.stop()

    def stop(self):
        self.receiver.stop()
        try:
            if self.pwm is not None:
                try:
                    self.pwm.duty_u16(0)
                finally:
                    self.pwm.deinit()
        finally:
            self.pwm = None
            self.tx.init(self.machine.Pin.OUT, value=0)
