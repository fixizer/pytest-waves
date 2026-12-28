"""Wave state (architecture section 2, "Wave state").

The functional tests cover the verdicts through whole runs.  Here is the one
rule that a sequential run shows only with a plugin that runs or reports a test
once more, because there a wave gets no report after the next wave has started:
a verdict is given once and does not change.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from pytest_waves.classify import Group
from pytest_waves.state import Failures, WaveState

#: A failed report of a test of wave a, with the group and the node id of the test.
FAILED = Group("a", "module", "test_a.py"), "test_a.py::test_1", SimpleNamespace(outcome="failed", failed=True)


@pytest.fixture
def failures():
    return Failures()


@pytest.fixture
def state(failures):
    return WaveState(["a", "b", "c"], [], failures)


def test_verdict_does_not_change_after_it_is_given(state, failures):
    assert state.blocked_by("b") is None

    failures.add(*FAILED)

    # Wave a counted as passed when wave b got its verdict, and wave b ran.
    assert state.blocked_by("b") is None
    assert state.blocked_by("c") is None


def test_verdict_of_a_later_wave_settles_the_waves_before_it(state, failures):
    assert state.blocked_by("c") is None

    failures.add(*FAILED)

    assert state.blocked_by("b") is None
