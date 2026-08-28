import json
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.errors import (
    ProtocolError,
    ProtocolSizeError,
    ProtocolValidationError,
    ProtocolVersionError,
)


PROTOCOL_NAME = "osyn-pico"
PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 16_384
MESSAGE_FIELDS = {
    "protocol",
    "version",
    "id",
    "type",
    "command",
    "payload",
    "ok",
    "error",
}


class MessageType(str, Enum):
    REQUEST = "request"
    RESPONSE = "response"
    EVENT = "event"


@dataclass(frozen=True, slots=True)
class PicoMessage:
    protocol: str
    version: int
    id: str
    type: MessageType | str
    command: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    ok: bool | None = None
    error: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.protocol != PROTOCOL_NAME:
            raise ProtocolValidationError(
                f"Protocole invalide : {self.protocol!r}"
            )
        if (
            isinstance(self.version, bool)
            or not isinstance(self.version, int)
            or self.version != PROTOCOL_VERSION
        ):
            raise ProtocolVersionError(
                f"Version non supportee : {self.version!r}"
            )
        if not isinstance(self.id, str) or not self.id.strip() or len(self.id) > 128:
            raise ProtocolValidationError("Identifiant de message invalide")
        try:
            message_type = MessageType(self.type)
        except (TypeError, ValueError) as exc:
            raise ProtocolValidationError(
                f"Type de message invalide : {self.type!r}"
            ) from exc
        object.__setattr__(self, "type", message_type)
        if (
            not isinstance(self.command, str)
            or not self.command.strip()
            or len(self.command) > 128
        ):
            raise ProtocolValidationError("Commande invalide")
        if not isinstance(self.payload, Mapping):
            raise ProtocolValidationError("Le payload doit etre un objet JSON")
        object.__setattr__(self, "payload", dict(self.payload))
        if self.error is not None:
            if not isinstance(self.error, Mapping):
                raise ProtocolValidationError("error doit etre un objet JSON ou null")
            object.__setattr__(self, "error", dict(self.error))

        self._validate_type_fields(message_type)
        try:
            json.dumps(
                {"payload": self.payload, "error": self.error},
                allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            raise ProtocolValidationError(
                "Le payload ou l'erreur n'est pas serialisable en JSON"
            ) from exc

    def _validate_type_fields(self, message_type: MessageType) -> None:
        if message_type is MessageType.RESPONSE:
            if not isinstance(self.ok, bool):
                raise ProtocolValidationError("Une response exige un champ ok booleen")
            if self.ok and self.error is not None:
                raise ProtocolValidationError(
                    "Une response reussie ne peut pas contenir d'erreur"
                )
            if not self.ok and self.error is None:
                raise ProtocolValidationError(
                    "Une response en echec exige un objet error"
                )
        elif self.ok is not None or self.error is not None:
            raise ProtocolValidationError(
                "Les champs ok/error sont reserves aux responses"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "protocol": self.protocol,
            "version": self.version,
            "id": self.id,
            "type": self.type.value,
            "command": self.command,
            "payload": dict(self.payload),
            "ok": self.ok,
            "error": dict(self.error) if self.error is not None else None,
        }


class RequestIdGenerator:
    def __init__(self, factory: Callable[[], Any] = uuid.uuid4) -> None:
        self._factory = factory

    def next(self) -> str:
        generated = self._factory()
        if generated is None:
            raise ProtocolValidationError("Le generateur a retourne un identifiant vide")
        identifier = str(generated)
        if not identifier:
            raise ProtocolValidationError("Le generateur a retourne un identifiant vide")
        return identifier


def create_request(
    command: str,
    payload: Mapping[str, Any] | None = None,
    id_generator: RequestIdGenerator | None = None,
) -> PicoMessage:
    generator = id_generator or RequestIdGenerator()
    return PicoMessage(
        protocol=PROTOCOL_NAME,
        version=PROTOCOL_VERSION,
        id=generator.next(),
        type=MessageType.REQUEST,
        command=command,
        payload=payload if payload is not None else {},
    )


def create_response(
    request: PicoMessage,
    ok: bool,
    payload: Mapping[str, Any] | None = None,
    error: Mapping[str, Any] | None = None,
) -> PicoMessage:
    if request.type is not MessageType.REQUEST:
        raise ProtocolValidationError("Une response doit correspondre a une request")
    return PicoMessage(
        protocol=PROTOCOL_NAME,
        version=PROTOCOL_VERSION,
        id=request.id,
        type=MessageType.RESPONSE,
        command=request.command,
        payload=payload if payload is not None else {},
        ok=ok,
        error=error,
    )


def create_event(
    command: str,
    payload: Mapping[str, Any] | None = None,
    id_generator: RequestIdGenerator | None = None,
) -> PicoMessage:
    generator = id_generator or RequestIdGenerator()
    return PicoMessage(
        protocol=PROTOCOL_NAME,
        version=PROTOCOL_VERSION,
        id=generator.next(),
        type=MessageType.EVENT,
        command=command,
        payload=payload if payload is not None else {},
    )


def encode_message(message: PicoMessage) -> bytes:
    try:
        encoded = json.dumps(
            message.to_dict(),
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8") + b"\n"
    except (TypeError, ValueError) as exc:
        raise ProtocolValidationError("Message non serialisable en JSON") from exc
    if len(encoded) > MAX_MESSAGE_BYTES:
        raise ProtocolSizeError(
            f"Message trop grand : {len(encoded)} octets, maximum {MAX_MESSAGE_BYTES}"
        )
    return encoded


def decode_message(data: bytes | str) -> PicoMessage:
    if isinstance(data, bytes):
        raw_size = len(data)
        if raw_size > MAX_MESSAGE_BYTES:
            raise ProtocolSizeError(
                f"Message trop grand : {raw_size} octets, maximum {MAX_MESSAGE_BYTES}"
            )
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolValidationError("Message non UTF-8") from exc
    elif isinstance(data, str):
        text = data
        try:
            raw_size = len(text.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise ProtocolValidationError("Message non UTF-8") from exc
        if raw_size > MAX_MESSAGE_BYTES:
            raise ProtocolSizeError(
                f"Message trop grand : {raw_size} octets, maximum {MAX_MESSAGE_BYTES}"
            )
    else:
        raise ProtocolValidationError("Le message doit etre bytes ou str")

    if text.endswith("\r\n"):
        text = text[:-2]
    elif text.endswith("\n"):
        text = text[:-1]
    if not text or "\n" in text or "\r" in text:
        raise ProtocolValidationError("Une trame JSONL doit contenir une seule ligne")
    try:
        values = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProtocolValidationError(f"JSON invalide : {exc.msg}") from exc
    if not isinstance(values, dict):
        raise ProtocolValidationError("L'enveloppe doit etre un objet JSON")
    missing = sorted(MESSAGE_FIELDS - set(values))
    unknown = sorted(set(values) - MESSAGE_FIELDS)
    if missing:
        raise ProtocolValidationError(f"Champ(s) manquant(s) : {', '.join(missing)}")
    if unknown:
        raise ProtocolValidationError(f"Champ(s) inconnu(s) : {', '.join(unknown)}")
    return PicoMessage(**values)


def correlate_response(request: PicoMessage, response: PicoMessage) -> bool:
    if request.type is not MessageType.REQUEST:
        raise ProtocolError("Le message de reference n'est pas une request")
    if response.type is not MessageType.RESPONSE:
        return False
    return response.id == request.id and response.command == request.command
