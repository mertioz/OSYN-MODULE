from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class ModuleStatus(str, Enum):
    """Etats communs a tous les sous-systemes OSYN."""

    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    DISABLED = "DISABLED"
    ERROR = "ERROR"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class ModuleReport:
    """Instantane serialisable de l'etat d'un module."""

    identifier: str
    display_name: str
    description: str
    status: ModuleStatus
    message: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.identifier.strip():
            raise ValueError("L'identifiant du module ne peut pas etre vide")
        if not self.display_name.strip():
            raise ValueError("Le nom lisible du module ne peut pas etre vide")
        if not self.description.strip():
            raise ValueError("La description du module ne peut pas etre vide")
        object.__setattr__(self, "metadata", dict(self.metadata))

    def to_dict(self) -> dict[str, Any]:
        return {
            "identifier": self.identifier,
            "display_name": self.display_name,
            "description": self.description,
            "status": self.status.value,
            "message": self.message,
            "metadata": dict(self.metadata),
        }


class OSYNModule(ABC):
    """Contrat minimal que devront respecter les futurs pilotes OSYN."""

    def __init__(self, identifier: str, display_name: str, description: str) -> None:
        if not identifier.strip():
            raise ValueError("L'identifiant du module ne peut pas etre vide")
        if not display_name.strip():
            raise ValueError("Le nom lisible du module ne peut pas etre vide")
        if not description.strip():
            raise ValueError("La description du module ne peut pas etre vide")
        self.identifier = identifier
        self.display_name = display_name
        self.description = description

    def report(
        self,
        status: ModuleStatus,
        message: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> ModuleReport:
        return ModuleReport(
            identifier=self.identifier,
            display_name=self.display_name,
            description=self.description,
            status=status,
            message=message,
            metadata=metadata or {},
        )

    @abstractmethod
    def diagnose(self) -> ModuleReport:
        """Retourne l'etat courant sans laisser echapper d'erreur materielle."""
