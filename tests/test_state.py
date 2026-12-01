"""Wave state (architecture section 2, "Wave state").

The functional tests cover the verdicts through whole runs.  Here is the one
rule a sequential run cannot show, because there a wave gets no report after
the next wave has started: a verdict is given once and does not change.
"""
from __future__ import annotations

from types import SimpleNamespace

from pytest_waves.state import WaveState

FAILED = SimpleNamespace(failed=True)


def test_verdict_does_not_change_after_it_is_given():
    state = WaveState(["a", "b", "c"], continue_on_failure=[])
    assert state.blocked_by("b") is None

    state.add_report("a", FAILED)

    # Wave a counted as passed when wave b got its verdict, and wave b ran.
    assert state.blocked_by("b") is None
    assert state.blocked_by("c") is None


def test_verdict_of_a_later_wave_settles_the_waves_before_it():
    state = WaveState(["a", "b", "c"], continue_on_failure=[])
    assert state.blocked_by("c") is None

    state.add_report("a", FAILED)

    assert state.blocked_by("b") is None
