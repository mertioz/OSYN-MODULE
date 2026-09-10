"""Derived artifact states and replay rules; imported claims grant no authority."""
from enum import Enum


class CaptureState(str, Enum):
    DETECTED = "DETECTED"
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    RAW_ONLY = "RAW_ONLY"
    IDENTIFIER_ONLY = "IDENTIFIER_ONLY"
    AUTHENTICATION_REQUIRED = "AUTHENTICATION_REQUIRED"
    UNSUPPORTED = "UNSUPPORTED"
    INCOMPATIBLE = "INCOMPATIBLE"


def capture_state(capture):
    kind, raw = capture.kind.value, capture.raw
    if raw.get("detected") is True and not raw.get("uid"):
        return CaptureState.DETECTED
    if kind == "rfid" and "blocks" in raw:
        read = sum(b is not None for b in raw["blocks"])
        if read == len(raw["blocks"]) and raw.get("keys_redacted"):
            from app.captures.mifare import SECTORS
            credentials=capture.decoded.get("credentials",{})
            if any(set(credentials.get(str(sector),{})) != {"a","b"} for sector in range(SECTORS[len(raw["blocks"])])):
                return CaptureState.PARTIAL
        return CaptureState.COMPLETE if read == len(raw["blocks"]) else CaptureState.PARTIAL if read else CaptureState.AUTHENTICATION_REQUIRED
    if kind in {"ibutton", "lf"}:
        if kind == "ibutton":
            from app.captures.analysis import decode_ibutton
            if not decode_ibutton(raw["rom"])["crc_valid"]:
                return CaptureState.INCOMPATIBLE
        if "pages" in raw:
            return CaptureState.COMPLETE if all(x is not None for x in raw["pages"]) else CaptureState.PARTIAL
        if kind == "lf" and "memory_blocks" in raw:
            return CaptureState.COMPLETE if all(x is not None for x in raw["memory_blocks"]) else CaptureState.PARTIAL
        return CaptureState.IDENTIFIER_ONLY
    if kind in {"infrared", "subghz"}:
        if raw.get("activity") is True:
            return CaptureState.RAW_ONLY
        if raw.get("truncated", True):
            return CaptureState.PARTIAL
        if kind == "infrared":
            from app.captures.analysis import decode_nec
            if decode_nec(raw["pulses_us"]):
                return CaptureState.COMPLETE
        return CaptureState.RAW_ONLY
    return CaptureState.IDENTIFIER_ONLY


def radio_classification(capture):
    # Metadata can restrict replay, never grant it. Fixed-code classification
    # requires matching repeated raw tri-state frames, including their sync.
    protocol = capture.protocol.casefold()
    if any(word in protocol for word in ("keeloq", "rolling", "stateful")):
        return "ROLLING_STATEFUL"
    if any(word in protocol for word in ("authenticated", "encrypted", "authentifié")):
        return "AUTHENTICATED"
    from app.captures.radio import decode_fixed
    if decode_fixed(capture.raw.get("pulses_us", ())):
        return "FIXED_CODE"
    return "UNKNOWN"


def replay_compatibility(capture):
    from app.captures.analysis import validate_pulses
    raw = capture.raw
    if raw.get("activity") is True or capture.decoded.get("repeat") is True:
        return {"supported": False, "reason": "Cette observation ne contient pas de trame autonome à envoyer."}
    if capture.kind.value not in {"infrared", "subghz"}:
        return {"supported": False, "reason": "Une restauration nécessite une cible compatible."}
    if raw.get("truncated", True) or len(raw["pulses_us"]) % 2 != 1:
        return {"supported": False, "reason": "Signal incomplet."}
    try:
        validate_pulses(raw["pulses_us"], max_duration_us=200000 if capture.kind.value == "infrared" else 100000)
    except ValueError as error:
        return {"supported": False, "reason": str(error)}
    if capture.kind.value == "infrared":
        return {"supported": raw.get("carrier_hz") == 38000, "reason": "Émission unique IR 38 kHz ; effet à vérifier sur l’équipement."}
    classification = radio_classification(capture)
    supported = classification == "FIXED_CODE" and raw.get("frequency_hz") == 433920000 and raw.get("modulation") == "OOK"
    return {"supported": supported, "reason": "Trames PT2262 compatibles répétées ; effet à vérifier sur l’équipement." if supported else "Protocole radio non confirmé comme code fixe ; capture et analyse seulement.",
            "classification": classification}
