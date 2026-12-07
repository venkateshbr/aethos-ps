"""In-memory phase and trigger ledger for the green-only process owner."""
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class PairedStop:
    phase: str = "preflight"
    trigger: str = "none"
    interrupts: tuple[str, ...] = ()
    primary: BaseException | None = None
    failure_phase: str | None = None
    rollback_started: bool = False
    report_hard_failure: Callable[[bytes], None] | None = None

    def note_trigger(self, trigger: str) -> None:
        if self.trigger == "none":
            self.trigger = trigger

    def interrupt(self, trigger: str) -> None:
        self.note_trigger(trigger)
        if trigger not in self.interrupts:
            self.interrupts += (trigger,)

    def fail(self, exc: BaseException) -> None:
        if self.primary is None:
            self.primary = exc
            self.failure_phase = self.phase


paired_stop: ContextVar[PairedStop | None] = ContextVar("green530_stop", default=None)


def stop_phase(phase: str) -> None:
    if state := paired_stop.get():
        state.phase = phase
