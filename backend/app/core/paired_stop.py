"""In-memory phase and trigger ledger for the green-only process owner."""
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass

_SECONDARY_LIMIT = 8


@dataclass(frozen=True)
class StopFailure:
    error: BaseException
    phase: str
    source: str = "-"

    @property
    def error_type(self) -> str:
        # Never format exception messages or chains: they can contain secrets.
        name = type(self.error).__name__[:80]
        return "".join(c if c.isascii() and (c.isalnum() or c == "_") else "_" for c in name)


@dataclass
class PairedStop:
    phase: str = "preflight"
    trigger: str = "none"
    interrupts: tuple[str, ...] = ()
    primary: StopFailure | None = None
    secondary: tuple[StopFailure, ...] = ()
    rollback_started: bool = False
    report_hard_failure: Callable[[bytes], None] | None = None

    def note_trigger(self, trigger: str) -> None:
        if self.trigger == "none":
            self.trigger = trigger

    def interrupt(self, trigger: str) -> None:
        self.note_trigger(trigger)
        if trigger not in self.interrupts:
            self.interrupts += (trigger,)

    def fail(self, exc: BaseException, *, phase: str | None = None, source: str = "-") -> None:
        # The shared lifespan may propagate aggregates already recorded at the
        # stage boundaries. Walk leaves without re-labeling known errors.
        if isinstance(exc, BaseExceptionGroup):
            for error in exc.exceptions:
                self.fail(error, phase=phase, source=source)
                if len(self.secondary) >= _SECONDARY_LIMIT:
                    break
            return
        failure = StopFailure(exc, phase or self.phase, source)
        if self.primary is None:
            # Publish the error and its phase together for the watchdog thread.
            self.primary = failure
        elif (self.primary.error is not exc and len(self.secondary) < _SECONDARY_LIMIT
              and all(item.error is not exc for item in self.secondary)):
            self.secondary += (failure,)

    def diagnostic(self) -> str:
        first = self.primary
        secondary = ",".join(f"{item.phase}/{item.source}/{item.error_type}" for item in self.secondary)
        return (
            f"phase={self.phase}; trigger={self.trigger}; primary_type={first.error_type if first else 'none'}; "
            f"interrupts={','.join(self.interrupts)}; failure_phase={first.phase if first else None}; "
            f"source={first.source if first else '-'}; secondary={secondary}"
        )


paired_stop: ContextVar[PairedStop | None] = ContextVar("green530_stop", default=None)


def stop_phase(phase: str) -> None:
    if state := paired_stop.get():
        state.phase = phase


def stop_failed(exc: BaseException) -> None:
    if state := paired_stop.get():
        state.fail(exc)
