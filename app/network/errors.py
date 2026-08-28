from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(slots=True)
class NetworkBackendError(RuntimeError):
    code: str
    backend: str
    operation: str
    message: str
    retryable: bool = False
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        RuntimeError.__init__(self, self.message)
        self.details = dict(self.details)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "backend": self.backend,
            "operation": self.operation,
            "message": self.message,
            "retryable": self.retryable,
            "details": dict(self.details),
        }
