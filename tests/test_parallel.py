"""The parallel run with pytest-xdist (architecture section 6, "Tests for parallel runs only").

These tests have no sequential counterpart.  They pass ``-n`` themselves.
Section 7 of the architecture says which stage each of them comes with.
"""
from __future__ import annotations

import json
import os
import signal
import time

import pytest

from pytest_waves.channel import Channel


@pytest.mark.parametrize(
    "distribution",
    [
        ["-n", "2"],
        *(["-n", "2", "--dist", dist] for dist in ["each", "loadscope", "loadfile", "loadgroup", "worksteal"]),
        # Distribution can be asked for without -n as well.
        ["--dist", "load", "--tx", "2*popen"],
        ["--dist", "loadfile", "--tx", "2*popen"],
    ],
    ids=" ".join,
)
def test_plan_asked_for_with_workers_is_printed_and_no_worker_is_started(pytester, run, distribution):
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

    result = run("--waves-plan", *distribution)

    # The plan is that of the sequential run, however the distribution of the tests is asked for: the
    # process that was asked for the plan collects the tests itself.
    assert result.plan == {
        "install": [("test_a.py", ["test_a.py::test_a2"])],
        "web": [("test_a.py", ["test_a.py::test_a1"])],
    }
    assert result.workers == []
    assert result.order == []
    assert result.ret == pytest.ExitCode.OK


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


@pytest.mark.parametrize(
    "stop, failing",
    [
        pytest.param(["-x"], 1, id="-x"),
        pytest.param(["--maxfail=1"], 1, id="--maxfail=1"),
        pytest.param(["--maxfail=2"], 2, id="--maxfail=2"),
        pytest.param([], 1, id="no stop option"),
    ],
)
def test_collection_errors_that_reach_the_limit_end_the_run_and_no_configuration_error_is_told(
    pytester, run, stop, failing
):
    pytester.makeini("[pytest]\nwaves = install web\n")
    # The module with the undeclared wave is collected before those that fail to import, so every
    # worker has its test when the collection errors come and finds the configuration error.  Collected
    # after them, the module would not be collected under -x, and no worker would find the error.
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("instal")
            def test_a1():
                pass
        """,
        **{f"test_{letter}": "import a_module_that_is_not_installed\n" for letter in "bc"[:failing]},
    )

    result = run("-n", "2", *stop)

    if not stop:
        # The control: the workers do find the configuration error, and without a stop option it ends
        # the run in place of the stop for collection errors, as in a sequential run.
        assert result.ret == pytest.ExitCode.USAGE_ERROR
        assert result.errors == ["ERROR: test_a.py::test_a1: wave 'instal' is not declared in the waves setting"]
        assert result.order == []
        return
    # When collection errors reach the limit of -x or --maxfail, pytest-xdist ends the run and no
    # configuration error is reported, where a sequential run ends with the configuration error (open
    # item 11).  pytest-xdist has begun to stop the run before it calls the hook in which the controller
    # reads the error from the channel.  A worker that ended with the error itself, besides writing it,
    # would have the controller of pytest-xdist 3.9.0 report it even then, with exit code 4.
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert result.errors == []
    assert result.order == []
    assert f"xdist.dsession.Interrupted: stopping after {failing} failures" in result.stdout.str()


#: A module whose group allows no partial selection (stage 8), with a test that only the worker WORKER_ID has.
ONE_WORKERS_TEST = """
    import os

    import pytest

    pytestmark = pytest.mark.wave_group(by="module", no_partial_selection=True)


    def test_a():
        pass


    def test_b():
        pass


    if os.environ.get("PYTEST_XDIST_WORKER") == "WORKER_ID":

        def test_only_here():
            pass
"""


@pytest.mark.parametrize("worker", ["gw0", "gw1"])
def test_partial_selection_is_told_once_also_when_one_worker_alone_finds_it(pytester, run, worker):
    pytester.makeini("[pytest]\nwaves = main\nwaves_default = main\n")
    pytester.makepyfile(test_m=ONE_WORKERS_TEST.replace("WORKER_ID", worker))

    # -k leaves out the test that only one worker has, so both select the same tests, and only that worker
    # finds its group selected in part.  Whichever worker that is, the run ends with its error, once.
    result = run("-n", "2", "-k", "not test_only_here")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert result.errors == [
        "ERROR: group 'test_m.py' of wave 'main' allows no partial selection (no_partial_selection=True), "
        "but the run leaves out test_m.py::test_only_here: select the whole group, as with: pytest test_m.py"
    ]
    assert result.order == []
    # A partial selection that every worker finds is told once as well.
    result = run("-n", "2", "test_m.py::test_a")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert len(result.errors) == 1 and "test_m.py::test_b" in result.errors[0], result.errors


#: Three waves.  Wave a has two groups of one test each.  Wave b has a group of two tests and a
#: named group spread over two modules, which begins between those two.  The last test to finish
#: in waves a and b sleeps, so that a test of the next wave that started too early would start
#: before it ends.  A test's name begins with its wave.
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
        @pytest.mark.wave_group("shared")
        def test_b3():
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
    ["test_1.py::test_b3", "test_3.py::test_b4"],
    ["test_1.py::test_c1"],
    ["test_2.py::test_c2"],
    ["test_3.py::test_c3"],
]


@pytest.mark.parametrize("dist", ["load", "each", "loadscope", "loadfile", "loadgroup", "worksteal"])
def test_wave_starts_when_the_earlier_wave_has_finished_and_a_group_runs_on_one_worker(pytester, run, dist):
    pytester.makeini("[pytest]\nwaves = a b c\n")
    pytester.makepyfile(**WAVES)

    # pytest-waves distributes the tests, whatever distribution pytest-xdist is asked for.  (With -n, pytest-xdist
    # takes the only other one, "no", for "load".)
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


class NoteTheEventsOfTheWorkers:
    """A plugin of the controller: it leaves a file when it hears of a worker's test list or of its going down.

    ``list-of-<id of the worker>`` holds the test list; ``down-<id of the worker>`` is empty.  A worker can wait for
    such a file before it goes on, or before it goes down itself: then the controller handles the events of the
    workers in a fixed order, whatever the timing.
    """

    def __init__(self, directory):
        self._directory = directory

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node, ids):
        self._directory.joinpath("list-of-" + node.workerinput["workerid"]).write_text("\n".join(ids))

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node):
        self._directory.joinpath("down-" + node.workerinput["workerid"]).touch()


def test_one_worker_runs_the_tests_in_the_order_of_a_sequential_run(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b c\n")
    pytester.makepyfile(**WAVES)

    result = run("-n", "1", plugins=[NoteTheEventsOfTheWorkers(pytester.path)])

    # The worker takes the groups of each wave in collection order.
    assert result.ret == pytest.ExitCode.OK
    assert result.order == [nodeid for group in GROUPS for nodeid in group] == run().order
    # The test list that the worker sent has this order as well: a worker puts its tests in order before pytest-xdist
    # sends the list.  The run does not show that: from a list in collection order, the scheduler would hand out the
    # tests in the same order.
    assert (pytester.path / "list-of-gw0").read_text().splitlines() == result.order


def test_xdist_group_marker_makes_no_group(pytester, run):
    pytester.makeini("[pytest]\nwaves = main\nwaves_default = main\n")
    source = """
        import pytest


        @pytest.mark.xdist_group(name="shared")
        def test_1():
            pass


        def test_2():
            pass
    """
    # pytest-xdist takes the name of the group as a keyword or as an argument.
    pytester.makepyfile(test_a=source, test_b=source.replace("name=", ""))
    modules = {module: [f"{module}::test_1", f"{module}::test_2"] for module in ["test_a.py", "test_b.py"]}

    sequential = run()
    # The distribution that the marker is for: pytest-xdist itself would run the tests that have it on one worker.
    parallel = run("-n", "2", "--dist", "loadgroup")

    # No test has a wave_group marker, so the tests are grouped by module.  A group of the name in the marker would
    # divide both modules and join their first tests.  With --dist loadgroup and a pytest before 9.2, pytest-xdist
    # 3.8.0 adds "@shared" to the node ids of the tests that have the marker (open item 9).
    assert sequential.ret == parallel.ret == pytest.ExitCode.OK
    for result in (sequential, parallel):
        assert {nodeid.partition("@")[0]: waves["group"] for (nodeid, _), waves in result.attributes.items()} == {
            nodeid: {"kind": "module", "key": module} for module, tests in modules.items() for nodeid in tests
        }
    # In the parallel run, each worker runs the tests of one module.
    orders = [[nodeid.partition("@")[0] for nodeid in order] for order in parallel.worker_orders]
    assert orders == list(modules.values())


def parking(pytester: pytest.Pytester, waves: str, slow2: str = "pass") -> None:
    """Wave a has two groups: test_slow1 and test_slow2, and test_quick.  test_after is in the last of ``waves``.

    test_slow2 sleeps for a second and then runs ``slow2``.  test_quick and
    test_after share a fixture of their module, which notes in a file when it
    is set up and when it is torn down.
    """
    pytester.makeini(f"[pytest]\nwaves = {waves}\n")
    last = waves.split()[-1]
    pytester.makepyfile(
        test_1=f"""
            import time

            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_slow1():
                pass


            def test_slow2():
                time.sleep(1)
                {slow2}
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


SLOW1, SLOW2 = "test_1.py::test_slow1", "test_1.py::test_slow2"
QUICK, AFTER = "test_2.py::test_quick", "test_2.py::test_after"
#: The wave of test_after: the next wave, or the one after a wave without tests.
PARKED_ON = pytest.mark.parametrize(
    "waves",
    [
        pytest.param("a b", id="next wave"),
        pytest.param("a b c", id="wave without tests in between"),
    ],
)


@PARKED_ON
def test_parked_test_runs_when_its_wave_starts_and_its_wait_does_not_count(pytester, run, waves):
    parking(pytester, waves)

    result = run("-n", "2")

    assert result.ret == pytest.ExitCode.OK
    assert set(result.outcomes.values()) == {"passed"}
    # One worker runs both tests of test_1.py.  The other one runs test_quick and then has no
    # group of wave a left to take.  It takes test_after as its next item and waits with it.
    assert result.ran_together(QUICK, AFTER)
    # test_after counts as the test after test_quick: their module's fixture stays set up in between.
    assert (pytester.path / "module_resource").read_text().splitlines() == ["set up", "torn down"]
    # test_after starts only when the last test of wave a has ended.
    times = result.times
    assert times[AFTER][0] >= times[SLOW2][1]
    # It waited for about a second, and that time is not part of its duration.
    waited = times[AFTER][0] - times[QUICK][1]
    assert waited > 0.5
    assert result.durations[AFTER] < waited


@PARKED_ON
def test_parked_test_is_skipped_when_its_wave_is_blocked(pytester, run, waves):
    parking(pytester, waves, slow2="assert False")

    result = run("-n", "2")

    # The worker that ran test_quick waits with test_after, as above, while the other one runs
    # test_slow2.  That test fails, so the wave of test_after is blocked, even past a wave without tests.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {SLOW1: "passed", SLOW2: "failed", QUICK: "passed", AFTER: "skipped"}
    last = waves.split()[-1]
    assert result.skip_reasons == {AFTER: f"wave {last!r} is blocked: wave 'a' failed"}
    assert result.ran_together(QUICK, AFTER)
    # The verdict comes when the failed test has ended, teardown included, and not before.
    times = result.times
    assert times[AFTER][0] >= times[SLOW2][1]
    # Skipped, test_after still counts as the test after test_quick: their module's fixture stays set up in between.
    assert (pytester.path / "module_resource").read_text().splitlines() == ["set up", "torn down"]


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
    "different, change, difference",
    [
        pytest.param("gw1", "del items[-1]", [" a", " b", "-c"], id="a test missing"),
        # Every list is compared with the first one: that of the second worker and that of the last one.
        pytest.param("gw1", "items.insert(0, items.pop())", ["+c", " a", " b", "-c"], id="another order"),
        pytest.param("gw2", "items.insert(0, items.pop())", ["+c", " a", " b", "-c"], id="another order in the last worker alone"),
    ],
)
def test_workers_that_collect_different_tests_end_the_run(pytester, run, different, change, difference):
    pytester.makeini("[pytest]\nwaves = main\nwaves_default = main\n")
    pytester.makepyfile(test_a="def test_1(): pass\n", test_b="def test_1(): pass\n", test_c="def test_1(): pass\n")
    # One worker collects differently: it lacks the test of test_c.py or has it in another place.  The test lists
    # arrive in the order of the workers, since each worker waits until the controller has those of the workers before
    # it.  The worker that collects differently takes a second longer.  Had the tests been handed out before its list
    # arrived, the others would run theirs meanwhile: there is a group for each worker.
    pytester.makeconftest(
        f"""
        import pathlib
        import time


        def pytest_collection_modifyitems(config, items):
            worker = config.workerinput["workerid"]
            deadline = time.monotonic() + 10
            while len(list(pathlib.Path(__file__).parent.glob("list-of-*"))) < int(worker.removeprefix("gw")):
                assert time.monotonic() < deadline, "the lists of the workers before this one have not arrived"
                time.sleep(0.05)
            if worker == "{different}":
                {change}
                time.sleep(1)
        """
    )

    result = run("-n", "3", plugins=[NoteTheEventsOfTheWorkers(pytester.path)])

    # The run ends before any test runs, with one error that shows how the list of that worker differs from the first
    # one, that of gw0.
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert result.order == []
    assert len(result.errors) == 1
    assert "different tests" in result.errors[0]
    assert "gw0" in result.errors[0] and different in result.errors[0]
    # The lines at the top of the difference, "---" and "+++", give the list of each worker a sign: here "-" to that of gw0.
    lines = result.stderr.lines
    assert lines.index("--- gw0") + 1 == lines.index(f"+++ {different}")
    tests = [line for line in lines if line.endswith(".py::test_1")]
    assert tests == [f"{line[0]}test_{line[1]}.py::test_1" for line in difference]
    assert "INTERNALERROR" not in result.stdout.str() + result.stderr.str()


def test_module_that_only_one_worker_fails_to_import_ends_the_run_with_the_difference(pytester, run):
    pytester.makeini("[pytest]\nwaves = setup deploy\n")
    pytester.makepyfile(
        test_maybe="""
            import os

            import pytest

            pytestmark = pytest.mark.wave("setup")

            if os.environ.get("PYTEST_XDIST_WORKER") == "gw1":
                import module_that_does_not_exist


            def test_maybe():
                pass
        """,
        test_deploy="""
            import pytest

            pytestmark = pytest.mark.wave("deploy")


            def test_deploy():
                pass
        """,
    )

    result = run("-n", "2")

    # The scheduler compares each worker's test list as pytest-xdist gives it to the scheduler, before pytest-xdist
    # calls schedule, where pytest-waves stops a run for its collection errors (open item 18).  The error that shows
    # the difference ends the run, and the collection error is reported as well.
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert len(result.errors) == 1
    assert "different tests" in result.errors[0]
    assert result.collection_errors == ["test_maybe.py"]
    assert result.order == []


@pytest.mark.parametrize("option", [[], ["--continue-on-collection-errors"]], ids=["without the option", "with it"])
def test_collection_errors_are_counted_as_pytest_xdist_counts_them(pytester, run, option):
    pytester.makeini("[pytest]\nwaves = setup deploy\n")
    pytester.makepyfile(
        test_broken="""
            import pytest

            pytestmark = pytest.mark.wave("setup")

            name_that_is_not_defined
        """,
        test_deploy="""
            import pytest

            pytestmark = pytest.mark.wave("deploy")


            def test_deploy():
                pass
        """,
    )
    # The second worker collects two seconds later, so the report of its error reaches the controller only
    # after the first worker has sent its test list.  With the option, a worker that stopped the run by itself
    # would have gone down by then.
    pytester.makeconftest(
        """
        import time


        def pytest_collection(session):
            if getattr(session.config, "workerinput", {}).get("workerid") == "gw1":
                time.sleep(2)
        """
    )

    plain = run("-n", "2", "-p", "no:waves", *option)
    result = run("-n", "2", *option)

    # pytest-xdist reports an error once only when the reports of the workers are the same string, as for an
    # ImportError.  Each worker reports this NameError, and pytest-waves stops the run once every worker has
    # sent its test list, so it gives the errors as pytest-xdist gives them.
    assert plain.collection_errors == ["test_broken.py", "test_broken.py"]
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert result.collection_errors == plain.collection_errors
    result.stdout.fnmatch_lines(["*Interrupted: 2 errors during collection*"])
    assert result.order == []


class NoteTheVerdictsAtEachSend:
    """A plugin of the controller: it notes which waves have a verdict in the channel each time that a worker is sent tests."""

    def __init__(self, monkeypatch):
        self.verdicts = []
        self.at_each_send = []
        write_verdict = Channel.write_verdict

        def note(channel, wave, blocked_by):
            write_verdict(channel, wave, blocked_by)
            self.verdicts.append(wave)

        monkeypatch.setattr(Channel, "write_verdict", note)

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node):
        send_runtest_some = node.send_runtest_some

        def note(indices):
            self.at_each_send.append([*self.verdicts])
            send_runtest_some(indices)

        node.send_runtest_some = note


def test_first_wave_has_its_verdict_before_any_worker_is_sent_a_test(pytester, run, monkeypatch):
    pytester.makeini("[pytest]\nwaves = a\nwaves_default = a\n")
    pytester.makepyfile(test_1="def test_1(): pass\n", test_2="def test_2(): pass\n")
    noted = NoteTheVerdictsAtEachSend(monkeypatch)

    result = run("-n", "2", plugins=[noted])

    # A worker looks for the verdict of a test's wave once the test has come and it knows of what comes next, and it does not
    # wait for one.  So a verdict written after the first tests are sent would mostly be there in time, and sometimes not.
    assert result.outcomes == {"test_1.py::test_1": "passed", "test_2.py::test_2": "passed"}
    assert noted.at_each_send == [[0], [0]]


def test_run_in_which_no_test_is_selected_ends_as_pytest_ends_it(pytester, run):
    pytester.makeini("[pytest]\nwaves =\n    a\n    b\nwaves_default = a\n")
    pytester.makepyfile("def test_1(): pass\n")

    # Every wave finishes as soon as it gets its verdict, and after the last one there is none to give.
    result = run("-n", "2", "-k", "nothing")

    assert result.ret == pytest.ExitCode.NO_TESTS_COLLECTED
    assert "INTERNALERROR" not in result.stdout.str() + result.stderr.str()


@pytest.fixture
def verdict_for_b_lost(monkeypatch):
    """A malfunction: the verdict for wave b, the second wave, never reaches the channel.

    By itself a run that is not being stopped never misses one: it takes a test
    or a plugin that interferes, such as a test that empties the temporary
    directory (open item 28).  Only the controller, which runs in this process,
    is changed.  The workers are as they always are.
    """
    write_verdict = Channel.write_verdict

    def write_all_but_that_of_b(channel, wave, blocked_by):
        if wave != 1:
            write_verdict(channel, wave, blocked_by)

    monkeypatch.setattr(Channel, "write_verdict", write_all_but_that_of_b)


def test_test_that_has_a_next_item_but_no_verdict_is_an_error(pytester, run, verdict_for_b_lost):
    pytester.makeini("[pytest]\nwaves = a b\n")
    # Each test that runs leaves a note.
    pytester.makeconftest(
        """
        import pathlib

        import pytest


        @pytest.fixture(autouse=True)
        def note(request):
            pathlib.Path(__file__).with_name("ran-" + request.node.name).touch()
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("a")
            def test_a():
                pass
        """,
        test_b="""
            import pytest

            pytestmark = pytest.mark.wave("b")


            def test_b1():
                pass


            def test_b2():
                pass


            def test_b3():
                pass
        """,
    )

    result = run("-n", "1")

    # The worker runs a test only once it has received the item after it.  test_b1 and test_b2
    # had their next items, so each is reported as an error, and neither runs.  test_b3 was
    # released by the shutdown command, as the waiting tests of the other workers are when -x
    # stops the run: it is neither run nor reported.  But nothing stops this run, so its worker gets
    # an error.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.collection_errors == ["gw0"]
    assert result.outcomes == {"test_a.py::test_a": "passed", "test_b.py::test_b1": "error", "test_b.py::test_b2": "error"}
    assert [note.name for note in pytester.path.glob("ran-*")] == ["ran-test_a"]
    result.stdout.fnmatch_lines(["ERROR test_b.py::test_b1 - *wave 'b' has no verdict*"])
    # The reports of the errors carry the wave and the group of their tests, and no skip (open item 19).
    in_b = {"wave": "b", "group": {"kind": "module", "key": "test_b.py"}, "skip": None}
    for nodeid in ("test_b.py::test_b1", "test_b.py::test_b2"):
        assert result.attributes[(nodeid, "setup")] == in_b
        assert result.attributes[(nodeid, "teardown")] == in_b


def test_worker_that_leaves_out_a_test_whose_wave_has_a_verdict_is_an_error(pytester, run, verdict_for_b_lost):
    pytester.makeini("[pytest]\nwaves = a b\n")
    # As pytest-cov does, which writes no report if tests have failed and --no-cov-on-fail is given.
    pytester.makeconftest(
        """
        import pytest


        @pytest.hookimpl(wrapper=True)
        def pytest_runtestloop(session):
            result = yield
            if not hasattr(session.config, "workerinput"):
                print("the loop gives", result, "and has failed:", session.testsfailed)
            return result
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("a")
            def test_a():
                pass
        """,
        test_b="""
            import enum

            import pytest


            class Wave(enum.StrEnum):
                B = "b"


            @pytest.mark.wave(Wave.B)  # execnet cannot send a member of an enum
            def test_b():
                assert False
        """,
    )

    result = run("-n", "1")

    # The worker finds no verdict for its last test and takes the run for one that is being stopped.  Nothing has stopped it, so it
    # does not pass as if test_b, which fails, were not there.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_a": "passed"}
    assert result.collection_errors == ["gw0"]
    result.stdout.fnmatch_lines(
        [
            "*the loop gives True and has failed: 1",
            "worker gw0 did not run test_b.py::test_b: it did not find the verdict for wave 'b' in *pytest-waves-*",
        ]
    )


@pytest.mark.parametrize("options, first", [("tryfirst=True", "pass"), ("wrapper=True", "yield")], ids=["first", "a wrapper"])
def test_worker_that_leaves_out_a_test_where_a_conftest_gives_the_scheduler_is_an_error(pytester, run, options, first):
    pytester.makeini("[pytest]\nwaves = a b\n")
    # pytest-xdist takes the scheduler of the first hook that gives one, so pytest-waves is not asked.  A wrapper puts its own in the
    # place of that of pytest-waves.
    pytester.makeconftest(
        f"""
        import pytest
        from xdist.scheduler import LoadScheduling


        @pytest.hookimpl({options})
        def pytest_xdist_make_scheduler(config, log):
            {first}
            return LoadScheduling(config, log)
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("a")
            def test_a():
                pass
        """,
        test_b="""
            import pytest


            @pytest.mark.wave("b")
            def test_b():
                assert False
        """,
    )

    result = run("-n", "2")

    # Nothing gives a verdict in this run, and each test is the last one of its worker, so none runs.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {}
    assert sorted(result.collection_errors) == ["gw0", "gw1"]
    result.stdout.fnmatch_lines_random(
        [
            "worker gw? did not run test_a.py::test_a: it did not find the verdict for wave 'a' in *pytest-waves-*",
            "worker gw? did not run test_b.py::test_b: it did not find the verdict for wave 'b' in *pytest-waves-*",
        ]
    )


def test_worker_that_leaves_out_a_test_is_an_error_also_where_another_one_crashes_and_nothing_reports_it(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\n")
    # pytest-xdist reports no failure for a worker that crashes with no test running, and with the scheduler of a conftest pytest-waves
    # does not know.
    pytester.makeconftest(
        """
        import os

        import pytest
        from xdist.scheduler import LoadScheduling


        @pytest.hookimpl(tryfirst=True)
        def pytest_xdist_make_scheduler(config, log):
            return LoadScheduling(config, log)


        @pytest.hookimpl(tryfirst=True)
        def pytest_sessionfinish(session):
            if getattr(session.config, "workerinput", {}).get("workerid") == "gw0":
                os._exit(1)
        """
    )
    test = """
        import pytest


        @pytest.mark.wave("{name}")
        def test_{name}():
            assert False
    """
    pytester.makepyfile(**{f"test_{name}": test.format(name=name) for name in "ab"})

    result = run("-n", "2")

    # Neither test has run.  That of gw0 is not named, since a worker that crashes gives no output.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {}
    assert result.collection_errors == ["gw1"]


@pytest.mark.parametrize("others", [0, 2], ids=["the last test of its wave", "two others follow"])
def test_test_of_a_worker_that_is_shut_down_alone_while_it_waits_is_an_error(pytester, run, others):
    pytester.makeini("[pytest]\nwaves = a b\n")
    # As a plugin could that ends a worker for which there is nothing to do.  test_a waits until that worker has ended.
    pytester.makeconftest(
        """
        import pathlib

        nodes = []


        def pytest_testnodeready(node):
            nodes.append(node)


        def pytest_runtest_logreport(report):
            if hasattr(report, "node") and report.nodeid == "test_a.py::test_a" and report.when == "setup":
                for node in nodes:
                    if node is not report.node:
                        node.shutdown()


        def pytest_testnodedown(node):
            pathlib.Path(__file__).with_name("down").touch()
        """
    )
    in_b = """
        import pytest


        @pytest.mark.wave("b")
        def test_b():
            pass
    """
    pytester.makepyfile(
        test_a="""
            import pathlib
            import time

            import pytest


            @pytest.mark.wave("a")
            def test_a():
                end = time.monotonic() + 10
                while not pathlib.Path(__file__).with_name("down").exists() and time.monotonic() < end:
                    time.sleep(0.01)
        """,
        **{f"test_b{number}": in_b for number in range(others + 1)},
    )

    result = run("-n", "2")

    # The run goes on without the test that waited in that worker, also if there is no other one in its wave.
    tests = {f"test_b{number}.py::test_b" for number in range(others + 1)}
    [left_out] = tests - set(result.outcomes)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == dict.fromkeys(["test_a.py::test_a", *(tests - {left_out})], "passed")
    assert len(result.collection_errors) == 1
    result.stdout.fnmatch_lines([f"worker gw? did not run {left_out}: it did not find the verdict for wave 'b' in *pytest-waves-*"])


def test_missing_verdict_is_named_where_a_fixture_has_replaced_pytest_fail(pytester, run, verdict_for_b_lost):
    pytester.makeini("[pytest]\nwaves = a b\n")
    # test_a sets the fixture up, and it is still there when test_b1 comes.
    pytester.makeconftest(
        """
        from unittest import mock

        import pytest


        @pytest.fixture(scope="session", autouse=True)
        def replaced():
            with mock.patch("pytest.fail"):
                yield
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("a")
            def test_a():
                pass
        """,
        test_b="""
            import pytest

            pytestmark = pytest.mark.wave("b")


            def test_b1():
                pass


            def test_b2():
                pass
        """,
    )

    result = run("-n", "1")

    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_a": "passed", "test_b.py::test_b1": "error"}
    result.stdout.fnmatch_lines(["ERROR *test_b.py::test_b1 - *wave 'b' has no verdict*"])


def test_missing_verdict_is_an_error_before_the_stop_of_the_group(pytester, run, verdict_for_b_lost):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("a")
            def test_a():
                pass
        """,
        test_b="""
            import pytest

            pytestmark = [pytest.mark.wave("b"), pytest.mark.wave_group(by="module", stop_on_failure=True)]


            def test_b1():
                pass


            def test_b2():
                pass


            def test_b3():
                pass
        """,
    )

    result = run("-n", "1")

    # The error of test_b1 stops its group, but test_b2 has no verdict either.  That is checked
    # first, so test_b2 is an error as well, not a test that the stop skips: the stop does not hide
    # a malfunction.
    assert result.outcomes == {"test_a.py::test_a": "passed", "test_b.py::test_b1": "error", "test_b.py::test_b2": "error"}


def test_test_released_without_a_verdict_is_left_out_before_other_runtest_hooks(pytester, run, verdict_for_b_lost):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makepyfile(
        **{
            "test_a": """
                import pytest


                @pytest.mark.wave("a")
                def test_a():
                    pass
            """,
            # A conftest file below the root directory is registered during collection, after
            # pytest-waves, and pytest calls its runtest hook first, unless pytest-waves asks to be
            # first.  This hook notes each test it sees.
            "sub/conftest": """
                import pathlib


                def pytest_runtest_protocol(item, nextitem):
                    pathlib.Path(__file__).with_name("seen-" + item.name).touch()
            """,
            "sub/test_b": """
                import pytest

                pytestmark = pytest.mark.wave("b")


                def test_b1():
                    pass


                def test_b2():
                    pass
            """,
        }
    )

    result = run("-n", "1")

    # test_b2, the last test, was released by the shutdown command without a verdict.  Another
    # runtest hook could run it in a way of its own, so it is left out before any other hook sees it.
    assert result.outcomes == {"test_a.py::test_a": "passed", "sub/test_b.py::test_b1": "error"}
    assert sorted(note.name for note in (pytester.path / "sub").glob("seen-*")) == ["seen-test_a", "seen-test_b1"]


def test_run_that_is_left_alone_keeps_the_distribution_of_pytest_xdist(pytester, run):
    pytester.makeini("[pytest]")
    pytester.makepyfile(test_a="def test_1(): pass\ndef test_2(): pass\n", test_b="def test_3(): pass\n")
    tests = ["test_a.py::test_1", "test_a.py::test_2", "test_b.py::test_3"]

    # With --dist each, pytest-xdist runs every test on every worker.
    result = run("-n", "2", "--dist", "each")

    assert result.ret == pytest.ExitCode.OK
    assert result.worker_orders == [tests, tests]
    assert run("-n", "2", "--dist", "each", "-p", "no:waves").worker_orders == result.worker_orders


def test_waiting_test_is_not_reported_when_exitfirst_stops_the_run(pytester, run):
    parking(pytester, "a b", slow2="assert False")

    result = run("-n", "2", "-x")

    # The worker that ran test_quick waits with test_after when test_slow2 fails and -x stops the
    # run.  The shutdown command releases test_after, and its wave has no verdict: it is neither
    # run nor reported, as in a sequential run.  pytest-xdist ends a run that pytest stopped as
    # interrupted.
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert result.outcomes == {SLOW1: "passed", SLOW2: "failed", QUICK: "passed"}
    assert result.collection_errors == []


#: A conftest file for a directory of later tests.  Its runtest hook is a wrapper, so pytest calls it before the implementation in
#: which pytest-waves looks for the verdict of the test's wave.  The hook waits, long enough for the controller to have written one,
#: if it was going to.  Without the wait, whether a verdict written at the same time is found would be a matter of chance.  It leaves
#: a file once it has waited.
WAIT_BEFORE_THE_VERDICT_IS_READ = """
    import pathlib
    import time

    import pytest


    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(item, nextitem):
        time.sleep(1)
        pathlib.Path(__file__).with_name("waited").touch()
        return (yield)
"""


def test_waiting_test_is_not_reported_when_its_wave_ends_after_exitfirst_stops_the_run(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makepyfile(
        **{
            "test_1": """
                import time

                import pytest


                @pytest.mark.wave("a")
                def test_slow():
                    time.sleep(1)
            """,
            "test_2": """
                import pytest


                @pytest.mark.wave("a")
                def test_fail():
                    assert False
            """,
            "later/conftest": WAIT_BEFORE_THE_VERDICT_IS_READ,
            "later/test_later": """
                import pathlib

                import pytest


                @pytest.mark.wave("b")
                def test_later():
                    pathlib.Path(__file__).with_name("ran").touch()
            """,
        }
    )

    result = run("-n", "2", "-x")

    # The worker that runs test_slow has test_later as its next item.  test_fail fails on the
    # other worker, and -x stops the run while test_slow is still running.  When test_slow ends,
    # every test of wave a has ended, but pytest-xdist has shut the workers down, so wave b gets
    # no verdict.  The shutdown command releases test_later without one: it is neither run nor
    # reported, as in a sequential run.
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert result.outcomes == {"test_1.py::test_slow": "passed", "test_2.py::test_fail": "failed"}
    assert result.collection_errors == []
    assert (pytester.path / "later" / "waited").exists()
    assert not (pytester.path / "later" / "ran").exists()
    times = result.times
    assert times["test_1.py::test_slow"][1] > times["test_2.py::test_fail"][1]


def test_waiting_test_is_not_reported_where_a_conftest_file_runs_each_test_itself(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makepyfile(
        **{
            "sub/conftest": """
                import pathlib

                import pytest
                from _pytest.runner import runtestprotocol


                @pytest.hookimpl(tryfirst=True)
                def pytest_runtest_protocol(item, nextitem):
                    item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
                    runtestprotocol(item, nextitem=nextitem)
                    item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
                    pathlib.Path(__file__).with_name("called").touch()
                    return True
            """,
            "sub/test_1": """
                import pytest


                @pytest.mark.wave("a")
                def test_1():
                    assert False
            """,
            "sub/test_2": """
                import pathlib

                import pytest


                @pytest.mark.wave("b")
                def test_2():
                    pathlib.Path(__file__).with_name("ran").touch()
            """,
        }
    )

    # pytest registers a conftest file below the root directory only when it collects the directory, so of two tryfirst hooks its
    # own comes before one that a plugin has registered when it was configured.
    result = run("-n", "2", "-x")
    assert (result.ret, result.outcomes) == (pytest.ExitCode.INTERRUPTED, {"sub/test_1.py::test_1": "failed"})
    assert (pytester.path / "sub" / "called").exists() and not (pytester.path / "sub" / "ran").exists()


#: The module of the test that ends its worker: in the call of the test, or in its setup.
CRASH_IN = {
    "call": """
        import os

        import pytest

        pytestmark = pytest.mark.wave("a")


        def test_crash():
            os._exit(1)


        def test_after_crash():
            pass
    """,
    "setup": """
        import os

        import pytest

        pytestmark = pytest.mark.wave("a")


        @pytest.fixture
        def ends_the_worker():
            os._exit(1)


        def test_crash(ends_the_worker):
            pass


        def test_after_crash():
            pass
    """,
}


class NoteTheCommands:
    """A plugin of the controller: it notes the commands that each worker is sent, by the id of the worker."""

    def __init__(self):
        self.commands = {}

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node):
        names = self.commands.setdefault(node.workerinput["workerid"], [])
        sendcommand = node.sendcommand

        def note(name, **kwargs):
            names.append(name)
            return sendcommand(name, **kwargs)

        node.sendcommand = note


@pytest.mark.parametrize(
    "phase, options",
    [
        pytest.param("call", ["-n", "2"], id="call"),
        pytest.param("setup", ["-n", "2"], id="setup"),
        # --max-worker-restart would allow a worker in place of the one that crashed.  With waves declared, it has no
        # effect (open item 5), whatever option starts the workers and whatever distribution is asked for.
        pytest.param(
            "call",
            ["--tx", "2*popen", "--dist", "loadfile", "--max-worker-restart", "2"],
            id="call, with --tx, --dist loadfile and --max-worker-restart",
        ),
    ],
)
def test_worker_crash_fails_the_test_it_was_running_and_ends_the_run(pytester, run, phase, options):
    pytester.makeini("[pytest]\nwaves = a b\nwaves_continue_on_failure = a\n")
    pytester.makepyfile(
        test_1=CRASH_IN[phase],
        test_2="""
            import time

            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_slow():
                time.sleep(1)


            def test_slow_next():
                pass
        """,
        test_3="""
            import pytest


            @pytest.mark.wave("a")
            def test_left():
                pass


            @pytest.mark.wave("b")
            def test_later():
                pass
        """,
    )

    commands = NoteTheCommands()

    result = run(*options, plugins=[commands])

    # One worker has test_crash and test_after_crash, the other test_slow and test_slow_next.  The
    # group of test_left and the wave of test_later are still to come when test_crash ends its
    # worker, in its call or already in its setup.  pytest tells the start of a test before its
    # setup, so test_crash has started either way, and pytest-xdist reports it as failed.  Since it
    # may start no worker in place of the one that crashed, it shuts the other worker down.  That
    # worker runs what it has been sent, and nothing more: no worker takes the group of test_left.
    # Wave a never ends, so wave b does not start, although a failure in wave a would not block it.
    assert len(result.workers) == 2
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {
        "test_1.py::test_crash": "failed",
        "test_2.py::test_slow": "passed",
        "test_2.py::test_slow_next": "passed",
    }
    assert result.collection_errors == []
    result.stdout.fnmatch_lines(["*worker gw* crashed and worker restarting disabled*"])
    # No worker is sent a test after the shutdown command.  Such a test would never start, so the scheduler would
    # not name it as a crash item at the worker's exit, and pytest-xdist would not notice it either.
    for names in commands.commands.values():
        after_the_shutdown = names[names.index("shutdown") :] if "shutdown" in names else []
        assert "runtests" not in after_the_shutdown, names


def test_worker_crash_in_the_last_test_of_a_wave_fails_that_test(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\n")
    text = "import os\n\nimport pytest\n\n\n@pytest.mark.wave({!r})\ndef test_{}():\n    {}\n"
    pytester.makepyfile(test_a=text.format("a", "crash", "os._exit(1)"), test_b=text.format("b", "later", "pass"))

    result = run("-n", "1")

    # The worker has test_later, a test of a wave that has not started, as its next item: the crash is that of the one before it.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_crash": "failed"}
    assert result.collection_errors == []


#: Ends the session of the worker that ran test_quick with an error, after its last test.
END_THE_WORKER_OF_QUICK = """
    import os

    RAN = []


    def pytest_runtest_logfinish(nodeid):
        RAN.append(nodeid)


    def pytest_sessionfinish(session):
        # The controller calls this hook as well, and it hears of every test that ends.
        if hasattr(session.config, "workerinput") and "test_2.py::test_quick" in RAN:
            os._exit(1)
"""

#: Ends the worker that runs test_b1 with an error, after the last report of that test.
END_THE_WORKER_OF_B1 = """
    import os

    WORKER = []


    def pytest_configure(config):
        if hasattr(config, "workerinput"):
            WORKER.append(True)


    def pytest_runtest_logfinish(nodeid):
        # The controller calls this hook as well, for the tests of the workers.
        if WORKER and nodeid == "test_2.py::test_b1":
            os._exit(1)
"""

#: Ends the worker that runs test_m1.py::test_2 with an error, after the last report of that test.
END_THE_WORKER_OF_TEST_2 = """
    import os

    WORKER = []


    def pytest_configure(config):
        if hasattr(config, "workerinput"):
            WORKER.append(True)


    def pytest_runtest_logfinish(nodeid):
        # The controller calls this hook as well, for the tests of the workers.
        if WORKER and nodeid == "test_m1.py::test_2":
            os._exit(1)
"""

#: Ends the worker that runs test_stopped with an error, in the teardown of that test.
END_THE_WORKER_OF_STOPPED = """
    import os


    def pytest_runtest_teardown(item):
        if item.nodeid == "test_1.py::test_stopped":
            os._exit(1)
"""

#: A group that stops at its first failure.  Its first test fails in the PHASE: "call", "setup" or "teardown".
STOPPED_IN_A_PHASE = """
    import pytest

    pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group(by="module", stop_on_failure=True)]


    @pytest.fixture
    def resource():
        assert "PHASE" != "setup"
        yield
        assert "PHASE" != "teardown"


    def test_fail(resource):
        assert "PHASE" != "call"


    def test_stopped():
        pass


    def test_after():
        pass
"""

#: Runs in which a worker goes down with an error and has no crash item, that is, no test of a wave
#: that has started: the project, the test that the worker reported last and the outcomes.
WITHOUT_A_CRASH_ITEM = [
    # The worker that runs test_quick is left without a group and gets the shutdown command with its
    # test.  It ends with an error after that test, while the other worker still runs test_slow and
    # has test_waiting as its next item.
    pytest.param(
        {
            "conftest": END_THE_WORKER_OF_QUICK,
            "test_1": """
                import time

                import pytest


                @pytest.mark.wave("a")
                def test_slow():
                    time.sleep(1)
            """,
            "test_2": """
                import pytest


                @pytest.mark.wave("a")
                def test_quick():
                    pass
            """,
            "later/conftest": WAIT_BEFORE_THE_VERDICT_IS_READ,
            "later/test_waiting": """
                import pytest


                @pytest.mark.wave("b")
                def test_waiting():
                    pass
            """,
        },
        "test_2.py::test_quick",
        {"test_1.py::test_slow": "passed", "test_2.py::test_quick": "passed"},
        id="no item left",
    ),
    # The worker that runs test_quick has test_waiting as its next item and waits with it for wave
    # b.  test_quick has its process end half a second later, while the other worker runs test_slow.
    pytest.param(
        {
            "test_1": """
                import os
                import threading

                import pytest


                @pytest.mark.wave("a")
                def test_quick():
                    threading.Timer(0.5, os._exit, (1,)).start()
            """,
            "test_2": """
                import time

                import pytest


                @pytest.mark.wave("a")
                def test_slow():
                    time.sleep(1.5)
            """,
            "test_3": """
                import pytest


                @pytest.mark.wave("b")
                def test_waiting():
                    pass
            """,
        },
        "test_1.py::test_quick",
        {"test_1.py::test_quick": "passed", "test_2.py::test_slow": "passed"},
        id="parked",
    ),
    # test_fail blocks wave b.  The worker that has test_b1 and test_b2 skips test_b1 and ends with
    # an error before test_b2.
    pytest.param(
        {
            "conftest": END_THE_WORKER_OF_B1,
            "test_1": """
                import pytest


                @pytest.mark.wave("a")
                def test_fail():
                    assert False
            """,
            "test_2": """
                import pytest

                pytestmark = pytest.mark.wave("b")


                def test_b1():
                    pass


                def test_b2():
                    pass
            """,
        },
        "test_2.py::test_b1",
        {"test_1.py::test_fail": "failed", "test_2.py::test_b1": "skipped"},
        id="handling a blocked wave",
    ),
    # test_fail stops its group.  The worker skips test_stopped and ends with an error in its
    # teardown.  test_stopped never ran, like a test of a blocked wave, so it is no crash item.  An
    # error in the setup or the teardown of test_fail stops the group as a failure of its call does.
    *(
        pytest.param(
            {"conftest": END_THE_WORKER_OF_STOPPED, "test_1": STOPPED_IN_A_PHASE.replace("PHASE", phase)},
            "test_1.py::test_stopped",
            {"test_1.py::test_fail": outcome, "test_1.py::test_stopped": "skipped"},
            id=f"handling a test that the stop of its group skips, after a failure in {phase}",
        )
        for phase, outcome in [("call", "failed"), ("setup", "error"), ("teardown", "passed, error")]
    ),
    # The same for a named group, whose tests can be in several files: test_stopped is in another file than the test that
    # stopped the group.
    pytest.param(
        {
            "conftest": END_THE_WORKER_OF_STOPPED,
            "test_0": """
                import pytest

                pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group("chain", stop_on_failure=True)]


                def test_fail():
                    assert False
            """,
            "test_1": """
                import pytest

                pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group("chain", stop_on_failure=True)]


                def test_stopped():
                    pass


                def test_after():
                    pass
            """,
        },
        "test_1.py::test_stopped",
        {"test_0.py::test_fail": "failed", "test_1.py::test_stopped": "skipped"},
        id="handling a test that the stop of its group skips, in another file than the test that failed",
    ),
    # test_1 stops its group.  The worker skips test_2 and gets the error of the module's teardown in
    # its teardown, then goes down after the reports of test_2 and before its completion event.  The
    # first failure of the group stays test_1, so test_2, which never ran, is no crash item although
    # it has a failed report.
    pytest.param(
        {
            "conftest": END_THE_WORKER_OF_TEST_2,
            "test_m1": """
                import pytest

                pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group("chain", stop_on_failure=True)]


                @pytest.fixture(scope="module")
                def resource():
                    yield
                    raise RuntimeError("teardown of the module")


                def test_1(resource):
                    assert False


                def test_2():
                    pass
            """,
            "test_m2": """
                import pytest

                pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group("chain", stop_on_failure=True)]


                def test_3():
                    pass
            """,
        },
        "test_m1.py::test_2",
        {"test_m1.py::test_1": "failed", "test_m1.py::test_2": "skipped, error"},
        id="a test that the stop skips, with an error in its teardown",
    ),
]


@pytest.mark.parametrize("files, down, outcomes", WITHOUT_A_CRASH_ITEM)
def test_worker_that_goes_down_without_a_crash_item_gets_an_error(pytester, run, files, down, outcomes):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makepyfile(**files)

    result = run("-n", "2")

    # pytest-xdist has no test to report as failed for the worker, so pytest-waves reports an error
    # for the worker itself, and the run fails.  The run ends: no worker starts in its place, and
    # wave b does not start.  The test that waited for it is not reported.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == outcomes
    assert result.collection_errors == [result.worker_of(down)]
    result.stdout.fnmatch_lines([f"worker {result.worker_of(down)} went down with no test running on it: Not properly terminated"])
    assert len(result.workers) == 2
    # The error for the worker is a collection report, which carries no attribute (open item 19).
    assert result.collection_attributes == [result.NO_ATTRIBUTE]


def end_a_worker(worker: str, hook: str, **waits_for: str) -> str:
    """A conftest file in which the worker of this id goes down with an error, in this hook.

    Before its session starts, a worker that ``waits_for`` names waits for a file that NoteTheEventsOfTheWorkers leaves.
    """
    return f"""
        import os
        import pathlib
        import time


        class EndsItsWorker:
            def {hook}(self):
                os._exit(1)


        def pytest_configure(config):
            worker = getattr(config, "workerinput", {{}}).get("workerid")
            file = {waits_for!r}.get(worker)
            deadline = time.monotonic() + 10
            while file is not None and not pathlib.Path(__file__).with_name(file).exists():
                assert time.monotonic() < deadline, f"there is no file {{file}}"
                time.sleep(0.01)
            if worker == {worker!r}:
                # If the hook is pytest_configure itself, pytest calls it here.
                config.pluginmanager.register(EndsItsWorker())
    """


#: Runs of a single test in which a worker goes down with an error before the test is handed out, or after it has
#: finished: the conftest file, the workers that go down, or None for the one that ran the test, and the outcomes.
BEFORE_THE_FIRST_TEST_OR_AFTER_THE_LAST = [
    # Every worker goes down before its session starts, so the scheduler knows none of them.  The controller, the
    # process TEST_PROCESS, imports the file as well.  Without the errors, the run would end as one without tests.
    pytest.param(
        """
        import os

        if os.getpid() != TEST_PROCESS:
            os._exit(1)
        """,
        ["gw0", "gw1"],
        {},
        id="in the import of a conftest file",
    ),
    # The scheduler does not know gw1 here either.  By then pytest-xdist has counted the test of gw0 as collected, so
    # without the error for gw1, the run would end with exit code 0, although it ran no test.
    pytest.param(
        end_a_worker("gw1", "pytest_configure", gw1="list-of-gw0"),
        ["gw1"],
        {},
        id="in its configuration, after the other worker has sent its test list",
    ),
    # The controller has no classification yet, since it reads one only when it handles a test list.
    pytest.param(
        end_a_worker("gw1", "pytest_collection_modifyitems", gw0="down-gw1"),
        ["gw1"],
        {},
        id="while it collects, before the other worker has sent its test list",
    ),
    # The controller has the classification, but the test is not handed out, since gw1 never sends its test list.
    # Without the error, the exit code would be 0 here as well.
    pytest.param(
        end_a_worker("gw1", "pytest_collection_modifyitems", gw1="list-of-gw0"),
        ["gw1"],
        {},
        id="while it collects, after the other worker has sent its test list",
    ),
    # This time gw1 has sent its test list and gw0 has not, so the test is not handed out either.  Without the error,
    # the exit code would be 0 here too.
    pytest.param(
        end_a_worker("gw1", "pytest_runtestloop", gw0="down-gw1"),
        ["gw1"],
        {},
        id="after it has sent its test list, before the other worker has",
    ),
    # Every test of the run has passed by then, so without the error the run would pass.
    pytest.param(END_THE_WORKER_OF_QUICK, None, {QUICK: "passed"}, id="after the last test of the run"),
]


@pytest.mark.parametrize("conftest, down, outcomes", BEFORE_THE_FIRST_TEST_OR_AFTER_THE_LAST)
def test_worker_that_goes_down_before_the_first_test_or_after_the_last_one_gets_an_error(
    pytester, run, conftest, down, outcomes
):
    pytester.makeini("[pytest]\nwaves = a\nwaves_default = a\n")
    pytester.makeconftest(conftest.replace("TEST_PROCESS", str(os.getpid())))
    pytester.makepyfile(test_2="def test_quick(): pass\n")

    result = run("-n", "2", plugins=[NoteTheEventsOfTheWorkers(pytester.path)])

    # No test was running on the worker, so it gets an error, as in the test above, and the run fails.  That holds
    # from the start of a worker to the end of its session, not only while there are tests to finish.  No worker
    # starts in its place.
    assert sorted(result.collection_errors) == (down or [result.worker_of(QUICK)])
    for worker in result.collection_errors:
        result.stdout.fnmatch_lines([f"worker {worker} went down with no test running on it: Not properly terminated"])
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == outcomes
    assert len(result.workers) == 2


#: Groups in which test_fail fails and the worker then goes down in a test of the same group.
#: In the last two, it goes down in the group of the same name, or of the same module, in the next wave instead, which is
#: another group.
CRASH_AFTER_A_FAILURE = [
    # test_fail stops its group, and its worker goes down in the teardown of test_fail, after the
    # report of its failure.  test_fail was running, so it is the crash item.  test_pass comes first,
    # so that the failure, not the first report of the group, is what counts.
    pytest.param(
        """
        import os

        import pytest

        pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group(by="module", stop_on_failure=True)]


        @pytest.fixture
        def ends_the_worker_in_its_teardown():
            yield
            os._exit(1)


        def test_pass():
            pass


        def test_fail(ends_the_worker_in_its_teardown):
            assert False


        def test_stopped():
            pass
        """,
        "test_1.py::test_fail",
        {"test_1.py::test_pass": "passed", "test_1.py::test_fail": "failed, failed"},
        id="in the teardown of the test that stopped its group",
    ),
    # The group does not stop, so test_crash runs after test_fail, and is the crash item when it
    # ends its worker.
    pytest.param(
        """
        import os

        import pytest

        pytestmark = pytest.mark.wave("a")


        def test_fail():
            assert False


        def test_crash():
            os._exit(1)
        """,
        "test_1.py::test_crash",
        {"test_1.py::test_fail": "failed", "test_1.py::test_crash": "failed"},
        id="in a group that does not stop",
    ),
    # test_fail stops the group "flow" of wave a.  The group "flow" of wave b is another group, which test_fail does
    # not stop, and wave a continues on failure, so test_crash runs, and is the crash item when it ends its worker.
    pytest.param(
        """
        import os

        import pytest

        pytestmark = pytest.mark.wave_group("flow", stop_on_failure=True)


        @pytest.mark.wave("a")
        def test_fail():
            assert False


        @pytest.mark.wave("b")
        def test_crash():
            os._exit(1)
        """,
        "test_1.py::test_crash",
        {"test_1.py::test_fail": "failed", "test_1.py::test_crash": "failed"},
        id="in the group of the same name in the next wave",
    ),
    # The same with the group of the module, whose tests are a group in each wave as well.
    pytest.param(
        """
        import os

        import pytest

        pytestmark = pytest.mark.wave_group(by="module", stop_on_failure=True)


        @pytest.mark.wave("a")
        def test_fail():
            assert False


        @pytest.mark.wave("b")
        def test_crash():
            os._exit(1)
        """,
        "test_1.py::test_crash",
        {"test_1.py::test_fail": "failed", "test_1.py::test_crash": "failed"},
        id="in the group of the same module in the next wave",
    ),
]


@pytest.mark.parametrize("source, crash_item, outcomes", CRASH_AFTER_A_FAILURE)
def test_worker_crash_after_a_failure_fails_the_test_it_was_running(pytester, run, source, crash_item, outcomes):
    pytester.makeini("[pytest]\nwaves = a b\nwaves_continue_on_failure = a\n")
    pytester.makepyfile(test_1=source)

    result = run("-n", "2")

    # pytest-xdist reports the crash item as failed, so no error is reported for the worker.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == outcomes
    assert result.collection_errors == []
    result.stdout.fnmatch_lines([f"*worker 'gw*' crashed while running '{crash_item}'*"])


def test_worker_crash_in_a_file_group_after_the_module_of_its_path_stopped_fails_the_test_it_was_running(pytester, run):
    pytester.makeini("[pytest]\nwaves = main\nwaves_default = main\n")
    # Stands in for pytest-ruff, as in test_files.py, with a check that ends its worker.  The checks go
    # last, so that the check of test_m.py runs after the failure that stops the module.
    pytester.makeconftest(
        """
        import os

        import pytest


        class CheckFile(pytest.File):
            def collect(self):
                yield CheckItem.from_parent(self, name="check")


        class CheckItem(pytest.Item):
            def runtest(self):
                os._exit(1)

            def reportinfo(self):
                return self.path, None, f"check of {self.path.name}"


        def pytest_collect_file(file_path, parent):
            if file_path.name.startswith("test_") and file_path.suffix == ".py":
                return CheckFile.from_parent(parent, path=file_path)


        def pytest_collection_modifyitems(items):
            items.sort(key=lambda item: isinstance(item, CheckItem))
        """
    )
    pytester.makepyfile(
        test_m="""
            import pytest

            pytestmark = pytest.mark.wave_group(by="module", stop_on_failure=True)


            def test_1():
                assert False


            def test_2():
                pass
        """
    )

    result = run("-n", "1")

    # One worker runs the module and then the check.  The module stops at test_1, and the stop does not
    # reach the file group test_m.py: the check runs, so it is the crash item when it ends its worker, and
    # pytest-xdist reports it as failed.  So no error is reported for the worker, and the report of the
    # crash carries the file group.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_m.py::test_1": "failed", "test_m.py::test_2": "skipped", "test_m.py::check": "failed"}
    assert result.collection_errors == []
    result.stdout.fnmatch_lines(["*worker 'gw0' crashed while running 'test_m.py::check'*"])
    assert result.attributes[("test_m.py::check", "???")] == {
        "wave": "main",
        "group": {"kind": "file", "key": "test_m.py"},
        "skip": None,
    }


def test_worker_crash_in_a_named_group_after_the_module_of_that_name_stopped_fails_the_test_it_was_running(pytester, run):
    pytester.makeini("[pytest]\nwaves = main\nwaves_default = main\n")
    pytester.makepyfile(
        test_m="""
            import os

            import pytest


            @pytest.mark.wave_group(by="module", stop_on_failure=True)
            def test_1():
                assert False


            @pytest.mark.wave_group("test_m.py", stop_on_failure=True)
            def test_crash():
                os._exit(1)
        """
    )

    result = run("-n", "1")

    # One worker runs the module's group and then the group named "test_m.py", which has the same key and stops at its
    # first failure as well.  The stop of the module's group does not reach it: test_crash runs, so it is the crash
    # item when it ends its worker, and no error is reported for the worker.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_m.py::test_1": "failed", "test_m.py::test_crash": "failed"}
    assert result.collection_errors == []
    result.stdout.fnmatch_lines(["*worker 'gw0' crashed while running 'test_m.py::test_crash'*"])


def test_worker_crash_in_a_module_that_does_not_stop_beside_a_group_of_its_name_that_does_fails_the_test_it_was_running(
    pytester, run
):
    pytester.makeini("[pytest]\nwaves = main\nwaves_default = main\n")
    pytester.makepyfile(
        test_m="""
            import os

            import pytest


            def test_1():
                assert False


            def test_crash():
                os._exit(1)


            @pytest.mark.wave_group("test_m.py", stop_on_failure=True)
            def test_3():
                pass
        """
    )

    result = run("-n", "1")

    # The module's group does not stop, so test_crash runs after the failure of test_1 and is the crash item.  That the group
    # named "test_m.py", which has the same key, stops at its first failure changes nothing for it.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_m.py::test_1": "failed", "test_m.py::test_crash": "failed"}
    assert result.collection_errors == []
    result.stdout.fnmatch_lines(["*worker 'gw0' crashed while running 'test_m.py::test_crash'*"])


#: Conftest files that stand in for pytest-rerunfailures, which the tests do not install.  Like that plugin,
#: each keeps its state on the configuration in pytest_configure and reads it back, in the hook that
#: pytest-xdist calls for a crashed test, through the configuration of the scheduler, and notes the test.
#: The second also asks for the test to be run again, as pytest-rerunfailures 16.7 does when the test has
#: reruns left: it sets the outcome to "failed" when the scheduler cannot run the test again.
RERUN_PLUGIN = {
    "reads its state": """
        import pathlib

        import pytest


        def pytest_configure(config):
            config.crashed_tests = []


        @pytest.hookimpl(optionalhook=True)
        def pytest_handlecrashitem(crashitem, report, sched):
            sched.config.crashed_tests.append(crashitem)
            pathlib.Path(__file__).with_name("handled").write_text(" ".join(sched.config.crashed_tests))
    """,
    "asks for a rerun": """
        import pathlib

        import pytest


        def pytest_configure(config):
            config.crashed_tests = []


        @pytest.hookimpl(optionalhook=True)
        def pytest_handlecrashitem(crashitem, report, sched):
            sched.config.crashed_tests.append(crashitem)
            pathlib.Path(__file__).with_name("handled").write_text(" ".join(sched.config.crashed_tests))
            try:
                sched.mark_test_pending(crashitem)
                report.outcome = "rerun"
            except NotImplementedError:
                report.outcome = "failed"
    """,
}


@pytest.mark.parametrize("plugin", list(RERUN_PLUGIN))
def test_worker_crash_ends_the_run_also_when_a_plugin_asks_for_a_rerun_of_the_crashed_test(pytester, run, plugin):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makeconftest(RERUN_PLUGIN[plugin])
    pytester.makepyfile(
        test_1="""
            import os

            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_pass():
                pass


            def test_crash():
                os._exit(1)
        """,
        test_2="""
            import pytest


            @pytest.mark.wave("b")
            def test_later():
                pass
        """,
    )

    result = run("-n", "2")

    # The plugin finds its state through the configuration of the scheduler.  The scheduler does not run a
    # crashed test again, since a worker crash ends the run, and tells a plugin that asks it to, so pytest-xdist
    # reports the test as failed and ends the run, and wave b does not start.  A mark_test_pending that did not
    # raise, whether or not it took the test back, would let the plugin report the crash as a rerun: the crash
    # would disappear, and unless the test then ran again and failed, the run would pass.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_1.py::test_pass": "passed", "test_1.py::test_crash": "failed"}
    assert result.collection_errors == []
    assert (pytester.path / "handled").read_text() == "test_1.py::test_crash"
    result.stdout.fnmatch_lines(["*worker 'gw*' crashed while running 'test_1.py::test_crash'*"])
    result.stdout.no_fnmatch_line("*INTERNALERROR*")


#: A wave whose second test, in a group of its own, ends its worker, and a later wave.
CRASHING_PROJECT = {
    "test_1": """
        import os

        import pytest

        pytestmark = pytest.mark.wave("a")


        def test_pass():
            pass


        @pytest.mark.wave_group("crashing")
        def test_crash():
            os._exit(1)
    """,
    "test_2": """
        import pytest


        @pytest.mark.wave("b")
        def test_later():
            pass
    """,
}

#: What the reports of CRASHING_PROJECT carry: those of test_pass, and the report of the crash of test_crash.
CRASHED = {"wave": "a", "group": {"kind": "name", "key": "crashing"}, "skip": None}
PASSED = {"wave": "a", "group": {"kind": "module", "key": "test_1.py"}, "skip": None}

#: Conftests that handle the crash of a worker as well (open item 19).  The first returns a value from a tryfirst
#: implementation of the hook that it registers after the plugin of the controller, which pytest-waves registers in
#: its pytest_configure: from its own pytest_configure, made trylast so that pytest calls it after that of
#: pytest-waves.  pluggy calls an implementation registered later first, so a tryfirst implementation of the
#: controller would not be called; a conftest's own implementation, registered before the controller, could not
#: show that.  The second stands in for pytest-rerunfailures (open item 22) and writes down what it finds on the
#: report.  A plugin given with -p is the subject of the next test.
CRASH_HANDLERS = {
    "returns a value": """
        import pytest


        class EndsTheCall:
            @pytest.hookimpl(optionalhook=True, tryfirst=True)
            def pytest_handlecrashitem(self, crashitem, report, sched):
                return True


        @pytest.hookimpl(trylast=True)
        def pytest_configure(config):
            config.pluginmanager.register(EndsTheCall(), "ends-the-call")
    """,
    "asks for a rerun": """
        import json
        import pathlib

        import pytest


        def pytest_configure(config):
            config.crashed_tests = []


        @pytest.hookimpl(optionalhook=True)
        def pytest_handlecrashitem(crashitem, report, sched):
            sched.config.crashed_tests.append(crashitem)
            found = pathlib.Path(__file__).with_name("found")
            found.write_text(json.dumps(getattr(report, "waves", None)))
            try:
                sched.mark_test_pending(crashitem)
                report.outcome = "rerun"
            except NotImplementedError:
                report.outcome = "failed"
    """,
}


@pytest.mark.parametrize("handler", list(CRASH_HANDLERS))
def test_report_of_a_worker_crash_carries_the_wave_and_the_group_of_its_test(pytester, run, handler):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makeconftest(CRASH_HANDLERS[handler])
    pytester.makepyfile(**CRASHING_PROJECT)

    result = run("-n", "2")

    # pytest-xdist makes the report of the crash in the controller, which puts the wave and the group of
    # the crashed test on it, and no skip, in a wrapper of pytest_handlecrashitem: it runs whatever the
    # other implementations return, and it sets the attribute before the implementations that are not
    # wrappers run, so the stand-in for pytest-rerunfailures finds it there.  The scheduler refuses the
    # rerun (open item 22).  The setup
    # report of the crashed test came from its worker before the crash.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_1.py::test_pass": "passed", "test_1.py::test_crash": "failed"}
    assert result.attributes == {("test_1.py::test_pass", when): PASSED for when in ("setup", "call", "teardown")} | {
        ("test_1.py::test_crash", "setup"): CRASHED,
        ("test_1.py::test_crash", "???"): CRASHED,
    }
    if handler == "asks for a rerun":
        assert json.loads((pytester.path / "found").read_text()) == CRASHED
    result.stdout.no_fnmatch_line("*INTERNALERROR*")


def test_report_of_a_worker_crash_carries_the_attribute_when_a_plugin_given_with_p_ends_the_call(pytester):
    pytester.makeini("[pytest]\nwaves = a b\n")
    # A plugin given with -p is loaded before the plugins of entry points, so pytest calls its pytest_configure
    # after that of pytest-waves, which registers the plugin of the controller.  It registers there a tryfirst
    # implementation that returns a value, and it writes down what the report of the crash carries when the
    # controller logs it.
    pytester.makepyfile(
        ends_the_call="""
            import json

            import pytest


            class EndsTheCall:
                def __init__(self, found):
                    self.found = found

                @pytest.hookimpl(optionalhook=True, tryfirst=True)
                def pytest_handlecrashitem(self, crashitem, report, sched):
                    return True

                def pytest_runtest_logreport(self, report):
                    if report.when == "???":
                        self.found.write_text(json.dumps(getattr(report, "waves", None)))


            def pytest_configure(config):
                if not hasattr(config, "workerinput"):
                    config.pluginmanager.register(EndsTheCall(config.rootpath / "found"), "ends-the-call")
        """,
        **CRASHING_PROJECT,
    )

    # pytest-xdist gives its workers the search path that the controller had when it started.  Run in this
    # process, the controller could not give them this directory, so the run is a process of its own, whose
    # search path pytester begins with this directory.
    result = pytester.runpytest_subprocess("-n", "2", "-p", "ends_the_call", timeout=60)

    # The wrapper of the controller runs whatever the other implementations return.
    result.assert_outcomes(passed=1, failed=1)
    result.stdout.fnmatch_lines(["*worker 'gw*' crashed while running 'test_1.py::test_crash'*"])
    result.stdout.no_fnmatch_line("*INTERNALERROR*")
    assert json.loads((pytester.path / "found").read_text()) == CRASHED


def assert_plain(value: object) -> None:
    """``value`` is built of dict, str and None only, with keys of str, and no subclass of them."""
    if value is None or type(value) is str:
        return
    assert type(value) is dict, repr(value)
    for key, item in value.items():
        assert type(key) is str, repr(key)
        assert_plain(item)


def test_values_reach_the_controller_as_in_a_sequential_run_and_are_plain_json(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("a")
            @pytest.mark.wave_group(by="class", stop_on_failure=True)
            class TestStops:
                def test_1(self):
                    assert False

                def test_2(self):
                    pass
        """,
        test_b="""
            import pytest


            @pytest.mark.wave("b")
            def test_b():
                pass
        """,
    )

    sequential = run()
    parallel = run("-n", "2")

    # A worker sends the reports to the controller through execnet, which sends dict, str and None
    # alone, and the controller rebuilds them with the attribute.  The values that the controller sees
    # are those of a sequential run, and in JSON, as pytest-reportlog writes it, None is null.
    assert parallel.outcomes == sequential.outcomes == {
        "test_a.py::TestStops::test_1": "failed",
        "test_a.py::TestStops::test_2": "skipped",
        "test_b.py::test_b": "skipped",
    }
    assert parallel.attributes == sequential.attributes
    for attribute in parallel.attributes.values():
        assert_plain(attribute)
        assert json.loads(json.dumps(attribute)) == attribute
    assert json.dumps(parallel.attributes[("test_b.py::test_b", "setup")]) == (
        '{"wave": "b", "group": {"kind": "module", "key": "test_b.py"}, '
        '"skip": {"kind": "blocked", "cause": {"wave": "a", "group": null, "test": null}}}'
    )
    assert json.dumps(parallel.attributes[("test_a.py::TestStops::test_2", "setup")]) == (
        '{"wave": "a", "group": {"kind": "class", "key": "test_a.py::TestStops"}, '
        '"skip": {"kind": "stopped", "cause": {"wave": "a", "group": {"kind": "class", '
        '"key": "test_a.py::TestStops"}, "test": "test_a.py::TestStops::test_1"}}}'
    )


#: A conftest file in which each worker notes its process id when it starts and each test leaves a file when it runs.
WORKERS_NOTE_THEIR_PROCESS_AND_THE_TESTS_THAT_RUN = """
    import os
    import pathlib

    import pytest


    def pytest_configure(config):
        workerinput = getattr(config, "workerinput", None)
        if workerinput is not None:
            pathlib.Path(__file__).with_name("pid-" + workerinput["workerid"]).write_text(str(os.getpid()))


    @pytest.fixture(autouse=True)
    def note(request):
        pathlib.Path(__file__).with_name("ran-" + request.node.name).touch()
"""


class EndAWorkerWhenATestEnds:
    """A plugin of the controller.  It ends a worker between the end of a test and the handling of that end.

    pytest-xdist calls the scheduler's mark_test_complete when it handles the event that a test has ended.  When that
    test is ``test``, the plugin first ends the worker that ``_worker_to_end`` picks, and waits until the shutdown flag
    of that worker is set.  The thread that receives the worker's events sets it as soon as the worker's channel
    closes.  The controller handles the worker going down only after the end of the test, whatever the timing.  The
    workers note their process ids as WORKERS_NOTE_THEIR_PROCESS_AND_THE_TESTS_THAT_RUN has them do.
    """

    test = ""

    def __init__(self, directory):
        self._directory = directory
        self._tests = []
        #: The id of the worker that the plugin ended.
        self.ended = None

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node, ids):
        self._tests = list(ids)

    @pytest.hookimpl(wrapper=True, optionalhook=True)
    def pytest_xdist_make_scheduler(self):
        scheduler = yield
        mark_test_complete = scheduler.mark_test_complete

        def end_a_worker_first(node, item_index, duration=0):
            if self._tests[item_index] == self.test:
                worker = self._worker_to_end(node, scheduler)
                self.ended = worker.workerinput["workerid"]
                pid = int((self._directory / f"pid-{self.ended}").read_text())
                os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
                deadline = time.monotonic() + 10
                while not worker.shutting_down:
                    assert time.monotonic() < deadline, "the worker has not gone down"
                    time.sleep(0.01)
                self._has_gone_down(worker)
            return mark_test_complete(node, item_index, duration)

        scheduler.mark_test_complete = end_a_worker_first
        return scheduler

    def _worker_to_end(self, node, scheduler):
        """The worker to end, given the worker whose test has ended and the scheduler."""
        raise NotImplementedError

    def _has_gone_down(self, worker):
        """Called once the flag of the worker that was ended says it is shutting down."""


class EndTheParkedWorkerWhenWaveAEnds(EndAWorkerWhenATestEnds):
    """Ends the other worker, which waits with a test of wave b, when the end of test_last, the last test of wave a, is handled.

    With ``clear_the_flag``, the plugin then sets the worker object's ``_down`` back to False before it passes the
    event on.  A parked worker has not been sent the shutdown command, so that clears its shutdown flag: the flag is
    as it is before the thread that receives the worker's events has handled the end of its channel.  From then on,
    the plugin notes what the worker object's sendcommand raises.  A send can still go through right after the flag was
    set, since the pipe to the worker closes a moment later, at either end, so the plugin repeats it until it fails.
    """

    test = "test_a.py::test_last"

    def __init__(self, directory, *, clear_the_flag=False):
        super().__init__(directory)
        self._clear_the_flag = clear_the_flag
        #: What the worker object's sendcommand raised after the plugin had cleared the flag.
        self.send_errors = []

    def _worker_to_end(self, node, scheduler):
        (parked,) = [worker for worker in scheduler.nodes if worker is not node]
        return parked

    def _has_gone_down(self, worker):
        if not self._clear_the_flag:
            return
        worker._down = False
        sendcommand = worker.sendcommand

        def note_what_it_raises(name, **kwargs):
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    sendcommand(name, **kwargs)
                except BaseException as error:
                    self.send_errors.append(error)
                    raise
                time.sleep(0.01)

        worker.sendcommand = note_what_it_raises


class EndOneOfTheParkedWorkersWhenWaveAEnds(EndTheParkedWorkerWhenWaveAEnds):
    """Of the two workers that wait with a test of wave b then, ends the one at this place among the scheduler's workers."""

    def __init__(self, directory, place):
        super().__init__(directory)
        self._place = place

    def _worker_to_end(self, node, scheduler):
        first, second = [worker for worker in scheduler.nodes if worker is not node]
        return (first, second)[self._place]


class EndTheWorkerBetweenTest1AndTest2(EndAWorkerWhenATestEnds):
    """Ends the worker that ran test_1 when the end of test_1 is handled.

    The worker has received test_2, the next test of the group, but it runs test_2 only once it has received the
    item after it, which the scheduler sends when the end of test_1 has been handled.  So test_2 has not started.
    """

    test = "test_a.py::test_1"

    def _worker_to_end(self, node, scheduler):
        return node


def test_parked_worker_that_went_down_keeps_the_next_wave_from_starting_before_the_controller_handles_it(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makeconftest(WORKERS_NOTE_THEIR_PROCESS_AND_THE_TESTS_THAT_RUN)
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("a")
            def test_last():
                pass
        """,
        test_b1="""
            import pytest


            @pytest.mark.wave("b")
            def test_b1():
                pass
        """,
        test_b2="""
            import pytest

            pytestmark = pytest.mark.wave("b")


            def test_b2():
                pass


            def test_b2_next():
                pass
        """,
    )
    plugin = EndTheParkedWorkerWhenWaveAEnds(pytester.path)

    result = run("-n", "2", plugins=[plugin])

    # One worker has test_last and, as its next item, test_b2.  The other one has only test_b1 and waits with it
    # for wave b.  That worker goes down after test_last has ended, and the controller handles the end of wave a
    # before it handles the worker going down, while the first worker is not shutting down.  The flag of the parked
    # worker says it is shutting down, though, and a parked worker gets the shutdown command only together with all
    # the others: the run is ending.  So wave b gets no verdict and does not start, and test_b1, which never ran, is
    # not reported as failed: the worker gets an error, as any parked worker that goes down.  The first worker waits
    # with test_b2 now, so it is not sent test_b2_next, the item after it: with that item it would run test_b2, which
    # has no verdict, and report it as an error.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_last": "passed"}
    assert result.collection_errors == [plugin.ended]
    assert len(result.workers) == 2


@pytest.mark.parametrize("place", [0, 1], ids=["the first", "the last"])
def test_one_of_two_parked_workers_that_went_down_keeps_the_next_wave_from_starting(pytester, run, place):
    pytester.makeini("[pytest]\nwaves = a b\nwaves_default = b\n")
    pytester.makeconftest(WORKERS_NOTE_THEIR_PROCESS_AND_THE_TESTS_THAT_RUN)
    pytester.makepyfile(
        test_a="import pytest\n\n\n@pytest.mark.wave('a')\ndef test_last():\n    pass\n",
        test_b1="def test_b1():\n    pass\n",
        test_b2="def test_b2():\n    pass\n",
        test_b3="def test_b3():\n    pass\n",
    )
    plugin = EndOneOfTheParkedWorkersWhenWaveAEnds(pytester.path, place)

    result = run("-n", "3", plugins=[plugin])

    # As above, with one more worker that waits for wave b and stays up: it would run its test if the wave got its verdict.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_last": "passed"}
    assert result.collection_errors == [plugin.ended]
    assert len(result.workers) == 3


def test_worker_that_goes_down_between_two_tests_gets_an_error_and_its_next_test_is_not_reported(pytester, run):
    pytester.makeini("[pytest]\nwaves = a\n")
    pytester.makeconftest(WORKERS_NOTE_THEIR_PROCESS_AND_THE_TESTS_THAT_RUN)
    pytester.makepyfile(
        test_a="""
            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_1():
                pass


            def test_2():
                pass
        """
    )
    plugin = EndTheWorkerBetweenTest1AndTest2(pytester.path)

    result = run("-n", "2", plugins=[plugin])

    # The worker that has the group goes down after test_1 has ended and before test_2, which it has received as
    # its next item, starts.  test_2 never ran, so it is not reported as failed: the worker gets an error.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_1": "passed"}
    assert result.collection_errors == [plugin.ended]
    assert sorted(note.name for note in pytester.path.glob("ran-*")) == ["ran-test_1"]
    assert len(result.workers) == 2


@pytest.mark.parametrize(
    "b1, ended",
    [
        pytest.param(
            """
            import pytest

            pytestmark = pytest.mark.wave("b")


            def test_b1():
                pass


            def test_b1_next():
                pass
            """,
            ["test_b1", "test_b1_next"],
            id="item after the parked test",
        ),
        pytest.param(
            """
            import pytest


            @pytest.mark.wave("b")
            def test_b1():
                pass
            """,
            ["test_b1"],
            id="shutdown command",
        ),
    ],
)
def test_failed_send_to_a_worker_that_has_gone_down_is_taken_for_its_going_down(pytester, run, b1, ended):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makeconftest(WORKERS_NOTE_THEIR_PROCESS_AND_THE_TESTS_THAT_RUN)
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("a")
            def test_last():
                pass
        """,
        test_b1=b1,
        test_b2="""
            import pytest


            @pytest.mark.wave("b")
            def test_b2():
                pass
        """,
    )
    plugin = EndTheParkedWorkerWhenWaveAEnds(pytester.path, clear_the_flag=True)

    result = run("-n", "2", plugins=[plugin])

    # As in the test above, the worker that waits with test_b1 goes down after test_last has ended, but the plugin
    # clears its flag again, as if the thread that receives the worker's events had not yet handled the end of its
    # channel.  So the scheduler takes the worker for one that still waits, gives wave b its verdict and sends the
    # worker the item after test_b1, or the shutdown command if no test is left for it.  The send fails, as it can
    # to a worker whose process has exited.  The scheduler, or for the shutdown command pytest-xdist itself, takes
    # that as the worker having gone down, and pytest-xdist then handles the worker as usual: it gets an error, and
    # none of its tests is reported.  Whether wave b starts on the other worker is an accepted limit, not asserted.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert "INTERNALERROR" not in result.stdout.str() + result.stderr.str()
    assert plugin.send_errors and all(isinstance(error, OSError) for error in plugin.send_errors)
    assert result.collection_errors == [plugin.ended]
    reported = {nodeid.split("::")[1] for nodeid in result.outcomes}
    assert not reported & set(ended)
    # Every test that ran is reported.
    assert {note.name.removeprefix("ran-") for note in pytester.path.glob("ran-*")} <= reported


@pytest.mark.parametrize(
    "ini, option, hook",
    [
        # Whether a run is left alone is known only once a worker has collected its tests, and here none has yet.
        pytest.param("[pytest]\n", [], "pytest_collection_modifyitems", id="left alone, during collection"),
        pytest.param("[pytest]\n", [], "pytest_runtest_call", id="left alone, a test running"),
        pytest.param("[pytest]\n", [], "pytest_sessionfinish", id="left alone, after the last test"),
        pytest.param(
            "[pytest]\nwaves = a\nwaves_default = a\n",
            ["--no-waves"],
            "pytest_runtest_call",
            id="turned off, a test running",
        ),
        pytest.param(
            "[pytest]\nwaves = a\nwaves_default = a\n",
            ["--no-waves", "--max-worker-restart", "2"],
            "pytest_runtest_call",
            id="turned off, a test running, with --max-worker-restart",
        ),
    ],
)
def test_run_that_is_left_alone_or_turned_off_keeps_pytest_xdist_replacing_crashed_workers(
    pytester, run, ini, option, hook
):
    pytester.makeini(ini)
    # The worker gw0 ends while it collects, in the call of its first test, or when its session ends.
    pytester.makeconftest(end_a_worker("gw0", hook))
    pytester.makepyfile(test_a="def test_1(): pass\ndef test_2(): pass\n")

    result = run("-n", "1", *option)

    # pytest-xdist reports the test that was running, if any, as failed, and starts a worker in place of the one that
    # went down, which runs the tests that are left.
    running = hook == "pytest_runtest_call"
    assert result.workers == ["gw0", "gw1"]
    assert result.outcomes == {"test_a.py::test_1": "failed" if running else "passed", "test_a.py::test_2": "passed"}
    # pytest-waves reports no error for the worker: a run in which every test passed ends with exit code 0, as it does
    # without pytest-waves.
    assert result.collection_errors == []
    assert result.ret == (pytest.ExitCode.TESTS_FAILED if running else pytest.ExitCode.OK)
    # No report of such a run carries the attribute, that of the crash included (open item 19).
    assert (("test_a.py::test_1", "???") in result.attributes) == running
    assert result.attributes == dict.fromkeys(result.attributes, result.NO_ATTRIBUTE)
