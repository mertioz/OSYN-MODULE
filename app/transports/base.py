from abc import ABC, abstractmethod

from app.errors import TransportError


class Transport(ABC):
    """Contrat synchrone minimal pour les transports OSYN."""

    def __init__(self, timeout: float = 1.0) -> None:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise ValueError("Le timeout doit etre un nombre strictement positif")
        if timeout <= 0:
            raise ValueError("Le timeout doit etre strictement positif")
        self.timeout = float(timeout)

    @property
    @abstractmethod
    def is_open(self) -> bool:
        """Indique si le transport est actuellement ouvert."""

    @abstractmethod
    def open(self) -> None:
        """Ouvre le transport."""

    @abstractmethod
    def close(self) -> None:
        """Ferme le transport."""

    @abstractmethod
    def read(self, size: int = 1) -> bytes:
        """Lit au plus size octets ou leve une erreur explicite."""

    @abstractmethod
    def write(self, data: bytes) -> int:
        """Ecrit des octets et retourne le nombre d'octets acceptes."""

    def readline(self, max_bytes: int = 4096) -> bytes:
        if max_bytes <= 0:
            raise ValueError("max_bytes doit etre strictement positif")
        line = bytearray()
        while len(line) < max_bytes:
            chunk = self.read(1)
            line.extend(chunk)
            if line.endswith(b"\n"):
                return bytes(line)
        raise TransportError("Ligne recue trop longue")

    def writeline(self, data: bytes) -> int:
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("Les donnees doivent etre des octets")
        payload = bytes(data)
        if not payload.endswith(b"\n"):
            payload += b"\n"
        return self.write(payload)

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, _error_type, _error, _traceback) -> None:
        self.close()
