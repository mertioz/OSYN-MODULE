from __future__ import annotations

from app.microcontrol.service import MicrocontrolService


class MicrocontrolActionController:
    def __init__(self, service: MicrocontrolService, reconnect_manager=None) -> None:
        self.service = service
        self.reconnect_manager = reconnect_manager

    def reconnect(self, device_id: str):
        self.pause_auto_connect()
        return self.service.reconnect(device_id)

    def connect_controller(self, device_id: str):
        if self.reconnect_manager:
            self.reconnect_manager.resume()
        return self.service.connect_controller(device_id)

    def pause_auto_connect(self):
        if self.reconnect_manager:
            self.reconnect_manager.pause()

    def disconnect_controller(self, device_id: str):
        self.pause_auto_connect()
        self.service.disconnect_controller(device_id)

    def hardware_test(self, device_id: str):
        return self.service.hardware_test(device_id)

    def buzzer_test(self, device_id: str, frequency_hz: int, duration_ms: int):
        return self.service.buzzer_test(device_id, frequency_hz, duration_ms)

    def restart_controller(self, device_id: str):
        return self.service.restart_controller(device_id)

    def recover_controller(self, device_id: str):
        if self.reconnect_manager:
            self.reconnect_manager.resume()
        return self.service.recover_controller(device_id)
