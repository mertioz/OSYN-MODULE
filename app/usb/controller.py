from __future__ import annotations

from app.runtime.models import JobRecord
from app.usb.serial_session import SerialSettings
from app.usb.service import USBService


class USBActionController:
    def __init__(self, service: USBService) -> None:
        self.service = service

    def connect_serial(
        self,
        *,
        port: str,
        baudrate: int,
        bytesize: int = 8,
        parity: str = "N",
        stopbits: float = 1.0,
    ) -> JobRecord:
        return self.service.submit_serial_connect(
            SerialSettings(
                port=port,
                baudrate=baudrate,
                bytesize=bytesize,
                parity=parity,
                stopbits=stopbits,
            )
        )

    def disconnect_serial(self) -> JobRecord:
        return self.service.submit_serial_disconnect()

    def send_text(self, value: str) -> JobRecord:
        return self.service.submit_serial_text(value)

    def send_hex(self, value: str) -> JobRecord:
        return self.service.submit_serial_hex(value)

    def clear_console(self) -> None:
        self.service.clear_serial_console()

    def refresh_devices(self) -> bool:
        return self.service.request_refresh()

    def cancel(self, job_id: str) -> bool:
        return self.service.cancel(job_id)
