from app.errors import TransportConnectionError, TransportTimeoutError
from app.transports.base import Transport


class MemoryTransport(Transport):
    """Transport memoire deterministe pour les tests de futurs pilotes."""

    def __init__(
        self,
        rx_data: bytes = b"",
        timeout: float = 1.0,
        fail_on_open: bool = False,
    ) -> None:
        super().__init__(timeout=timeout)
        self._rx = bytearray(rx_data)
        self._tx = bytearray()
        self._is_open = False
        self._fail_on_open = fail_on_open
        self._timeout_reads = False
        self._connection_error = False

    @property
    def is_open(self) -> bool:
        return self._is_open

    @property
    def written_data(self) -> bytes:
        return bytes(self._tx)

    def queue_rx(self, data: bytes) -> None:
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("Les donnees doivent etre des octets")
        self._rx.extend(data)

    def simulate_timeout(self, enabled: bool = True) -> None:
        self._timeout_reads = enabled

    def simulate_connection_error(self, enabled: bool = True) -> None:
        self._connection_error = enabled

    def open(self) -> None:
        if self._fail_on_open or self._connection_error:
            raise TransportConnectionError("Erreur de connexion simulee")
        self._is_open = True

    def close(self) -> None:
        self._is_open = False

    def read(self, size: int = 1) -> bytes:
        self._require_open()
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            raise ValueError("La taille de lecture doit etre strictement positive")
        if self._timeout_reads or not self._rx:
            raise TransportTimeoutError("Timeout de lecture simule")
        count = min(size, len(self._rx))
        data = bytes(self._rx[:count])
        del self._rx[:count]
        return data

    def write(self, data: bytes) -> int:
        self._require_open()
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("Les donnees doivent etre des octets")
        payload = bytes(data)
        self._tx.extend(payload)
        return len(payload)

    def _require_open(self) -> None:
        if self._connection_error:
            raise TransportConnectionError("Erreur de connexion simulee")
        if not self._is_open:
            raise TransportConnectionError("Le transport memoire n'est pas ouvert")
