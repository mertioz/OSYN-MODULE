from __future__ import annotations

from app.microcontrol.service import MicrocontrolService


class MicrocontrolActionController:
    def __init__(self, service: MicrocontrolService) -> None:
        self.service = service

    def reconnect(self, device_id: str):
        return self.service.reconnect(device_id)

    def connect_controller(self, device_id: str):
        return self.service.connect_controller(device_id)

    def hardware_test(self, device_id: str):
        return self.service.hardware_test(device_id)

    def buzzer_test(self, device_id: str, frequency_hz: int, duration_ms: int):
        return self.service.buzzer_test(device_id, frequency_hz, duration_ms)

    def restart_controller(self, device_id: str):
        return self.service.restart_controller(device_id)

    def recover_controller(self, device_id: str):
        return self.service.recover_controller(device_id)
