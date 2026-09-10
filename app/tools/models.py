from dataclasses import dataclass
from app.captures.models import ToolKind


class ToolError(RuntimeError):
    def __init__(self, code: str, message: str, *, details=None):
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})

    def to_dict(self):
        return {"code": self.code, "message": str(self), "backend": "tools", "details": self.details}


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    kind: ToolKind
    title: str
    purpose: str
    action: str


TOOLS = (
    ToolDefinition(ToolKind.RFID, "RFID / NFC", "Lire une carte avec le Proxmark3.", "Détecter une carte"),
    ToolDefinition(ToolKind.LF, "125 kHz / LF", "Identifier un badge basse fréquence avec le Proxmark3.", "Détecter un badge"),
    ToolDefinition(ToolKind.IBUTTON, "iButton", "Poser un bouton sur la sonde pour lire son identifiant.", "Lire un iButton"),
    ToolDefinition(ToolKind.INFRARED, "Infrarouge", "Écouter puis renvoyer le bouton d’une télécommande.", "Écouter"),
    ToolDefinition(ToolKind.SUBGHZ, "Sub-GHz", "Capturer un signal radio à 433,92 MHz.", "Écouter"),
)


def definition(kind):
    selected = ToolKind(kind)
    return next(tool for tool in TOOLS if tool.kind == selected)
