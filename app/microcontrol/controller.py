from __future__ import annotations

from app.microcontrol.service import MicrocontrolService


class MicrocontrolActionController:
    def __init__(self, service: MicrocontrolService) -> None:
        self.service = service

    def reconnect(self, device_id: str):
        return self.service.reconnect(device_id)
