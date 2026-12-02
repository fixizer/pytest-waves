"""The parallel run with pytest-xdist (architecture section 6, "Tests for parallel runs only").

These tests have no sequential counterpart.  They pass ``-n`` themselves.
Section 7 of the architecture says which stage each of them comes with.
"""
from __future__ import annotations

import pytest


def test_plan_asked_for_with_workers_is_printed_and_no_worker_is_started(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = install web
        waves_default = web
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest


            def test_a1():
                assert False


            @pytest.mark.wave("install")
            def test_a2():
                pass
        """
    )

    result = run("--waves-plan", "-n", "2")

    # The plan is that of the sequential run: the process that was asked for it collects the tests itself.
    assert result.ret == pytest.ExitCode.OK
    assert result.plan == {
        "install": [("test_a.py", ["test_a.py::test_a2"])],
        "web": [("test_a.py", ["test_a.py::test_a1"])],
    }
    assert result.workers == []
    assert result.order == []


@pytest.mark.parametrize(
    "ini, error",
    [
        pytest.param(
            "[pytest]\nwaves = install web\nwaves_default = web\n",
            "ERROR: test_a.py::test_a1: wave 'instal' is not declared in the waves setting",
            id="undeclared wave",
        ),
        # Without a declaration, pytest-waves does not distribute the tests.  The marker is still an error.
        pytest.param(
            "[pytest]\n",
            "ERROR: test_a.py::test_a1: wave 'instal' is not declared in the waves setting",
            id="marker without any setting",
        ),
        pytest.param(
            "[pytest]\nwaves = install web install\nwaves_default = web\n",
            "ERROR: waves: wave 'install' is declared more than once",
            id="wave declared twice",
        ),
    ],
)
def test_configuration_error_is_told_once(pytester, run, ini, error):
    pytester.makeini(ini)
    source = """
        import pytest


        @pytest.mark.wave("instal")
        def test_{name}1():
            pass


        def test_{name}2():
            pass
    """
    pytester.makepyfile(test_a=source.format(name="a"), test_b=source.format(name="b"))

    result = run("-n", "3")

    # Every worker collects the tests and finds the error.  pytest ends the run with it as
    # it does in a sequential run: once, with its exit code, and without running a test.
    assert result.workers == ["gw0", "gw1", "gw2"]
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert result.errors == [error]
    assert result.order == []
    # Nothing else is reported about the error: no worker exits with it, and none is taken for crashed.
    output = result.stdout.str() + result.stderr.str()
    assert output.count(error.removeprefix("ERROR: ")) == 1
    assert "INTERNALERROR" not in output and "crashed" not in output


#: Three waves.  Wave a has two groups of one test each.  Wave b has a group of two tests and a
#: named group spread over two modules.  The last test to finish in waves a and b sleeps, so
#: that a test of the next wave that started too early would start before it ends.  A test's
#: name begins with its wave.
WAVES = {
    "test_1": """
        import time

        import pytest


        @pytest.mark.wave("a")
        def test_a1():
            pass


        @pytest.mark.wave("b")
        def test_b1():
            pass


        @pytest.mark.wave("b")
        def test_b2():
            time.sleep(0.5)


        @pytest.mark.wave("c")
        def test_c1():
            pass
    """,
    "test_2": """
        import time

        import pytest


        @pytest.mark.wave("a")
        def test_a2():
            time.sleep(0.5)


        @pytest.mark.wave("b")
        @pytest.mark.wave_group("shared")
        def test_b3():
            pass


        @pytest.mark.wave("c")
        def test_c2():
            pass
    """,
    "test_3": """
        import pytest


        @pytest.mark.wave("b")
        @pytest.mark.wave_group("shared")
        def test_b4():
            pass


        @pytest.mark.wave("c")
        def test_c3():
            pass
    """,
}
#: The groups of WAVES in collection order, each with its tests in pytest's order.
GROUPS = [
    ["test_1.py::test_a1"],
    ["test_2.py::test_a2"],
    ["test_1.py::test_b1", "test_1.py::test_b2"],
    ["test_2.py::test_b3", "test_3.py::test_b4"],
    ["test_1.py::test_c1"],
    ["test_2.py::test_c2"],
    ["test_3.py::test_c3"],
]


@pytest.mark.parametrize("dist", ["load", "each"])
def test_wave_starts_when_the_earlier_wave_has_finished_and_a_group_runs_on_one_worker(pytester, run, dist):
    pytester.makeini("[pytest]\nwaves = a b c\n")
    pytester.makepyfile(**WAVES)

    # pytest-waves distributes the tests, whatever distribution pytest-xdist is asked for.
    result = run("-n", "2", "--dist", dist)

    assert result.ret == pytest.ExitCode.OK
    tests = [nodeid for group in GROUPS for nodeid in group]
    assert result.outcomes == dict.fromkeys(tests, "passed")
    # No test of a wave starts before every test of the wave before it has ended, teardown included.
    times = result.times
    for earlier, later in ["ab", "bc"]:
        ended = max(stop for nodeid, (start, stop) in times.items() if f"::test_{earlier}" in nodeid)
        started = min(start for nodeid, (start, stop) in times.items() if f"::test_{later}" in nodeid)
        assert ended <= started, (earlier, later)
    # Each group runs on one worker, its tests in pytest's order and one right after the other.
    assert all(result.ran_together(*group) for group in GROUPS)
    # The two groups of wave a go to different workers.
    assert sorted(order[0] for order in result.worker_orders) == ["test_1.py::test_a1", "test_2.py::test_a2"]
    # pytest-xdist reports the workers and the collected tests as it does with its own schedulers.
    result.stdout.fnmatch_lines(["2 workers [[]9 items[]]"])


def test_one_worker_runs_the_tests_in_the_order_of_a_sequential_run(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b c\n")
    pytester.makepyfile(**WAVES)

    result = run("-n", "1")

    # The worker takes the groups of each wave in collection order.
    assert result.ret == pytest.ExitCode.OK
    assert result.order == [nodeid for group in GROUPS for nodeid in group] == run().order


@pytest.mark.parametrize(
    "waves",
    [
        pytest.param("a b", id="next wave"),
        pytest.param("a b c", id="wave without tests in between"),
    ],
)
def test_parked_test_runs_when_its_wave_starts_and_its_wait_does_not_count(pytester, run, waves):
    pytester.makeini(f"[pytest]\nwaves = {waves}\n")
    last = waves.split()[-1]
    pytester.makepyfile(
        test_1="""
            import time

            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_slow1():
                pass


            def test_slow2():
                time.sleep(1)
        """,
        test_2=f"""
            import pathlib

            import pytest


            @pytest.fixture(scope="module")
            def module_resource():
                log = pathlib.Path(__file__).with_name("module_resource")
                with log.open("a") as file:
                    file.write("set up\\n")
                yield
                with log.open("a") as file:
                    file.write("torn down\\n")


            @pytest.mark.wave("a")
            def test_quick(module_resource):
                pass


            @pytest.mark.wave("{last}")
            def test_after(module_resource):
                pass
        """,
    )
    slow2, quick, after = "test_1.py::test_slow2", "test_2.py::test_quick", "test_2.py::test_after"

    result = run("-n", "2")

    assert result.ret == pytest.ExitCode.OK
    assert set(result.outcomes.values()) == {"passed"}
    # One worker runs both tests of test_1.py.  The other one runs test_quick and then has no
    # group of wave a left to take.  It takes test_after as its next item and waits with it.
    assert result.ran_together(quick, after)
    # test_after counts as the test after test_quick: their module's fixture stays set up in between.
    assert (pytester.path / "module_resource").read_text().splitlines() == ["set up", "torn down"]
    # test_after starts only when the last test of wave a has ended.
    times = result.times
    assert times[after][0] >= times[slow2][1]
    # It waited for about a second, and that time is not part of its duration.
    waited = times[after][0] - times[quick][1]
    assert waited > 0.5
    assert result.durations[after] < waited


def test_surplus_workers_finish_first(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\n")
    # When its session ends, a worker leaves a note.
    pytester.makeconftest(
        """
        import pathlib


        def pytest_sessionfinish(session):
            workerinput = getattr(session.config, "workerinput", None)
            if workerinput is not None:
                pathlib.Path(__file__).with_name("ended-" + workerinput["workerid"]).touch()
        """
    )
    # Two groups for four workers.  The only test of wave a waits until two other workers have ended.
    pytester.makepyfile(
        test_a="""
            import pathlib
            import time

            import pytest


            @pytest.mark.wave("a")
            def test_a():
                notes = pathlib.Path(__file__).parent
                deadline = time.monotonic() + 10
                while len(list(notes.glob("ended-*"))) < 2:
                    assert time.monotonic() < deadline, "the workers without a group have not ended"
                    time.sleep(0.05)
        """,
        test_b="""
            import pytest


            @pytest.mark.wave("b")
            def test_b():
                pass
        """,
    )

    result = run("-n", "4")

    # Two workers end without a test.  The third waits with the test of wave b while the
    # fourth runs the test of wave a.  Every worker ends with no item left over.
    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes == {"test_a.py::test_a": "passed", "test_b.py::test_b": "passed"}
    assert len(result.workers) == 4
    assert result.worker_orders == [["test_a.py::test_a"], ["test_b.py::test_b"]]


@pytest.mark.parametrize(
    "change, difference",
    [
        pytest.param("del items[-1]", "-test_a.py::test_3", id="a test missing"),
        pytest.param("items.reverse()", "+test_a.py::test_3", id="another order"),
    ],
)
def test_workers_that_collect_different_tests_end_the_run(pytester, run, change, difference):
    pytester.makeini("[pytest]\nwaves = main\nwaves_default = main\n")
    pytester.makepyfile(test_a="def test_1(): pass\ndef test_2(): pass\ndef test_3(): pass\n")
    # The second worker collects differently, and it takes a second longer.  Had the first
    # worker received tests before the second one's list arrived, it would run them meanwhile.
    pytester.makeconftest(
        f"""
        import time


        def pytest_collection_modifyitems(config, items):
            if getattr(config, "workerinput", {{}}).get("workerid") == "gw1":
                time.sleep(1)
                {change}
        """
    )

    result = run("-n", "2")

    # The run ends before any test runs, with one error that shows the difference.
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert result.order == []
    assert len(result.errors) == 1
    assert "different tests" in result.errors[0]
    assert "gw0" in result.errors[0] and "gw1" in result.errors[0]
    # The worker that sent its tests first is compared with the other one.
    first = "gw0" if result.errors[0].index("gw0") < result.errors[0].index("gw1") else "gw1"
    shown = difference if first == "gw0" else difference.translate(str.maketrans("+-", "-+"))
    assert shown in result.stderr.lines
    assert "INTERNALERROR" not in result.stdout.str() + result.stderr.str()


def test_run_that_is_left_alone_keeps_the_distribution_of_pytest_xdist(pytester, run):
    pytester.makeini("[pytest]")
    pytester.makepyfile(test_a="def test_1(): pass\ndef test_2(): pass\n", test_b="def test_3(): pass\n")
    tests = ["test_a.py::test_1", "test_a.py::test_2", "test_b.py::test_3"]

    # With --dist each, pytest-xdist runs every test on every worker.
    result = run("-n", "2", "--dist", "each")

    assert result.ret == pytest.ExitCode.OK
    assert result.worker_orders == [tests, tests]
    assert run("-n", "2", "--dist", "each", "-p", "no:waves").worker_orders == result.worker_orders
