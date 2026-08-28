from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.runtime.jobs import JobContext, JobFunction


class DemoKind(str, Enum):
    SUCCESS = "success"
    PROGRESS = "progress"
    FAILURE = "failure"
    CANCELLATION = "cancellation"


class DemoFailure(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class DemoJob:
    name: str
    function: JobFunction


def build_demo_job(kind: str | DemoKind, delay: float = 0.02) -> DemoJob:
    """Build a software-only job that is always explicitly marked simulation."""

    selected = DemoKind(kind)
    if delay < 0:
        raise ValueError("delay doit etre positif")

    if selected is DemoKind.SUCCESS:
        def success(context: JobContext) -> dict[str, object]:
            context.progress(1, 1, "simulation terminee")
            return {
                "simulation": True,
                "demo": selected.value,
                "message": "succes simule sans acces materiel",
            }

        return DemoJob("simulation.success", success)

    if selected is DemoKind.PROGRESS:
        def progress(context: JobContext) -> dict[str, object]:
            for step in range(1, 6):
                context.sleep(delay)
                context.progress(step, 5, f"etape simulee {step}/5")
            return {
                "simulation": True,
                "demo": selected.value,
                "steps": 5,
            }

        return DemoJob("simulation.progress", progress)

    if selected is DemoKind.FAILURE:
        def failure(context: JobContext) -> None:
            context.progress(1, 2, "preparation de l'echec simule")
            raise DemoFailure("echec de demonstration demande")

        return DemoJob("simulation.failure", failure)

    def cancellation(context: JobContext) -> dict[str, object]:
        for step in range(1, 101):
            context.sleep(max(delay, 0.005))
            context.progress(step, 100, f"attente d'annulation {step}/100")
        return {
            "simulation": True,
            "demo": selected.value,
            "message": "aucune annulation demandee",
        }

    return DemoJob("simulation.cancellation", cancellation)
