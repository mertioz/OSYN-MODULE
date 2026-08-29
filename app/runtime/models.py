from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping


MAX_JSON_BYTES = 65_536


def utc_now() -> str:
    """Return a compact, sortable UTC timestamp."""

    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def json_value(value: Any) -> Any:
    """Validate and detach a value intended for persistence or CLI output."""

    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if len(encoded.encode("utf-8")) > MAX_JSON_BYTES:
        raise ValueError(
            f"valeur JSON trop volumineuse (maximum {MAX_JSON_BYTES} octets)"
        )
    return json.loads(encoded)


class JobState(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

    @property
    def terminal(self) -> bool:
        return self in {
            JobState.SUCCEEDED,
            JobState.FAILED,
            JobState.CANCELLED,
        }


class LogicalResource(str, Enum):
    PICO = "pico"
    PROXMARK = "proxmark"
    SUBGHZ = "subghz"
    INFRARED = "infrared"
    IBUTTON = "ibutton"
    WIFI = "wifi"
    BLUETOOTH = "bluetooth"
    LAN = "lan"
    USB = "usb"


@dataclass(frozen=True, slots=True)
class JobProgress:
    current: int
    total: int
    message: str
    updated_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if isinstance(self.current, bool) or not isinstance(self.current, int):
            raise TypeError("current doit etre un entier")
        if isinstance(self.total, bool) or not isinstance(self.total, int):
            raise TypeError("total doit etre un entier")
        if self.total <= 0 or not 0 <= self.current <= self.total:
            raise ValueError("la progression doit respecter 0 <= current <= total")
        if not isinstance(self.message, str):
            raise TypeError("message doit etre une chaine")

    @property
    def percent(self) -> float:
        return round(self.current * 100 / self.total, 1)

    def to_dict(self) -> dict[str, Any]:
        return {
            "current": self.current,
            "total": self.total,
            "percent": self.percent,
            "message": self.message,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, values: Mapping[str, Any]) -> JobProgress:
        return cls(
            current=values["current"],
            total=values["total"],
            message=values.get("message", ""),
            updated_at=values.get("updated_at", utc_now()),
        )


@dataclass(frozen=True, slots=True)
class JobError:
    code: str
    error_type: str
    message: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.code or not self.error_type or not self.message:
            raise ValueError("une erreur de job doit etre entierement renseignee")
        object.__setattr__(self, "details", json_value(dict(self.details)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "type": self.error_type,
            "message": self.message,
            "details": dict(self.details),
        }

    @classmethod
    def from_dict(cls, values: Mapping[str, Any]) -> JobError:
        return cls(
            code=values["code"],
            error_type=values.get("type", "RuntimeError"),
            message=values["message"],
            details=values.get("details", {}),
        )


@dataclass(slots=True)
class JobRecord:
    id: str
    name: str
    state: JobState
    created_at: str
    resources: tuple[str, ...] = ()
    simulation: bool = False
    started_at: str | None = None
    finished_at: str | None = None
    progress: JobProgress | None = None
    result: Any = None
    error: JobError | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "state": self.state.value,
            "simulation": self.simulation,
            "resources": list(self.resources),
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "progress": self.progress.to_dict() if self.progress else None,
            "result": json_value(self.result),
            "error": self.error.to_dict() if self.error else None,
        }

    def snapshot(self) -> JobRecord:
        return JobRecord.from_dict(self.to_dict())

    @classmethod
    def from_dict(cls, values: Mapping[str, Any]) -> JobRecord:
        progress = values.get("progress")
        error = values.get("error")
        return cls(
            id=values["id"],
            name=values["name"],
            state=JobState(values["state"]),
            simulation=bool(values.get("simulation", False)),
            resources=tuple(values.get("resources", ())),
            created_at=values["created_at"],
            started_at=values.get("started_at"),
            finished_at=values.get("finished_at"),
            progress=JobProgress.from_dict(progress) if progress else None,
            result=json_value(values.get("result")),
            error=JobError.from_dict(error) if error else None,
        )


@dataclass(frozen=True, slots=True)
class RuntimeEvent:
    id: str
    sequence: int
    event_type: str
    source: str
    occurred_at: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    simulation: bool = False

    def __post_init__(self) -> None:
        if not self.id or not self.event_type or not self.source:
            raise ValueError("un evenement doit avoir un id, un type et une source")
        object.__setattr__(self, "payload", json_value(dict(self.payload)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "sequence": self.sequence,
            "type": self.event_type,
            "source": self.source,
            "occurred_at": self.occurred_at,
            "simulation": self.simulation,
            "payload": dict(self.payload),
        }

    @classmethod
    def from_dict(cls, values: Mapping[str, Any]) -> RuntimeEvent:
        return cls(
            id=values["id"],
            sequence=int(values.get("sequence", 0)),
            event_type=values.get("type", values.get("event_type")),
            source=values["source"],
            occurred_at=values["occurred_at"],
            simulation=bool(values.get("simulation", False)),
            payload=values.get("payload", {}),
        )
