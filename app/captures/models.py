from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping

MAX_CAPTURE_BYTES = 131_072
SCHEMA = "osyn.capture"


class ToolKind(str, Enum):
    RFID = "rfid"
    LF = "lf"
    IBUTTON = "ibutton"
    INFRARED = "infrared"
    SUBGHZ = "subghz"


def json_object(value: object) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("objet de capture attendu")
    try:
        encoded = json.dumps(dict(value), ensure_ascii=False, allow_nan=False)
        if len(encoded.encode("utf-8")) > MAX_CAPTURE_BYTES:
            raise ValueError("capture trop volumineuse")
        return json.loads(encoded)
    except (TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("données de capture invalides") from exc


def bounded_text(value: object, limit: int, label: str) -> str:
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ValueError(f"{label} invalide (maximum {limit} caractères)")
    return value


@dataclass(frozen=True, slots=True)
class Capture:
    kind: ToolKind
    protocol: str
    raw: Mapping[str, Any]
    title: str = "Capture"
    identifier: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    decoded: Mapping[str, Any] = field(default_factory=dict)
    hardware: Mapping[str, Any] = field(default_factory=dict)
    notes: str = ""
    analysis: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "kind", ToolKind(self.kind))
        if not isinstance(self.identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", self.identifier):
            raise ValueError("identifiant de capture invalide")
        bounded_text(self.title, 100, "nom")
        bounded_text(self.protocol, 80, "protocole")
        bounded_text(self.notes, 2000, "notes")
        bounded_text(self.created_at, 40, "date")
        try:
            date = datetime.fromisoformat(self.created_at.replace("Z", "+00:00"))
            if date.tzinfo is None:
                raise ValueError("date sans fuseau horaire")
        except (ValueError, TypeError) as exc:
            raise ValueError("date de capture invalide") from exc
        for name in ("raw", "decoded", "hardware", "analysis"):
            object.__setattr__(self, name, json_object(getattr(self, name)))
        # Earlier v1 files stored LF captures under RFID with an explicit band.
        # Normalize that category without dropping raw data, identity or notes.
        if self.kind is ToolKind.RFID and self.hardware.get("band") == "lf" and "blocks" not in self.raw:
            object.__setattr__(self, "kind", ToolKind.LF)
        self._validate_content()
        self.encode()  # The total, not just each individual field, is bounded.

    def _validate_content(self):
        # Imported metadata is data, never authority to activate a backend. Its
        # typed portions must also be safe for the details and analysis views.
        from app.captures.analysis import validate_pulses, validate_blocks, decode_ibutton
        if self.kind in {ToolKind.INFRARED, ToolKind.SUBGHZ}:
            if self.kind is ToolKind.SUBGHZ and self.raw.get("activity") is True:
                from app.captures.passive import validate_activity
                validate_activity(self.raw)
            else:
                validate_pulses(self.raw.get("pulses_us"))
            if "truncated" in self.raw and type(self.raw["truncated"]) is not bool:
                raise ValueError("état de capture tronquée invalide")
            if self.kind is ToolKind.INFRARED:
                carrier = self.raw.get("carrier_hz")
                if carrier is not None and (type(carrier) is not int or not 10000 <= carrier <= 100000):
                    raise ValueError("porteuse IR invalide")
            else:
                frequency = self.raw.get("frequency_hz")
                if type(frequency) is not int or not 1 <= frequency <= 1000000000:
                    raise ValueError("fréquence radio invalide")
        elif self.kind is ToolKind.IBUTTON:
            decode_ibutton(self.raw.get("rom"))
            if "pages" in self.raw:
                family = int(self.raw["rom"][:2], 16)
                count = {6: 16, 8: 4}.get(family)
                pages = self.raw["pages"]
                if count is None or self.raw.get("page_size") != 32 or not isinstance(pages, list) or len(pages) != count:
                    raise ValueError("mémoire incompatible avec la famille iButton")
                if any(p is not None and (not isinstance(p, str) or not re.fullmatch(r"[0-9A-Fa-f]{64}", p)) for p in pages):
                    raise ValueError("page iButton invalide")
        elif self.kind is ToolKind.LF:
            uid = self.raw.get("uid")
            if uid is None and self.raw.get("detected") is True and "memory_blocks" not in self.raw:
                return  # Decoder proved a family, but established no identifier.
            if not isinstance(uid, str) or not re.fullmatch(r"[0-9A-Fa-f]{1,64}", uid):
                raise ValueError("identifiant LF hexadécimal invalide")
            if "memory_blocks" in self.raw:
                blocks = self.raw["memory_blocks"]
                if not isinstance(blocks, list) or len(blocks) != 8 or any(b is not None and (not isinstance(b, str) or not re.fullmatch(r"[0-9A-Fa-f]{8}", b)) for b in blocks):
                    raise ValueError("mémoire T55xx invalide")
        elif self.kind is ToolKind.RFID:
            if "blocks" in self.raw:
                validate_blocks(self.raw["blocks"])
            keys = self.decoded.get("keys", [])
            if not isinstance(keys, list) or len(keys) > 40:
                raise ValueError("états des clés MIFARE invalides")
            for row in keys:
                if not isinstance(row, dict) or set(row) != {"sector", "a", "b"} or type(row["sector"]) is not int or not 0 <= row["sector"] < 40:
                    raise ValueError("état de secteur invalide")
                if any(row[key] is not None and type(row[key]) is not bool for key in ("a", "b")):
                    raise ValueError("un état de clé doit être booléen ou inconnu")
            credentials = self.decoded.get("credentials", {})
            if not isinstance(credentials, dict) or len(credentials) > 40:
                raise ValueError("associations de clés invalides")
            for sector, pair in credentials.items():
                if not re.fullmatch(r"[0-9]{1,2}", sector) or int(sector) >= 40 or not isinstance(pair, dict) or set(pair) - {"a", "b"}:
                    raise ValueError("association de secteur invalide")
                if any(not isinstance(k, str) or not re.fullmatch(r"[0-9A-Fa-f]{12}", k) for k in pair.values()):
                    raise ValueError("clé MIFARE invalide")

    @property
    def state(self):
        from app.captures.semantics import capture_state
        return capture_state(self)

    def to_dict(self) -> dict[str, Any]:
        return json_object({
            "schema": SCHEMA, "version": 1, "id": self.identifier,
            "kind": self.kind.value, "protocol": self.protocol, "title": self.title,
            "created_at": self.created_at, "raw": self.raw, "decoded": self.decoded,
            "hardware": self.hardware, "notes": self.notes, "analysis": self.analysis,
        })

    def encode(self) -> bytes:
        return (json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> Capture:
        data = json_object(value)
        expected = {"schema", "version", "id", "kind", "protocol", "title", "created_at",
                    "raw", "decoded", "hardware", "notes", "analysis"}
        if set(data) != expected or data["schema"] != SCHEMA or type(data["version"]) is not int or data["version"] != 1:
            raise ValueError("format ou version de capture non pris en charge")
        return cls(identifier=data["id"], **{key: data[key] for key in expected - {"schema", "version", "id"}})

    @classmethod
    def decode(cls, data: bytes) -> Capture:
        if len(data) > MAX_CAPTURE_BYTES:
            raise ValueError("capture trop volumineuse")
        try:
            return cls.from_dict(json.loads(data.decode("utf-8")))
        except (UnicodeError, RecursionError, TypeError) as exc:
            raise ValueError("fichier de capture invalide") from exc

    def copy_as_new(self) -> Capture:
        return replace(self, identifier=uuid.uuid4().hex)

    def summary(self) -> dict[str, str]:
        return {"id": self.identifier, "kind": self.kind.value, "title": self.title,
                "protocol": self.protocol, "created_at": self.created_at}
