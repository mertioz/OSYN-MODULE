try:
    import ujson as json
except ImportError:  # CPython tests.
    import json

from .constants import (
    MAX_COMMAND_CHARS,
    MAX_IDENTIFIER_CHARS,
    MAX_MESSAGE_BYTES,
    MESSAGE_FIELDS,
    PROTOCOL_NAME,
    PROTOCOL_VERSION,
)


class ProtocolFailure(Exception):
    def __init__(self, code, message, request_id=None, command=None, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.request_id = request_id
        self.command = command
        self.details = details


def decode_request(data):
    if isinstance(data, bytes):
        raw = data
        try:
            text = data.decode("utf-8")
        except UnicodeError:
            raise ProtocolFailure("INVALID_UTF8", "message non UTF-8")
    elif isinstance(data, str):
        text = data
        raw = text.encode("utf-8")
    else:
        raise ProtocolFailure("INVALID_MESSAGE", "message bytes ou texte requis")
    if len(raw) > MAX_MESSAGE_BYTES:
        raise ProtocolFailure("MESSAGE_TOO_LARGE", "message trop volumineux")
    if text.endswith("\r\n"):
        text = text[:-2]
    elif text.endswith("\n"):
        text = text[:-1]
    elif text.endswith("\r"):
        text = text[:-1]
    if not text or "\n" in text or "\r" in text:
        raise ProtocolFailure("INVALID_JSONL", "une seule ligne JSON est requise")
    try:
        values = json.loads(text)
    except Exception:
        raise ProtocolFailure("MALFORMED_JSON", "JSON invalide")
    if not isinstance(values, dict):
        raise ProtocolFailure("INVALID_ENVELOPE", "enveloppe JSON objet requise")
    request_id = _safe_text(values.get("id"), "invalid")
    command = _safe_text(values.get("command"), "protocol.error")
    if set(values) != MESSAGE_FIELDS:
        raise ProtocolFailure(
            "INVALID_ENVELOPE",
            "champs de message invalides",
            request_id,
            command,
        )
    if values.get("protocol") != PROTOCOL_NAME:
        raise ProtocolFailure("WRONG_PROTOCOL", "protocole non supporté", request_id, command)
    if type(values.get("version")) is not int or values["version"] != PROTOCOL_VERSION:
        raise ProtocolFailure("WRONG_VERSION", "version non supportée", request_id, command)
    if values.get("type") != "request":
        raise ProtocolFailure("WRONG_TYPE", "request attendue", request_id, command)
    if not _valid_text(values.get("id"), MAX_IDENTIFIER_CHARS):
        raise ProtocolFailure("INVALID_ID", "identifiant invalide", request_id, command)
    if not _valid_text(values.get("command"), MAX_COMMAND_CHARS):
        raise ProtocolFailure("INVALID_COMMAND", "commande invalide", request_id, command)
    payload = values.get("payload")
    if not isinstance(payload, dict) or not _valid_json_value(payload, 0):
        raise ProtocolFailure("INVALID_PAYLOAD", "payload JSON objet invalide", request_id, command)
    if values.get("ok") is not None or values.get("error") is not None:
        raise ProtocolFailure("INVALID_ENVELOPE", "ok/error interdits sur request", request_id, command)
    return values


def success_response(request, payload=None):
    return _response(request["id"], request["command"], True, payload or {}, None)


def error_response(request_id, command, code, message, details=None):
    error = {"code": str(code), "message": str(message)}
    if details is not None:
        error["details"] = details
    return _response(
        _safe_text(request_id, "invalid"),
        _safe_text(command, "protocol.error"),
        False,
        {},
        error,
    )


def encode_message(message):
    try:
        encoded = json.dumps(message).encode("utf-8") + b"\n"
    except Exception:
        raise ProtocolFailure("ENCODE_FAILED", "réponse non sérialisable")
    if len(encoded) > MAX_MESSAGE_BYTES:
        raise ProtocolFailure("MESSAGE_TOO_LARGE", "réponse trop volumineuse")
    return encoded


def _response(request_id, command, ok, payload, error):
    return {
        "protocol": PROTOCOL_NAME,
        "version": PROTOCOL_VERSION,
        "id": request_id,
        "type": "response",
        "command": command,
        "payload": payload,
        "ok": bool(ok),
        "error": error,
    }


def _safe_text(value, fallback):
    if isinstance(value, str) and value and len(value) <= MAX_IDENTIFIER_CHARS:
        return value
    return fallback


def _valid_text(value, limit):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def _valid_json_value(value, depth):
    if depth > 8:
        return False
    if value is None or isinstance(value, (bool, int, str)):
        return True
    if isinstance(value, float):
        return value == value and value not in (float("inf"), float("-inf"))
    if isinstance(value, list):
        return all(_valid_json_value(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return all(
            isinstance(key, str) and _valid_json_value(item, depth + 1)
            for key, item in value.items()
        )
    return False
