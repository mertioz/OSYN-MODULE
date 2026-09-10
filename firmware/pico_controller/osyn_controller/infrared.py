from .pulses import PulseReceiver


class Infrared:
    def __init__(self, machine, clock):
        self.machine = machine
        self.clock = clock
        self.rx = machine.Pin(13, machine.Pin.IN)
        self.tx = machine.Pin(14, machine.Pin.OUT, value=0)
        self.receiver = PulseReceiver(machine, clock)
        self.pwm = None
        from .observer import EdgeObserver
        self.observer = EdgeObserver(machine, clock, self.rx)
        self.resume_at = None

    def observe(self):
        self.service()
        if self.resume_at is None:
            self.observer.start()
        return self.observer.poll()

    def service(self):
        if self.resume_at is not None:
            if self.clock.ticks_diff(self.clock.ticks_ms(), self.resume_at) < 150:
                return
            self.resume_at = None
            self.observer.start()
        self.observer.service()

    def capture(self, duration_ms):
        resume = self.observer.enabled
        self.observer.stop()
        try:
            return self.receiver.capture(self.rx, duration_ms)
        finally:
            if resume:
                self.observer.start()

    def transmit(self, pulses):
        resume = self.observer.enabled
        self.observer.stop()
        try:
            self.pwm = self.machine.PWM(self.tx, freq=38000, duty_u16=0)
            for index, duration in enumerate(pulses):
                self.pwm.duty_u16(21845 if index % 2 == 0 else 0)
                self.clock.sleep_us(duration)
            return {"sent": True, "pulse_count": len(pulses), "duration_us": sum(pulses), "active": False}
        finally:
            self.stop()
            if resume:
                self.resume_at = self.clock.ticks_ms()

    def stop(self):
        self.observer.stop()
        self.resume_at = None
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
