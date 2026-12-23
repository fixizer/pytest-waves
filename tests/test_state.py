"""Wave state (architecture section 2, "Wave state").

The functional tests cover the verdicts through whole runs.  Here is the one
rule a sequential run cannot show, because there a wave gets no report after
the next wave has started: a verdict is given once and does not change.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from pytest_waves.classify import Group
from pytest_waves.state import Failures, WaveState

#: A failed report of a test of wave a, and the group of the test.
FAILED = SimpleNamespace(nodeid="test_a.py::test_1", outcome="failed", failed=True)
GROUP = Group("a", "module", "test_a.py")


@pytest.fixture
def failures():
    return Failures()


@pytest.fixture
def state(failures):
    return WaveState(["a", "b", "c"], [], failures)


def test_verdict_does_not_change_after_it_is_given(state, failures):
    assert state.blocked_by("b") is None

    failures.add(GROUP, FAILED)

    # Wave a counted as passed when wave b got its verdict, and wave b ran.
    assert state.blocked_by("b") is None
    assert state.blocked_by("c") is None


def test_verdict_of_a_later_wave_settles_the_waves_before_it(state, failures):
    assert state.blocked_by("c") is None

    failures.add(GROUP, FAILED)

    assert state.blocked_by("b") is None
