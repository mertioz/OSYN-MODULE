from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from app.devices.models import DeviceRecord
from app.errors import ProtocolError, TransportError
from app.protocols.pico_commands import PicoCommand
from app.protocols.pico_v1 import (
    MAX_MESSAGE_BYTES,
    PROTOCOL_VERSION,
    RequestIdGenerator,
    correlate_response,
    create_request,
    decode_message,
    encode_message,
)
from app.transports.base import Transport
from app.transports.serial import SerialTransport


class ControllerProtocolError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: Mapping[str, Any] | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})
        self.retryable = retryable

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": str(self),
            "backend": "osyn-pico",
            "operation": "controller.request",
            "retryable": self.retryable,
            "details": dict(self.details),
        }


@dataclass(frozen=True, slots=True)
class ControllerHandshake:
    info: Mapping[str, Any]
    health: Mapping[str, Any]
    capabilities: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "info": dict(self.info),
            "health": dict(self.health),
            "capabilities": list(self.capabilities),
        }


TransportFactory = Callable[[DeviceRecord], Transport]
MAX_RESPONSE_LINES = 8
MAX_RESPONSE_BYTES = 32_768


class PicoControllerClient:
    """Bounded synchronous request client for the existing osyn-pico v1 codec."""

    def __init__(
        self,
        transport_factory: TransportFactory | None = None,
        *,
        id_generator: RequestIdGenerator | None = None,
    ) -> None:
        self._transport_factory = transport_factory or _serial_transport
        self._id_generator = id_generator

    def request(
        self,
        device: DeviceRecord,
        command: PicoCommand | str,
        payload: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        transport = self._transport_factory(device)
        try:
            self._open_transport(transport)
            return self._exchange(transport, command, payload)
        finally:
            try:
                transport.close()
            except TransportError:
                pass

    def handshake(self, device: DeviceRecord) -> ControllerHandshake:
        transport = self._transport_factory(device)
        try:
            self._open_transport(transport)
            ping = self._exchange(transport, PicoCommand.SYSTEM_PING)
            info = self._exchange(transport, PicoCommand.SYSTEM_GET_INFO)
            health = self._exchange(transport, PicoCommand.SYSTEM_GET_HEALTH)
            capability_payload = self._exchange(
                transport,
                PicoCommand.SYSTEM_GET_CAPABILITIES,
            )
        finally:
            try:
                transport.close()
            except TransportError:
                pass
        capabilities = tuple(
            str(value)
            for value in capability_payload.get("capabilities", ())
            if isinstance(value, str)
        )
        if ping.get("status") != "ok":
            raise ControllerProtocolError("HANDSHAKE_FAILED", "ping contrôleur invalide")
        if info.get("controller") != "osyn-pico":
            raise ControllerProtocolError(
                "INCOMPATIBLE_CONTROLLER",
                "le périphérique n'annonce pas le contrôleur OSYN",
            )
        if info.get("protocol_version") != PROTOCOL_VERSION:
            raise ControllerProtocolError(
                "INCOMPATIBLE_PROTOCOL",
                "version du contrôleur OSYN incompatible",
                details={"reported_version": info.get("protocol_version")},
            )
        if "system" not in capabilities:
            raise ControllerProtocolError(
                "HANDSHAKE_FAILED",
                "capacité système contrôleur absente",
            )
        return ControllerHandshake(info, health, capabilities)

    @staticmethod
    def _open_transport(transport: Transport) -> None:
        try:
            transport.open()
        except TransportError as exc:
            raise ControllerProtocolError(
                "CONTROLLER_UNAVAILABLE",
                str(exc),
                retryable=True,
            ) from exc

    def _exchange(
        self,
        transport: Transport,
        command: PicoCommand | str,
        payload: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        selected = command.value if isinstance(command, PicoCommand) else str(command)
        request = create_request(
            selected,
            payload,
            id_generator=self._id_generator,
        )
        try:
            encoded = encode_message(request)
            written = transport.write(encoded)
            if written != len(encoded):
                raise ControllerProtocolError(
                    "INCOMPLETE_WRITE",
                    "requête contrôleur incomplète",
                    retryable=True,
                )
            response = self._read_correlated_response(transport, request)
        except ControllerProtocolError:
            raise
        except ProtocolError as exc:
            raise ControllerProtocolError(
                "INCOMPATIBLE_PROTOCOL",
                str(exc),
                details={"command": selected},
            ) from exc
        except TransportError as exc:
            raise ControllerProtocolError(
                "CONTROLLER_UNAVAILABLE",
                str(exc),
                details={"command": selected},
                retryable=True,
            ) from exc
        if not response.ok:
            error = dict(response.error or {})
            raise ControllerProtocolError(
                str(error.get("code") or "CONTROLLER_ERROR"),
                str(error.get("message") or "erreur contrôleur"),
                details={"command": selected, "remote": error},
            )
        return dict(response.payload)

    def _read_correlated_response(
        self,
        transport: Transport,
        request,
    ):
        consumed = 0
        last_uncorrelated = None
        for _index in range(MAX_RESPONSE_LINES):
            try:
                raw = transport.readline(MAX_MESSAGE_BYTES)
            except TransportError:
                if last_uncorrelated is not None:
                    break
                raise
            consumed += len(raw)
            if consumed > MAX_RESPONSE_BYTES:
                break
            try:
                response = decode_message(raw)
            except ProtocolError:
                if raw.lstrip().startswith(b"{"):
                    raise
                continue
            if correlate_response(request, response):
                return response
            last_uncorrelated = response
        raise ControllerProtocolError(
            "UNCORRELATED_RESPONSE",
            "aucune réponse contrôleur corrélée dans la fenêtre bornée",
            details={
                "request_id": request.id,
                "response_id": (
                    last_uncorrelated.id if last_uncorrelated is not None else None
                ),
                "command": request.command,
                "consumed_bytes": consumed,
            },
        )


def _serial_transport(device: DeviceRecord) -> Transport:
    ports = device.endpoints.get("serial", ())
    if not ports:
        raise ControllerProtocolError(
            "CONTROLLER_UNAVAILABLE",
            "aucun endpoint série pour le contrôleur",
            retryable=True,
        )
    return SerialTransport(ports[0], baudrate=115200, timeout=1.0)
