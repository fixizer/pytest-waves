"""Failed tests that a plugin runs again (architecture section 6, "Reruns"; open items 22 and 28).

Only the last result of a test counts, for its wave and for the stop of its
group: a failure of an attempt that a plugin runs again does not, whether it
is in setup, in the call, in teardown or in a subtest.  What tells such an
attempt is a report of it with the outcome "rerun", which pytest-rerunfailures
gives.  pytest reports a failed subtest at once, before the plugin decides, so
such a report takes back what the attempt has reported.

The test environment has pytest-xdist only, so a conftest file stands in for
pytest-rerunfailures.  The tests hold in both ways of running, but those that
need two workers, which pass -n themselves.  A worker crash is not run again
(test_parallel.py).
"""
from __future__ import annotations

import pathlib
import time

import pytest

BOTH = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

#: Stands in for pytest-rerunfailures 16.7 with --reruns 1: a test that fails is run once more, unless its marker says
#: flaky(reruns=0).  It keeps the order of the plugin's reports.  Each attempt has a start and a finish, and the
#: reports of setup, call and teardown come together, after the teardown; so that of a failed subtest, which pytest makes
#: while the test runs, comes before them.  In an attempt that is run again, the report of each failed phase has the
#: outcome "rerun", and that of the call as well when only a subtest failed.  The plugin takes the failed subtests of
#: such an attempt out of pytest's counts too, and this stand-in only in the process that runs the test, so no test here
#: looks at the exit code of a run in which a subtest failed first and passed then.
RERUNS = """
import pytest
from _pytest.runner import runtestprotocol
from _pytest.subtests import failed_subtests_key


def pytest_configure(config):
    config.addinivalue_line("markers", "flaky(reruns): how often the test is run again when it fails.")


def pytest_runtest_protocol(item, nextitem):
    marker = item.get_closest_marker("flaky")
    reruns = 1 if marker is None else marker.kwargs["reruns"]
    failed_subtests = item.config.stash[failed_subtests_key]
    for attempt in range(reruns + 1):
        item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
        again = False
        for report in runtestprotocol(item, nextitem=nextitem, log=False):
            failed = report.failed or (report.when == "call" and sum(failed_subtests.values()) > 0)
            if failed and attempt < reruns:
                report.outcome, again = "rerun", True
            item.ihook.pytest_runtest_logreport(report=report)
        item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
        failed_subtests.clear()
        if not again:
            break
    return True


def pytest_report_teststatus(report):
    if report.outcome == "rerun":
        return "rerun", "R", "RERUN"
"""

#: What a test module needs to fail in its first attempts: ``attempt()`` gives the number of the attempt, from 1.
ATTEMPT = """
import pathlib
import time

import pytest

COUNT = pathlib.Path(__file__).with_suffix(".attempts")


def attempt():
    COUNT.write_text((COUNT.read_text() if COUNT.exists() else "") + "x")
    return len(COUNT.read_text())
"""

STOPS = 'pytestmark = pytest.mark.wave_group(by="module", stop_on_failure=True)\n'

#: The place of a failure in test_1: the module, whose test_1 fails there while FAILS holds, and test_2 after it.
PLACES = {
    "in setup": """
@pytest.fixture
def resource():
    assert not (FAILS)


def test_1(resource):
    pass
""",
    "in the call": """
def test_1():
    assert not (FAILS)
""",
    "in teardown": """
@pytest.fixture
def resource():
    yield
    assert not (FAILS)


def test_1(resource):
    pass
""",
    "in a subtest": """
def test_1(subtests):
    with subtests.test("one"):
        assert not (FAILS)
""",
}
SECOND = "\n\ndef test_2():\n    pass\n"
T1, T2, LATER = "test_a.py::test_1", "test_a.py::test_2", "test_b.py::test_later"


def project(pytester, module: str) -> None:
    """Waves a and b: ``module`` is test_a.py in wave a, and test_later of test_b.py is in wave b."""
    pytester.makeini("[pytest]\nwaves = a b\nwaves_default = a\n")
    pytester.makeconftest(RERUNS)
    (pytester.path / "test_a.py").write_text(module)
    pytester.makepyfile(test_b='import pytest\n\n\n@pytest.mark.wave("b")\ndef test_later():\n    pass\n')


@BOTH
@pytest.mark.parametrize("stops", [True, False], ids=["in a group that stops", "in a group that does not stop"])
@pytest.mark.parametrize("place", list(PLACES))
def test_failure_that_passes_on_the_rerun_does_not_count(pytester, run, place, stops):
    project(pytester, ATTEMPT + (STOPS if stops else "") + PLACES[place].replace("FAILS", "attempt() == 1") + SECOND)

    result = run()

    # test_1 fails in its first attempt and passes in its second.  Its last result counts, so its group goes on, and so
    # does the stop not reach its own second attempt; and its wave passes, so the next one runs.
    assert result.outcomes[T1].count("rerun") == 1, result.outcomes
    assert result.outcomes[T1].endswith("passed" if place != "in setup" else "rerun, passed"), result.outcomes
    assert (result.outcomes[T2], result.outcomes[LATER]) == ("passed", "passed")
    assert result.skip_reasons == {}


@BOTH
@pytest.mark.parametrize("place", list(PLACES))
def test_failure_that_comes_again_on_the_rerun_counts(pytester, run, place):
    project(pytester, ATTEMPT + STOPS + PLACES[place].replace("FAILS", "True") + SECOND)

    result = run()

    # test_1 is run again, not skipped by the stop that its first attempt would make, and fails again: that is reported,
    # it stops the group, and the wave blocks the next one.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes[T1].count("rerun") == 1, result.outcomes
    assert "skipped" not in result.outcomes[T1] and result.outcomes[T1].split("rerun")[1].strip(", "), result.outcomes
    assert (result.outcomes[T2], result.outcomes[LATER]) == ("skipped", "skipped")
    assert result.skip_reasons == {
        T2: f"group 'test_a.py' is stopped: {T1} failed",
        LATER: "wave 'b' is blocked: wave 'a' failed",
    }


@BOTH
def test_failed_subtest_of_a_test_that_is_not_run_again_counts(pytester, run):
    project(pytester, "import pytest\n\n" + STOPS + PLACES["in a subtest"].replace("FAILS", "True") + SECOND)
    (pytester.path / "conftest.py").unlink()

    result = run()

    # Without a plugin that runs tests again, a failed subtest is a failure of its test, although the rest of the test passes.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.skip_reasons == {
        T2: f"group 'test_a.py' is stopped: {T1} failed",
        LATER: "wave 'b' is blocked: wave 'a' failed",
    }


@BOTH
def test_rerun_of_a_test_that_the_stop_skipped_leaves_the_group_stopped(pytester, run):
    chain = 'pytestmark = pytest.mark.wave_group("chain", stop_on_failure=True)\n'
    project(
        pytester,
        ATTEMPT + chain + """

@pytest.fixture(scope="module")
def resource():
    yield
    assert attempt() > 1


@pytest.mark.flaky(reruns=0)
def test_1(resource):
    assert False


def test_2():
    pass
""",
    )
    pytester.makepyfile(test_a2=f"import pytest\n\n{chain}\n\ndef test_3():\n    pass\n")

    result = run()

    # test_1 stops the group.  The stop skips test_2, and the fixture of its module fails in its teardown, so test_2 is run
    # again and passes that time.  This takes back the failure of test_2 alone: the group stays stopped, by test_1.
    reason = f"named group 'chain' is stopped: {T1} failed"
    assert result.outcomes[T1] == "failed"
    assert result.outcomes[T2] == "skipped, rerun, skipped"
    assert result.outcomes["test_a2.py::test_3"] == "skipped"
    assert result.skip_reasons == {
        T2: reason,
        "test_a2.py::test_3": reason,
        LATER: "wave 'b' is blocked: wave 'a' failed",
    }


@BOTH
def test_rerun_of_one_copy_of_a_test_leaves_the_failure_of_the_other(pytester, run):
    project(pytester, ATTEMPT + "\n\ndef test_1():\n    assert attempt() == 4\n")

    result = run("--keep-duplicates", "test_a.py", "test_a.py", "test_b.py")

    # The two copies of test_1 have one node id.  The first fails in both of its attempts, and the second fails once and
    # passes on its rerun.  That takes back the failure of the attempt that was run again, not the final failure of the first
    # copy, so the wave has failed.
    assert result.outcomes[T1] == "rerun, failed, rerun, passed"
    assert result.skip_reasons == {LATER: "wave 'b' is blocked: wave 'a' failed"}


def test_worker_crash_after_a_failure_that_passed_on_the_rerun_fails_the_test_it_was_running(pytester, run):
    crash = '\n\ndef test_2():\n    import os\n\n    os._exit(1)\n'
    project(pytester, ATTEMPT + STOPS + PLACES["in a subtest"].replace("FAILS", "attempt() == 1") + crash)

    result = run("-n", "2")

    # The subtest of test_1 fails in its first attempt, and test_1 passes on its rerun, so the group has not stopped, and
    # test_2 was running when its worker crashed.  So the crash is reported for test_2, not as an error for the worker.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes[T2] == "failed"
    assert result.collection_errors == []
    result.stdout.fnmatch_lines([f"*worker 'gw*' crashed while running '{T2}'*"])


class NoteTheFailures:
    """A plugin of the controller: it makes a file for each test, by its name, when it hears that the test failed."""

    def __init__(self, directory: pathlib.Path) -> None:
        self._directory = directory

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.failed:
            (self._directory / f"failed-{report.nodeid.rpartition('::')[2]}").touch()


def test_failure_of_another_test_during_an_attempt_that_is_run_again_stays(pytester, run):
    wait = """
def wait_for(name):
    deadline = time.monotonic() + 10
    while not pathlib.Path(__file__).with_name(name).exists():
        assert time.monotonic() < deadline, name
        time.sleep(0.05)
"""
    project(
        pytester,
        ATTEMPT + wait + """

def test_1(subtests):
    first = attempt() == 1
    with subtests.test("one"):
        assert not first
    if first:
        wait_for("failed-test_other")
""",
    )
    (pytester.path / "test_a2.py").write_text(
        ATTEMPT + wait + """

@pytest.mark.flaky(reruns=0)
def test_other():
    wait_for("failed-test_1")
    assert False
"""
    )

    result = run("-n", "2", plugins=[NoteTheFailures(pytester.path)])

    # The subtest of test_1 fails first, and while that attempt is still running, test_other fails for good on the other
    # worker.  Then test_1 passes on its rerun, which takes back the first failure of the wave but not the second one: the wave
    # has failed.
    assert result.outcomes[T1].count("rerun") == 1 and result.outcomes[T1].endswith("passed"), result.outcomes
    assert result.outcomes["test_a2.py::test_other"] == "failed"
    assert result.skip_reasons == {LATER: "wave 'b' is blocked: wave 'a' failed"}
