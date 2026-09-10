from __future__ import annotations

import re
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.errors import TransportTimeoutError
from app.transports.base import Transport
from app.transports.serial import SerialTransport
from app.usb.errors import USBError


COMMON_BAUD_RATES = (9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600)
MAX_SERIAL_RECORDS = 256
MAX_RX_BYTES = 65_536
MAX_TX_BYTES = 16_384
HEX_PATTERN = re.compile(r"^(?:[0-9A-Fa-f]{2})(?:[\s,:-]*[0-9A-Fa-f]{2})*$")


@dataclass(frozen=True, slots=True)
class SerialSettings:
    port: str
    baudrate: int = 115200
    bytesize: int = 8
    parity: str = "N"
    stopbits: float = 1.0
    timeout: float = 0.2

    def __post_init__(self) -> None:
        if not isinstance(self.port, str) or not self.port.strip():
            raise ValueError("port série requis")
        if self.baudrate not in COMMON_BAUD_RATES:
            raise ValueError("baudrate série non pris en charge par l'interface")
        if self.bytesize not in {5, 6, 7, 8}:
            raise ValueError("taille de mot série invalide")
        if self.parity not in {"N", "E", "O"}:
            raise ValueError("parité série attendue: N, E ou O")
        if self.stopbits not in {1, 1.0, 1.5, 2, 2.0}:
            raise ValueError("bits de stop invalides")
        if not 0.05 <= self.timeout <= 2:
            raise ValueError("timeout série attendu entre 0.05 et 2 secondes")

    def to_dict(self) -> dict[str, Any]:
        return {
            "port": self.port,
            "baudrate": self.baudrate,
            "bytesize": self.bytesize,
            "parity": self.parity,
            "stopbits": self.stopbits,
            "timeout": self.timeout,
        }


@dataclass(frozen=True, slots=True)
class SerialRecord:
    direction: str
    timestamp: str
    text: str
    hex_data: str
    size: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "direction": self.direction,
            "timestamp": self.timestamp,
            "text": self.text,
            "hex": self.hex_data,
            "size": self.size,
        }


TransportFactory = Callable[[SerialSettings], Transport]


class USBSerialSession:
    """One explicit serial connection with bounded asynchronous receive history."""

    def __init__(
        self,
        transport_factory: TransportFactory | None = None,
        *,
        max_records: int = MAX_SERIAL_RECORDS,
        max_rx_bytes: int = MAX_RX_BYTES,
    ) -> None:
        if max_records < 1 or max_rx_bytes < 1:
            raise ValueError("limites de console série invalides")
        self._factory = transport_factory or _serial_transport
        self._max_records = max_records
        self._max_rx_bytes = max_rx_bytes
        self._records: deque[SerialRecord] = deque()
        self._record_bytes = 0
        self._transport: Transport | None = None
        self._settings: SerialSettings | None = None
        self._reader: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_error: str | None = None
        self._lock = threading.RLock()
        self.on_change = None

    def _changed(self):
        if self.on_change is not None:
            self.on_change()

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._transport is not None and self._transport.is_open

    def connect(self, settings: SerialSettings) -> None:
        with self._lock:
            if self._transport is not None:
                if self._settings == settings and self._transport.is_open:
                    return
                raise USBError("PORT_BUSY", "serial.connect", "une session série OSYN est déjà ouverte")
        try:
            transport = self._factory(settings)
            transport.open()
        except Exception as exc:
            raise USBError(
                "SERIAL_OPEN_FAILED",
                "serial.connect",
                str(exc),
                retryable=True,
                details={"port": settings.port},
            ) from exc
        with self._lock:
            self._transport = transport
            self._settings = settings
            self._last_error = None
            self._stop.clear()
            self._reader = threading.Thread(
                target=self._receive_loop,
                name="osyn-usb-serial-rx",
                daemon=True,
            )
            self._reader.start()
        self._changed()

    def disconnect(self, reason: str | None = None) -> None:
        with self._lock:
            transport = self._transport
            reader = self._reader
            self._transport = None
            self._reader = None
            self._stop.set()
            if reason:
                self._last_error = reason
        if transport is not None:
            try:
                transport.close()
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=2)
        self._changed()

    def send_text(self, value: str) -> int:
        if not isinstance(value, str) or not value:
            raise ValueError("texte série vide")
        payload = value.encode("utf-8")
        if len(payload) > MAX_TX_BYTES:
            raise ValueError(f"transmission limitée à {MAX_TX_BYTES} octets")
        return self._write(payload)

    def send_hex(self, value: str) -> int:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("octets hexadécimaux absents")
        compact = re.sub(r"[\s,:-]+", "", value)
        if len(compact) % 2 or not HEX_PATTERN.fullmatch(value.strip()):
            raise ValueError("hexadécimal attendu sous forme AA BB CC")
        payload = bytes.fromhex(compact)
        if len(payload) > MAX_TX_BYTES:
            raise ValueError(f"transmission limitée à {MAX_TX_BYTES} octets")
        return self._write(payload)

    def clear(self) -> None:
        with self._lock:
            self._records.clear()
            self._record_bytes = 0
        self._changed()

    def reconcile_ports(self, available_ports: set[str]) -> None:
        with self._lock:
            settings = self._settings
            active = self._transport is not None
        if active and settings is not None and settings.port not in available_ports:
            self.disconnect(f"Port disparu : {settings.port}")

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "connected": self._transport is not None and self._transport.is_open,
                "settings": self._settings.to_dict() if self._settings else None,
                "records": [item.to_dict() for item in self._records],
                "record_count": len(self._records),
                "buffer_bytes": self._record_bytes,
                "max_records": self._max_records,
                "max_rx_bytes": self._max_rx_bytes,
                "error": self._last_error,
            }

    def _write(self, payload: bytes) -> int:
        with self._lock:
            transport = self._transport
        if transport is None or not transport.is_open:
            raise USBError("NOT_CONNECTED", "serial.write", "aucune session série ouverte")
        try:
            written = transport.write(payload)
        except Exception as exc:
            self.disconnect(str(exc))
            raise USBError(
                "SERIAL_WRITE_FAILED",
                "serial.write",
                str(exc),
                retryable=True,
            ) from exc
        self._append_record("TX", payload)
        return written

    def _receive_loop(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                transport = self._transport
            if transport is None:
                return
            try:
                payload = transport.read(256)
            except TransportTimeoutError:
                self._stop.wait(0.02)
                continue
            except Exception as exc:
                if not self._stop.is_set():
                    self.disconnect(str(exc))
                return
            if payload:
                self._append_record("RX", payload)

    def _append_record(self, direction: str, payload: bytes) -> None:
        record = SerialRecord(
            direction=direction,
            timestamp=datetime.now(timezone.utc).astimezone().strftime("%H:%M:%S"),
            text=payload.decode("utf-8", errors="replace"),
            hex_data=payload.hex(" ").upper(),
            size=len(payload),
        )
        with self._lock:
            self._records.append(record)
            self._record_bytes += len(payload)
            while self._records and (
                len(self._records) > self._max_records
                or self._record_bytes > self._max_rx_bytes
            ):
                removed = self._records.popleft()
                self._record_bytes -= removed.size
        self._changed()


def _serial_transport(settings: SerialSettings) -> Transport:
    return SerialTransport(
        settings.port,
        baudrate=settings.baudrate,
        timeout=settings.timeout,
        bytesize=settings.bytesize,
        parity=settings.parity,
        stopbits=settings.stopbits,
    )
