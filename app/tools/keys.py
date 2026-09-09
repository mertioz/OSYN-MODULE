"""Small protocol-specific dictionaries. Key bytes never enter job results."""
import re
from pathlib import Path
from app.tools.models import ToolError

MAX_KEYS = 32
COMMON_KEYS = ("FFFFFFFFFFFF", "000000000000", "A0A1A2A3A4A5", "D3F7D3F7D3F7", "B0B1B2B3B4B5", "4D3A99C351DD")


def parse_keys(text: str) -> tuple[str, ...]:
    if not isinstance(text, str) or len(text) > 4096:
        raise ToolError("INVALID_KEYS", "Liste limitée à 32 clés MIFARE et 4 Kio")
    values = []
    for line in text.splitlines():
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        if not re.fullmatch(r"[0-9a-fA-F]{12}", value):
            raise ToolError("INVALID_KEYS", "Une clé MIFARE par ligne : exactement 12 chiffres hexadécimaux")
        if value.upper() not in values:
            values.append(value.upper())
        if len(values) > MAX_KEYS:
            raise ToolError("INVALID_KEYS", "La liste dépasse 32 clés")
    if not values:
        raise ToolError("INVALID_KEYS", "La liste ne contient aucune clé")
    return tuple(values)


def load_keys(path: str) -> tuple[str, ...]:
    with Path(path).open("r", encoding="utf-8-sig") as stream:
        return parse_keys(stream.read(4097))
