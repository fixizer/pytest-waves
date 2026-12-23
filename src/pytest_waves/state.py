"""Wave state: the failures that count, and the verdict for each wave.

Section 2 of docs/design/pytest-waves-architecture.md.  The process that runs
the tests and the scheduler of a parallel run each keep the failures of the
reports that they take, for the waves and for the groups: the verdicts, the
stop of a group and the scheduler's crash item rest on them (open items 17
and 28).
"""
from __future__ import annotations

from collections.abc import Collection, Sequence

import pytest

from pytest_waves.classify import Group


def counts_as_failure(report: pytest.TestReport) -> bool:
    """Whether the report is a failure, which makes its wave fail and stops a group that stops at its first failure.

    A failed report counts, whether it comes from setup, call or teardown,
    and so does that of a failed subtest.  Reports of skips and expected
    failures do not count as failed.  A failure of an attempt that a plugin
    runs again is taken back (see Failures).
    """
    return report.failed


class Failures:
    """The failures that count, for each wave and for each group, in the order in which their reports came.

    Only the last result of a test counts (concept section 5.1).  A plugin
    that runs a failed test again, such as pytest-rerunfailures, gives a
    report of the attempt that it runs again the outcome "rerun": that of
    each failed phase, and that of the call when only a subtest failed.  But
    pytest reports a failed subtest at once, as a failure of the test, before
    the plugin decides.  So a report with that outcome takes back the
    failures of its test since the last start of the test.  The failures
    before that start stay: with --keep-duplicates two copies of a test have
    one node id, and the final failure of the first copy still counts when
    the second is run again.  The failures of other tests stay as well, so
    each failure is kept, not only the first one of a wave or a group.
    """

    def __init__(self) -> None:
        #: For each wave and each group, the tests of its failures that count, each under the number of the failure.
        self._failed: dict[str | Group, dict[int, str]] = {}
        #: For each test, the numbers of its failures since its last start.
        self._since_start: dict[str, list[int]] = {}
        #: The number of the last failure.
        self._number = 0

    def start(self, nodeid: str) -> None:
        """Take the start of a test (pytest_runtest_logstart), which a plugin gives again for each attempt."""
        self._since_start[nodeid] = []

    def add(self, group: Group, report: pytest.TestReport) -> None:
        """Take a report of a test of ``group``, for the group and for its wave."""
        since_start = self._since_start.setdefault(report.nodeid, [])
        if report.outcome == "rerun":
            for number in since_start:
                del self._failed[group.wave][number], self._failed[group][number]
            since_start.clear()
        elif counts_as_failure(report):
            self._number += 1
            for owner in (group.wave, group):
                self._failed.setdefault(owner, {})[self._number] = report.nodeid
            since_start.append(self._number)

    def first(self, owner: str | Group) -> str | None:
        """The node id of the first test whose failure counts for this wave or this group, or None if none does."""
        return next(iter(self._failed.get(owner, {}).values()), None)


class WaveState:
    def __init__(self, waves: Sequence[str], continue_on_failure: Collection[str], failures: Failures) -> None:
        self._waves = list(waves)
        self._continue_on_failure = frozenset(continue_on_failure)
        #: A wave with a failure that counts has failed.  The process that has the wave state adds the reports.
        self._failures = failures
        # One verdict for each wave that has received one, in wave order:
        # None to run the wave, or the wave that caused its block.
        self._verdicts: list[str | None] = []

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
        if self._failures.first(previous) is not None and previous not in self._continue_on_failure:
            return previous
        return None
