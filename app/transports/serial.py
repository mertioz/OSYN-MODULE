import logging
import time
from collections.abc import Callable
from typing import Any

from app.errors import (
    TransportConnectionError,
    TransportError,
    TransportTimeoutError,
    TransportUnavailableError,
)
from app.transports.base import Transport

try:
    import serial as _serial
except ImportError:  # La dependance peut etre absente sur un poste de diagnostic.
    _serial = None


SerialFactory = Callable[..., Any]


class SerialTransport(Transport):
    """Transport pyserial sans ouverture implicite."""

    def __init__(
        self,
        port: str,
        baudrate: int = 115200,
        timeout: float = 1.0,
        bytesize: int = 8,
        parity: str = "N",
        stopbits: float = 1.0,
        serial_factory: SerialFactory | None = None,
    ) -> None:
        super().__init__(timeout=timeout)
        if not isinstance(port, str) or not port.strip():
            raise ValueError("Le port serie doit etre une chaine non vide")
        if isinstance(baudrate, bool) or not isinstance(baudrate, int) or baudrate <= 0:
            raise ValueError("Le baudrate doit etre un entier strictement positif")
        if bytesize not in {5, 6, 7, 8}:
            raise ValueError("La taille de mot série doit être comprise entre 5 et 8 bits")
        normalized_parity = parity.strip().upper() if isinstance(parity, str) else ""
        if normalized_parity not in {"N", "E", "O", "M", "S"}:
            raise ValueError("Parité série invalide")
        if stopbits not in {1, 1.0, 1.5, 2, 2.0}:
            raise ValueError("Nombre de bits de stop invalide")
        self.port = port
        self.baudrate = baudrate
        self.bytesize = bytesize
        self.parity = normalized_parity
        self.stopbits = float(stopbits)
        self._serial_factory = serial_factory
        self._connection: Any | None = None
        self._logger = logging.getLogger("osyn.transport.serial")

    @property
    def is_open(self) -> bool:
        return self._connection is not None and bool(
            getattr(self._connection, "is_open", True)
        )

    def discard_input(self) -> None:
        """Explicit protocol resynchronization, never part of discovery."""
        if self._connection is None:
            raise TransportConnectionError("transport série fermé")
        try:
            self._connection.reset_input_buffer()
        except Exception as exc:
            raise self._normalized_error(exc, "vidage réception") from exc

    def settle_input(self, context=None, *, quiet=0.05, maximum=0.4, max_bytes=32768):
        """Drain delayed bytes before a legacy transaction, with finite bounds.

        An immediate tcflush can cut an in-flight USB packet in the middle.
        Waiting for a short quiet interval avoids treating its remaining bytes
        as the next command's header. Discovery never invokes this operation.
        """
        if not 0 < quiet <= maximum <= 1 or type(max_bytes) is not int or not 1 <= max_bytes <= 65536:
            raise ValueError("limites de synchronisation invalides")
        connection = self._require_connection()
        previous = getattr(connection, "timeout", self.timeout)
        started = last = time.monotonic()
        received = 0
        connection.timeout = min(self.timeout, 0.02)
        try:
            while time.monotonic() - started < maximum:
                if context is not None:
                    context.check_cancelled()
                try:
                    chunk = connection.read(4096)
                except Exception as error:
                    raise self._normalized_error(error, "synchronisation") from error
                received += len(chunk)
                if received > max_bytes:
                    raise TransportTimeoutError("Flux série résiduel trop volumineux")
                if chunk:
                    last = time.monotonic()
                elif time.monotonic()-last >= quiet:
                    return received
                else:
                    time.sleep(0.005)
            raise TransportTimeoutError("Le flux série ne revient pas au repos")
        finally:
            connection.timeout = previous

    def open(self) -> None:
        if self.is_open:
            return
        factory = self._serial_factory
        if factory is None:
            if _serial is None:
                raise TransportUnavailableError("pyserial n'est pas installe")
            factory = _serial.Serial

        self._logger.debug("Ouverture du transport serie sur %s", self.port)
        try:
            parameters = {
                "port": self.port,
                "baudrate": self.baudrate,
                "timeout": self.timeout,
                "write_timeout": self.timeout,
            }
            if self.bytesize != 8:
                parameters["bytesize"] = self.bytesize
            if self.parity != "N":
                parameters["parity"] = self.parity
            if self.stopbits != 1.0:
                parameters["stopbits"] = self.stopbits
            connection = factory(
                **parameters,
            )
        except Exception as exc:
            raise self._normalized_error(exc, "ouverture") from exc
        if connection is None:
            raise TransportConnectionError(
                "La factory serie n'a retourne aucune connexion"
            )
        self._connection = connection

    def close(self) -> None:
        connection = self._connection
        self._connection = None
        if connection is None:
            return
        try:
            connection.close()
        except Exception as exc:
            raise self._normalized_error(exc, "fermeture") from exc
        finally:
            self._logger.debug("Transport serie ferme sur %s", self.port)

    def read(self, size: int = 1) -> bytes:
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            raise ValueError("La taille de lecture doit etre strictement positive")
        connection = self._require_connection()
        try:
            data = connection.read(size)
        except Exception as exc:
            raise self._normalized_error(exc, "lecture") from exc
        if not data:
            raise TransportTimeoutError(
                f"Timeout de lecture serie apres {self.timeout} seconde(s)"
            )
        return bytes(data)

    def write(self, data: bytes) -> int:
        connection = self._require_connection()
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("Les donnees doivent etre des octets")
        payload = bytes(data)
        try:
            return int(connection.write(payload))
        except Exception as exc:
            raise self._normalized_error(exc, "ecriture") from exc

    def readline(self, max_bytes: int = 4096) -> bytes:
        if max_bytes <= 0:
            raise ValueError("max_bytes doit etre strictement positif")
        connection = self._require_connection()
        reader = getattr(connection, "readline", None)
        if reader is None:
            return super().readline(max_bytes=max_bytes)
        try:
            data = reader(max_bytes + 1)
        except Exception as exc:
            raise self._normalized_error(exc, "lecture") from exc
        if not data:
            raise TransportTimeoutError(
                f"Timeout de lecture serie apres {self.timeout} seconde(s)"
            )
        if len(data) > max_bytes:
            raise TransportError("Ligne recue trop longue")
        if not data.endswith(b"\n"):
            raise TransportTimeoutError("Ligne serie incomplete avant le timeout")
        return bytes(data)

    def _require_connection(self) -> Any:
        if not self.is_open:
            raise TransportConnectionError("Le transport serie n'est pas ouvert")
        return self._connection

    @staticmethod
    def _normalized_error(error: Exception, operation: str) -> TransportError:
        if _serial is not None:
            timeout_type = getattr(_serial, "SerialTimeoutException", None)
            if timeout_type is not None and isinstance(error, timeout_type):
                return TransportTimeoutError(
                    f"Timeout pendant l'operation serie : {operation}"
                )
        return TransportConnectionError(
            f"Erreur de transport serie pendant {operation} : {error}"
        )
