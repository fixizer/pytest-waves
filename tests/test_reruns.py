"""Failed tests that a plugin runs again (architecture section 6, "Reruns"; open items 22 and 28).

Only the last result of a test counts, for its wave and for the stop of its
group: a failure of an attempt that a plugin runs again does not, whether it
is in setup, in the call, in teardown or in a subtest.  What tells such an
attempt is a report of it with the outcome "rerun", which pytest-rerunfailures
gives.  pytest reports a failed subtest at once, before the plugin decides, so
such a report takes back all that the attempt has reported, and nothing else.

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
#: flaky(reruns=0).  It gives the plugin's reports in their order (but that of a subtest that fails in the first setup of
#: its test, for which the plugin gives none).  Each attempt has a start and a finish, and the reports of setup, call and
#: teardown come together, after the teardown; so that of a failed subtest, which pytest makes while the test runs, comes
#: before them.  In an attempt that is run again, the report of each failed phase has the outcome "rerun", and that of the
#: call as well when only a subtest failed.  The plugin takes the failed subtests of such an attempt out of the count of
#: failed tests that decides the exit code, and this stand-in does not.  So no test here looks at the exit code of a run in
#: which a subtest failed first and passed then.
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
@pytest.mark.parametrize("stops", [True, False], ids=["in a group that stops", "in a group that does not stop"])
def test_every_failure_of_an_attempt_that_is_run_again_is_taken_back(pytester, run, stops):
    project(
        pytester,
        ATTEMPT + (STOPS if stops else "") + """

@pytest.fixture
def resource():
    yield
    assert attempt() > 2


def test_1(subtests, resource):
    first = attempt() == 1
    for name in ["one", "two"]:
        with subtests.test(name):
            assert not first
    assert not first
""" + SECOND,
    )

    result = run()

    # In the first attempt, two subtests, the call and the teardown fail, so two reports say "rerun".  Neither subtest counts.
    assert result.outcomes[T1].count("rerun") == 2 and result.outcomes[T1].endswith("passed"), result.outcomes
    assert (result.outcomes[T2], result.outcomes[LATER]) == ("passed", "passed")
    assert result.skip_reasons == {}


#: test_1 fails in a subtest and in one other phase of its first attempt, and only the report of that phase says "rerun":
#: after a setup that fails there is no call, and pytest reports a test as passed whose subTest of unittest failed.
IN_ONE_OTHER_PHASE = {
    "setup": """

@pytest.fixture
def resource(subtests):
    first = attempt() == 1
    with subtests.test("one"):
        assert not first
    assert not first


class Test:
    def test_1(self, resource):
        pass
""",
    "teardown": """

import unittest


class Test(unittest.TestCase):
    @pytest.fixture(autouse=True)
    def resource(self):
        self.first = attempt() == 1
        yield
        assert not self.first

    def test_1(self):
        with self.subTest("one"):
            self.assertFalse(self.first)
""",
}


@BOTH
@pytest.mark.parametrize("stops", [True, False], ids=["in a group that stops", "in a group that does not stop"])
@pytest.mark.parametrize("phase", list(IN_ONE_OTHER_PHASE))
def test_report_of_any_phase_tells_an_attempt_that_is_run_again(pytester, run, phase, stops):
    project(pytester, ATTEMPT + (STOPS if stops else "") + IN_ONE_OTHER_PHASE[phase] + SECOND)

    result = run()

    test = "test_a.py::Test::test_1"
    assert result.outcomes[test].count("rerun") == 1 and result.outcomes[test].endswith("passed"), result.outcomes
    assert (result.outcomes[T2], result.outcomes[LATER]) == ("passed", "passed")
    assert result.skip_reasons == {}


@BOTH
def test_failures_of_every_attempt_that_is_run_again_are_taken_back(pytester, run):
    twice = "\n\n@pytest.mark.flaky(reruns=2)" + PLACES["in a subtest"].replace("FAILS", "attempt() < 3")
    project(pytester, ATTEMPT + STOPS + twice + SECOND)

    result = run()

    # test_1 fails in its first and in its second attempt and passes in its third.
    assert result.outcomes[T1].count("rerun") == 2 and result.outcomes[T1].endswith("passed"), result.outcomes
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
def test_failure_that_passes_on_the_rerun_does_not_count_after_another_failure_of_its_wave(pytester, run):
    project(pytester, ATTEMPT + STOPS + PLACES["in a subtest"].replace("FAILS", "attempt() == 1") + SECOND)
    pytester.makepyfile(test_0="import pytest\n\n\n@pytest.mark.flaky(reruns=0)\ndef test_fails():\n    assert False\n")

    result = run()

    # test_fails fails the wave for good, and the group of test_1, which passes on its rerun, goes on all the same.
    assert result.outcomes["test_0.py::test_fails"] == "failed"
    assert result.outcomes[T1].count("rerun") == 1 and result.outcomes[T1].endswith("passed"), result.outcomes
    assert result.outcomes[T2] == "passed"
    assert result.skip_reasons == {LATER: "wave 'b' is blocked: wave 'a' failed"}


@BOTH
def test_stop_names_the_first_test_whose_failure_counts(pytester, run):
    rest = "\n\ndef test_2():\n    assert False\n\n\ndef test_3():\n    pass\n"
    project(pytester, ATTEMPT + STOPS + PLACES["in a subtest"].replace("FAILS", "attempt() == 1") + rest)

    result = run()

    # test_1 fails first and passes on its rerun.  test_2 fails for good and stops the group.
    test_3 = "test_a.py::test_3"
    assert result.skip_reasons == {
        test_3: f"group 'test_a.py' is stopped: {T2} failed",
        LATER: "wave 'b' is blocked: wave 'a' failed",
    }
    assert result.attributes[test_3, "setup"]["skip"]["cause"]["test"] == T2


#: A test with a failed subtest, whose rest passes: the module, the test and its outcomes.  For the fixture, pytest reports
#: the test as failed as well.  For unittest's subTest it does not, so that the report of the subtest is the only failure.
FAILED_SUBTEST = {
    "of the fixture": (PLACES["in a subtest"].replace("FAILS", "True"), T1, "failed, failed"),
    "of unittest": (
        """
import unittest


class Test(unittest.TestCase):
    def test_1(self):
        with self.subTest("one"):
            self.fail()
""",
        "test_a.py::Test::test_1",
        "failed, passed",
    ),
}


@BOTH
@pytest.mark.parametrize("module, test, outcomes", FAILED_SUBTEST.values(), ids=FAILED_SUBTEST)
def test_failed_subtest_of_a_test_that_is_not_run_again_counts(pytester, run, module, test, outcomes):
    project(pytester, "import pytest\n\n" + STOPS + module + SECOND)
    (pytester.path / "conftest.py").unlink()

    result = run()

    # Without a plugin that runs tests again, a failed subtest is a failure of its test, although the rest of the test passes.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes[test] == outcomes
    assert result.skip_reasons == {
        T2: f"group 'test_a.py' is stopped: {test} failed",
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


#: Added to RERUNS, it fails test_1 in one of its teardowns, the one that says N among all of them in the run.
FAILS_IN_A_TEARDOWN = """

def pytest_runtest_teardown(item):
    if item.name == "test_1":
        count = item.config.rootpath / "teardowns"
        count.write_text((count.read_text() if count.exists() else "") + "x")
        assert len(count.read_text()) != N
"""


@BOTH
def test_rerun_of_a_copy_that_the_stop_skipped_leaves_the_group_stopped(pytester, run):
    project(pytester, "import pytest\n\n" + STOPS + "\n\ndef test_1():\n    assert False\n")
    pytester.makeconftest(RERUNS + FAILS_IN_A_TEARDOWN.replace("N", "3"))

    result = run("--keep-duplicates", "test_a.py", "test_a.py", "test_b.py")

    # The two copies of test_1 have one node id.  The first fails in both of its attempts and stops the group.  The stop
    # skips the second, which fails in its teardown and is run again.  That takes back nothing of the first copy, so the
    # stop skips the second again, and its report says so again.
    assert result.outcomes[T1] == "rerun, failed, skipped, rerun, skipped"
    assert result.skip_reasons == {
        T1: f"group 'test_a.py' is stopped: {T1} failed",
        LATER: "wave 'b' is blocked: wave 'a' failed",
    }
    group = {"kind": "module", "key": "test_a.py"}
    skip = {"kind": "stopped", "cause": {"wave": "a", "group": group, "test": T1}}
    assert result.attributes[T1, "setup"] == {"wave": "a", "group": group, "skip": skip}


@BOTH
def test_test_of_a_blocked_wave_that_is_run_again_is_blocked_again(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\nwaves_default = a\n")
    pytester.makeconftest(RERUNS + FAILS_IN_A_TEARDOWN.replace("N", "1"))
    pytester.makepyfile(
        test_a="import pytest\n\n\n@pytest.mark.flaky(reruns=0)\ndef test_fails():\n    assert False\n",
        test_b='import pytest\n\n\n@pytest.mark.wave("b")\ndef test_1():\n    pass\n',
    )

    result = run()

    # The block skips test_1, which fails in its teardown and is run again.  The block skips it again, and its report says so
    # again.
    test = "test_b.py::test_1"
    assert result.outcomes[test] == "skipped, rerun, skipped"
    assert result.skip_reasons == {test: "wave 'b' is blocked: wave 'a' failed"}
    assert result.attributes[test, "setup"]["skip"] == {"kind": "blocked", "cause": {"wave": "a", "group": None, "test": None}}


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
    assert result.outcomes[T2] == "failed"
    assert result.collection_errors == []
    result.stdout.fnmatch_lines([f"*worker 'gw*' crashed while running '{T2}'*"])


#: Added to RERUNS, it ends the worker after the first attempt of test_1, before the second starts.
CRASH_BETWEEN_THE_ATTEMPTS = """

def pytest_sessionstart(session):
    global in_a_worker
    in_a_worker = hasattr(session.config, "workerinput")


def pytest_runtest_logfinish(nodeid):
    import os

    # The controller calls this hook as well, for the tests of the workers.
    if in_a_worker and nodeid.endswith("test_1"):
        os._exit(1)
"""


@pytest.mark.parametrize("moment", ["between the attempts", "in the second attempt, before its first report", "in the second attempt"])
def test_worker_crash_at_a_test_that_is_run_again_fails_that_test(pytester, run, moment):
    project(
        pytester,
        ATTEMPT + STOPS + f"""

def test_1(subtests):
    import os

    moment = {moment!r} if attempt() == 2 else None
    if moment == "in the second attempt, before its first report":
        os._exit(1)
    with subtests.test("one"):
        assert moment
    if moment == "in the second attempt":
        os._exit(1)
""" + SECOND,
    )
    if moment == "between the attempts":
        pytester.makeconftest(RERUNS + CRASH_BETWEEN_THE_ATTEMPTS)

    result = run("-n", "2")

    # The worker has started test_1 and not finished it, so test_1 is the crash item.
    assert result.outcomes[T1].endswith("rerun, failed"), result.outcomes
    assert result.collection_errors == []
    result.stdout.fnmatch_lines([f"*worker 'gw*' crashed while running '{T1}'*"])


class NoteTheEvents:
    """A plugin of the controller: it makes a file for each start and for each failure of a test when it hears of it."""

    def __init__(self, directory: pathlib.Path) -> None:
        self._directory = directory

    def _note(self, event: str, nodeid: str) -> None:
        (self._directory / f"{event}-{nodeid.replace('::', '-')}").touch()

    def pytest_runtest_logstart(self, nodeid: str) -> None:
        self._note("started", nodeid)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.failed:
            self._note("failed", report.nodeid)


#: What a test module needs, after ATTEMPT, to wait for such a file.  A wait that ends without it fails its attempt, which may
#: be run again and pass, so it leaves a file of its own.
WAIT = """

def wait_for(name):
    deadline = time.monotonic() + 10
    while not pathlib.Path(__file__).with_name(name).exists():
        if time.monotonic() > deadline:
            pathlib.Path(__file__).with_name(f"missed-{name}").touch()
            assert False, name
        time.sleep(0.05)
"""


def test_failure_of_another_test_during_an_attempt_that_is_run_again_stays(pytester, run):
    project(
        pytester,
        ATTEMPT + WAIT + """

def test_1(subtests):
    first = attempt() == 1
    with subtests.test("one"):
        assert not first
    if first:
        wait_for("failed-test_a2.py-test_other")
""",
    )
    (pytester.path / "test_a2.py").write_text(
        ATTEMPT + WAIT + """

@pytest.mark.flaky(reruns=0)
def test_other():
    wait_for("failed-test_a.py-test_1")
    assert False
"""
    )

    result = run("-n", "2", plugins=[NoteTheEvents(pytester.path)])

    # The subtest of test_1 fails first, and while that attempt is still running, test_other fails for good on the other
    # worker.  Then test_1 passes on its rerun, which takes back the first failure of the wave but not the second one: the wave
    # has failed.
    assert not list(pytester.path.glob("missed-*"))
    assert result.outcomes[T1].count("rerun") == 1 and result.outcomes[T1].endswith("passed"), result.outcomes
    assert result.outcomes["test_a2.py::test_other"] == "failed"
    assert result.skip_reasons == {LATER: "wave 'b' is blocked: wave 'a' failed"}


def test_start_of_another_test_during_an_attempt_that_is_run_again_changes_nothing(pytester, run):
    project(
        pytester,
        ATTEMPT + WAIT + """

pytestmark = pytest.mark.wave_group(by="function")


def test_1(subtests):
    first = attempt() == 1
    with subtests.test("one"):
        assert not first
    if first:
        wait_for("started-test_a.py-test_4")
        wait_for("started-test_a2.py-test_1")


def test_2():
    wait_for("failed-test_a.py-test_1")


def test_3():
    pass


def test_4():
    pass
""",
    )
    pytester.makepyfile(test_a2="def test_1():\n    pass\n")

    result = run("-n", "2", plugins=[NoteTheEvents(pytester.path)])

    # The subtest of test_1 fails.  While that attempt is still running, the other worker, which test_2 has held until then,
    # starts test_4 of the same file and a test of another file with the name test_1 (test_3 is the next test of the first
    # worker).  Then test_1 passes on its rerun, which takes its failure back all the same.
    assert not list(pytester.path.glob("missed-*"))
    assert result.outcomes[T1].count("rerun") == 1 and result.outcomes[T1].endswith("passed"), result.outcomes
    assert result.outcomes[LATER] == "passed"
    assert result.skip_reasons == {}


@pytest.mark.parametrize("third_fails", [False, True], ids=["and nothing else fails", "and another test fails for good"])
def test_attempts_of_two_tests_that_are_run_again_at_the_same_time(pytester, run, third_fails):
    project(
        pytester,
        ATTEMPT + WAIT + f"""

def test_1(subtests):
    first = attempt() == 1
    with subtests.test("one"):
        assert not first
    if first:
        wait_for("failed-test_a2.py-test_2")


@pytest.mark.flaky(reruns=0)
def test_3():
    assert not {third_fails}


def test_4():
    pass
""",
    )
    (pytester.path / "test_a2.py").write_text(
        ATTEMPT + WAIT + """

def test_2(subtests):
    first = attempt() == 1
    if first:
        wait_for("failed-test_a.py-test_1")
    with subtests.test("two"):
        assert not first
    if first:
        wait_for("started-test_a.py-test_4")
"""
    )

    result = run("-n", "2", plugins=[NoteTheEvents(pytester.path)])

    # The subtest of test_1 fails, then that of test_2 on the other worker, and then test_1 passes on its rerun.  Before the
    # attempt of test_2 ends, test_3 runs, and then test_2 passes on its rerun as well.  Each rerun takes back the failure
    # of its own test, so only a failure of test_3 counts.
    assert not list(pytester.path.glob("missed-*"))
    for test in (T1, "test_a2.py::test_2"):
        assert result.outcomes[test].count("rerun") == 1 and result.outcomes[test].endswith("passed"), result.outcomes
    assert result.outcomes["test_a.py::test_3"] == ("failed" if third_fails else "passed")
    assert result.skip_reasons == ({LATER: "wave 'b' is blocked: wave 'a' failed"} if third_fails else {})
