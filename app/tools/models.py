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
    ToolDefinition(ToolKind.RFID, "RFID", "Cartes et badges · détection automatique.", "Scan"),
    ToolDefinition(ToolKind.IBUTTON, "iButton", "Poser un bouton sur la sonde pour lire son identifiant.", "Lire un iButton"),
    ToolDefinition(ToolKind.INFRARED, "Infrarouge", "Les signaux de vos télécommandes, automatiquement.", ""),
    ToolDefinition(ToolKind.SUBGHZ, "Sub-GHz", "Observer l’activité radio.", ""),
)


def definition(kind):
    selected = ToolKind(kind)
    if selected is ToolKind.LF:
        selected = ToolKind.RFID
    return next(tool for tool in TOOLS if tool.kind == selected)
