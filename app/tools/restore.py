"""Reviewed, single-use plans and bounded write/read-back execution."""
from dataclasses import dataclass, field
import hashlib
import re
import threading
import time
import uuid

from app.runtime.jobs import JobContext, JobCancelled
from app.tools.models import ToolError


def fingerprint(capture):
    return hashlib.sha256(capture.encode()).hexdigest()


class DeadlineContext:
    def __init__(self, parent, seconds):
        self.parent = parent
        self.deadline = time.monotonic() + seconds
        self.job_id = parent.job_id

    def check_cancelled(self):
        self.parent.check_cancelled()
        if time.monotonic() >= self.deadline:
            raise ToolError("OPERATION_TIMEOUT", "La durée maximale de l’opération est dépassée.")

    def progress(self, *args):
        self.check_cancelled()
        return self.parent.progress(*args)

    def presence(self, state):
        notify = getattr(self.parent, "presence", None)
        if notify:
            notify(state)

    def sleep(self, seconds):
        self.check_cancelled()
        self.parent.sleep(min(seconds, max(0, self.deadline-time.monotonic())))
        self.check_cancelled()


@dataclass(frozen=True)
class Change:
    address: int
    before: str
    after: str
    credential: tuple = field(default=(), repr=False)

    def __post_init__(self):
        if type(self.address) is not int or not 0 <= self.address < 256:
            raise ValueError("adresse de zone invalide")
        for name in ("before", "after"):
            value = getattr(self, name)
            if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9A-Fa-f]{2})*", value):
                raise ValueError("données de zone hexadécimales invalides")
            object.__setattr__(self, name, value.upper())


@dataclass(frozen=True)
class RestorePlan:
    source_id: str
    source_digest: str
    source_title: str
    kind: str
    target: dict
    changes: tuple[Change, ...]
    preserved: tuple[str, ...]
    skipped: tuple[dict, ...] = ()
    unchanged: int = 0
    checks: tuple[Change, ...] = field(default=(), repr=False)
    identifier: str = field(default_factory=lambda: uuid.uuid4().hex)
    created: float = field(default_factory=time.monotonic)

    def summary(self):
        return {"id": self.identifier, "source_id": self.source_id, "source": self.source_title, "target": self.target,
                "kind": self.kind, "compatibility": "Données prévues compatibles ; aucune promesse de clone complet.",
                "changes": [{"address": c.address, "before": c.before, "after": c.after} for c in self.changes],
                "preserved": self.preserved, "skipped": self.skipped, "unchanged": self.unchanged,
                "verification": "Relire chaque zone écrite et comparer ses octets.",
                "requires_confirmation": True}


def execute_plan(plan, session, context, *, confirmed=False, publish=None, monotonic=time.monotonic):
    if not confirmed:
        raise ToolError("CONFIRM_REQUIRED", "Confirmez le plan avant toute écriture.")
    if monotonic() - plan.created > 300:
        raise ToolError("PLAN_EXPIRED", "Le plan a expiré ; vérifiez la cible à nouveau.")
    result = {"state": "FAILED", "planned": len(plan.changes), "verified": [], "failed": [],
              "unwritten": [c.address for c in plan.changes], "skipped": len(plan.skipped), "cancelled": False,
              "unchanged_verified": []}
    deadline = monotonic() + 120
    finished = False
    # Once a write is attempted, read-back must finish even if Stop was pressed.
    # This context is used only for the adapter's bounded immediate read-back.
    context = DeadlineContext(context, 120)
    try:
        context.check_cancelled()
        session.check_target(plan.target, context)
        for check in plan.checks:
            context.check_cancelled()
            session.check_target(plan.target, context)
            if session.read(check, context) != check.before:
                raise ToolError("TARGET_CHANGED", "Une zone inchangée du plan a été modifiée ; préparez un nouveau plan.")
        for index, change in enumerate(plan.changes):
            context.check_cancelled()
            if monotonic() >= deadline:
                raise ToolError("RESTORE_TIMEOUT", "Restauration arrêtée à sa limite de durée.")
            context.progress(index, len(plan.changes), f"Zone {index + 1}/{len(plan.changes)} · écriture puis vérification")
            session.check_target(plan.target, context)
            if session.read(change, context) != change.before:
                raise ToolError("TARGET_CHANGED", "La cible a changé depuis le plan ; aucune écriture supplémentaire.")
            context.check_cancelled()
            session.check_target(plan.target, context)
            write_error = None
            try:
                session.write(change, context)
            except Exception as error:
                write_error = error
            try:
                verification = DeadlineContext(JobContext(context.job_id, threading.Event(), lambda *args: None), 10)
                session.check_target(plan.target, verification)
                observed = session.read(change, verification)
                if observed != change.after:
                    raise ToolError("VERIFY_FAILED", "La relecture ne correspond pas aux données prévues.")
                result["verified"].append(change.address)
                result["unwritten"].remove(change.address)
            except Exception:
                result["failed"].append(change.address)
                result["unwritten"].remove(change.address)
                raise
            if write_error:
                raise write_error
        for check in plan.checks:
            context.check_cancelled()
            session.check_target(plan.target, context)
            if session.read(check, context) != check.after:
                raise ToolError("VERIFY_FAILED", "Une zone qui devait être conservée ne correspond plus au plan.")
            result["unchanged_verified"].append(check.address)
        finished = True
    except JobCancelled:
        result["cancelled"] = True
        raise
    finally:
        complete = len(result["verified"]) == len(plan.changes) and not result["failed"]
        result["state"] = "VERIFIED" if finished and complete and not plan.skipped and not result["cancelled"] else "PARTIAL" if result["verified"] or plan.unchanged else "FAILED"
        if publish:
            publish(result)
    return result
