"""Bounded, explicit live reads. History and cached status never prove presence."""
import time

from app.tools.models import ToolError


MESSAGES = {
    "waiting": "Présentez la même carte pour continuer la lecture.",
    "checking": "Vérification de la présence…",
    "removed": "Carte retirée — replacez la même carte pour continuer.",
    "wrong_target": "Carte différente — replacez la carte d’origine.",
    "reading": "Carte vérifiée · lecture en cours…",
    "paused": "Lecture arrêtée · progression conservée.",
}


class ReadPaused(Exception):
    """The wait expired; return the checkpoint instead of losing recovered data."""


class LiveReadContext:
    def __init__(self, context, notify):
        self.context, self.notify = context, notify

    def __getattr__(self, name):
        return getattr(self.context, name)

    def presence(self, state):
        self.notify(state)


class TargetPresence:
    """No authentication during uncertainty, including the debounce interval.

    A generation changes on *any* miss. A result spanning a miss/replacement
    cannot be attributed to the source and must be retried after verification.
    Every probe/operation must itself have a finite transport timeout.
    """
    def __init__(self, detect, expected, context, *, absent_codes=("NO_CARD",),
                 monotonic=time.monotonic, sleep=time.sleep, wait_seconds=30,
                 interval=0.5, failures=3):
        self.detect, self.expected, self.context = detect, expected, context
        self.absent_codes = set(absent_codes)
        self.clock, self.sleep = monotonic, sleep
        self.wait_seconds, self.interval, self.failures = wait_seconds, interval, failures
        self.generation = 0
        self.state = None

    def report(self, state):
        if state != self.state:
            self.state = state
            notify = getattr(self.context, "presence", None)
            if notify:
                notify(state)
            self.context.progress(0, 1, MESSAGES[state])

    def confirm(self):
        deadline = self.clock() + self.wait_seconds
        misses = 0
        while True:
            self.context.check_cancelled()
            try:
                actual = self.detect()
            except ToolError as error:
                if error.code not in self.absent_codes:
                    raise
                actual = None
            self.context.check_cancelled()
            if actual == self.expected:
                self.report("reading")
                return self.generation
            self.generation += 1
            misses += 1
            if actual is not None:
                # Do not keep a session armed against a positively different
                # target. A later explicit Continue can verify the source again.
                self.report("wrong_target")
                raise ToolError("CARD_CHANGED", MESSAGES["wrong_target"])
            self.report("removed" if misses >= self.failures else "checking")
            if self.clock() >= deadline and misses >= self.failures:
                raise ReadPaused()
            # Small cancellable waits avoid busy RF loops and a frozen Stop.
            until = self.clock() + self.interval
            while self.clock() < until:
                self.context.check_cancelled()
                self.sleep(min(0.05, until - self.clock()))

    def perform(self, operation):
        """Verify both sides of one bounded operation, never a dictionary batch."""
        deadline = self.clock() + self.wait_seconds
        while True:
            generation = self.confirm()
            try:
                result = operation()
            except ToolError as error:
                if error.code not in self.absent_codes:
                    raise
                # A failed transaction is not a failed key attempt.
                self.generation += 1
                self.report("checking")
                self.confirm()
                if self.clock() >= deadline:
                    raise ReadPaused()
                continue
            if self.confirm() == generation:
                return result
            if self.clock() >= deadline:
                raise ReadPaused()
