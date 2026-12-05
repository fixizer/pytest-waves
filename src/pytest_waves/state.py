"""Wave state: takes the test reports and gives the verdict for each wave.

Section 2 of docs/design/pytest-waves-architecture.md.  The test of whether a
report counts as a failure is kept here, and the stop of a group uses it as
well (open item 17).
"""
from __future__ import annotations

from collections.abc import Collection, Sequence

import pytest


def counts_as_failure(report: pytest.TestReport) -> bool:
    """Whether the report makes its wave fail, and stops a group that stops at its first failure.

    A failed report counts, whether it comes from setup, call or teardown.
    Reports of skips and expected failures do not count as failed.
    """
    return report.failed


class WaveState:
    def __init__(self, waves: Sequence[str], continue_on_failure: Collection[str]) -> None:
        self._waves = list(waves)
        self._continue_on_failure = frozenset(continue_on_failure)
        self._failed: set[str] = set()
        # One verdict for each wave that has received one, in wave order:
        # None to run the wave, or the wave that caused its block.
        self._verdicts: list[str | None] = []

    def add_report(self, wave: str, report: pytest.TestReport) -> None:
        """Take a report of a test of ``wave``: one that counts as a failure makes the wave fail."""
        if counts_as_failure(report):
            self._failed.add(wave)

    def blocked_by(self, wave: str) -> str | None:
        """Return the verdict for ``wave``: None to run it, or the wave that caused its block.

        Call this only after the waves before ``wave`` have finished.  The
        first call settles the verdict of the wave, and of every wave before
        it, from the reports taken until then.  A verdict does not change
        afterwards.
        """
        index = self._waves.index(wave)
        while len(self._verdicts) <= index:
            self._verdicts.append(self._next_verdict())
        return self._verdicts[index]

    def _next_verdict(self) -> str | None:
        if not self._verdicts:
            return None  # nothing can block the first wave
        previous = self._waves[len(self._verdicts) - 1]
        cause = self._verdicts[-1]
        if cause is not None:
            return cause  # a blocked wave blocks the next one, for the same cause
        if previous in self._failed and previous not in self._continue_on_failure:
            return previous
        return None
