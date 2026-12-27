"""Failing a periodic job that finished its work but recorded errors (#626).

A worker that catches its own errors and returns a summary ends as Success in
the Procrastinate queue, so nothing alerts (review findings R2R-02, PSA-10).
Workers keep sweeping past individual failures, then call
``raise_if_errors`` so the job ends as Failed with the reasons attached.
"""

from __future__ import annotations

from typing import Any

_MAX_ERRORS_IN_MESSAGE = 5
_MAX_ERROR_CHARS = 300


class PeriodicJobError(RuntimeError):
    """A periodic job completed its sweep but one or more steps failed."""

    def __init__(self, job_name: str, errors: list[str], summary: dict[str, Any]) -> None:
        self.job_name = job_name
        self.errors = list(errors)
        self.summary = dict(summary)
        super().__init__(f"{job_name}: {len(self.errors)} error(s): {summarise_errors(errors)}")


def summarise_errors(errors: list[str]) -> str:
    """Join errors for a log line or message, bounded so one bad run stays readable."""
    shown = [e[:_MAX_ERROR_CHARS] for e in errors[:_MAX_ERRORS_IN_MESSAGE]]
    more = len(errors) - len(shown)
    return "; ".join(shown) + (f"; … and {more} more" if more > 0 else "")


def raise_if_errors(job_name: str, errors: list[str], summary: dict[str, Any]) -> None:
    """Raise ``PeriodicJobError`` when ``errors`` is non-empty; otherwise do nothing."""
    if errors:
        raise PeriodicJobError(job_name, errors, summary)
