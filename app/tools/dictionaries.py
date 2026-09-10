"""Private, protocol-scoped dictionaries. Metadata alone is exposed to the UI."""
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
import json
import os
import re
import sqlite3
import uuid

from app.tools.keys import COMMON_KEYS
from app.tools.models import ToolError

WIDTHS = {"mifare-classic": 12, "t55xx": 8}
MAX_DICTIONARIES = 32


def validate_entries(protocol, text):
    width = WIDTHS.get(protocol)
    if width is None:
        raise ToolError("DICTIONARY_PROTOCOL", "Ce protocole ne propose pas de dictionnaire.")
    if not isinstance(text, str) or len(text.encode("utf-8")) > 4096:
        raise ToolError("INVALID_KEYS", "Dictionnaire limité à 4 Kio et 32 entrées.")
    values = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        for entry in line.split():
            if not re.fullmatch(f"[0-9A-Fa-f]{{{width}}}", entry):
                raise ToolError("INVALID_KEYS", f"Chaque entrée doit contenir {width} chiffres hexadécimaux.")
            value = entry.upper()
            if value not in values:
                values.append(value)
    if not 1 <= len(values) <= 32:
        raise ToolError("INVALID_KEYS", "Entre 1 et 32 entrées distinctes requises.")
    return tuple(values)


@dataclass(frozen=True)
class Dictionary:
    identifier: str
    name: str
    protocol: str
    entries: tuple[str, ...] = field(repr=False)
    builtin: bool = False

    def summary(self):
        return {"id": self.identifier, "name": self.name, "protocol": self.protocol,
                "count": len(self.entries), "builtin": self.builtin}


DEFAULT = Dictionary("osyn-mifare-common", "Clés communes OSYN", "mifare-classic", COMMON_KEYS, True)


class DictionaryStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else Path.home()/".local/share/osyn/dictionaries.sqlite"

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        db = sqlite3.connect(self.path, timeout=2)
        try:
            os.chmod(self.path, 0o600)
            db.execute("CREATE TABLE IF NOT EXISTS dictionaries (id TEXT PRIMARY KEY, name TEXT NOT NULL, protocol TEXT NOT NULL, entries TEXT NOT NULL)")
        except BaseException:
            db.close()
            raise
        return db

    def list(self, protocol="mifare-classic"):
        if protocol not in WIDTHS:
            raise ToolError("DICTIONARY_PROTOCOL", "Protocole sans dictionnaire.")
        result = [DEFAULT.summary()] if protocol == DEFAULT.protocol else []
        with closing(self._connect()) as db:
            rows = db.execute("SELECT id,name,protocol,entries FROM dictionaries WHERE protocol=? ORDER BY name LIMIT ?", (protocol,MAX_DICTIONARIES)).fetchall()
        for identifier, name, family, entries in rows:
            result.append(Dictionary(identifier, name, family, validate_entries(family, entries)).summary())
        return result

    def load(self, identifier, protocol="mifare-classic"):
        if identifier == DEFAULT.identifier:
            value = DEFAULT
        else:
            with closing(self._connect()) as db:
                row = db.execute("SELECT name,protocol,entries FROM dictionaries WHERE id=?", (identifier,)).fetchone()
            if row is None:
                raise ToolError("DICTIONARY_MISSING", "Dictionnaire introuvable.")
            value = Dictionary(identifier, row[0], row[1], validate_entries(row[1], row[2]))
        if value.protocol != protocol:
            raise ToolError("DICTIONARY_PROTOCOL", "Dictionnaire incompatible avec cette technologie.")
        return value

    def save(self, name, protocol, text):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or "\x00" in name:
            raise ToolError("INVALID_DICTIONARY_NAME", "Nom de 1 à 80 caractères requis.")
        entries = validate_entries(protocol, text)
        value = Dictionary(uuid.uuid4().hex, name.strip(), protocol, entries)
        with closing(self._connect()) as db, db:
            if db.execute("SELECT count(*) FROM dictionaries").fetchone()[0] >= MAX_DICTIONARIES:
                raise ToolError("DICTIONARY_LIMIT", "Maximum 32 dictionnaires personnels ; supprimez-en un.")
            db.execute("INSERT INTO dictionaries VALUES (?,?,?,?)", (value.identifier,value.name,protocol,"\n".join(entries)))
        return value

    def import_file(self, name, protocol, path):
        with Path(path).open("r", encoding="utf-8-sig") as stream:
            return self.save(name, protocol, stream.read(4097))

    def delete(self, identifier):
        if identifier == DEFAULT.identifier:
            raise ToolError("BUILTIN_DICTIONARY", "Le dictionnaire OSYN est conservé.")
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM dictionaries WHERE id=?", (identifier,))
