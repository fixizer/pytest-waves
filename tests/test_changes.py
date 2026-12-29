"""Changes of the tests after the collection (architecture section 6, "Changes after the collection"; open item 28).

pytest-waves reads the tests and puts them in order at the very end of the
collection.  A hook can still change them after that: put one more test in,
put one in the place of another, move one, or give one another node id.

Before the first test runs, such a change ends the run with a configuration
error when the wave of a test is not known or a test is not in a place of its
group.  The tests are compared when the run loop begins, and once more when
the first test after each collection starts, since a run loop of a plugin's
own can come before or after that of pytest-waves.  A new test that comes
later is an error when it starts.  In a sequential run, so is a test that
starts out of the order of the waves, as in a run loop with an order of its
own.

From the run loop on, a test is known by its object, whatever its node id is.
So a hook or a fixture that gives a test another node id while it runs, as
schemathesis does, changes nothing: a failure of the test counts for its own
wave and group, and each of its reports carries report.waves.

In a parallel run each worker compares its own tests and hands the error to
the controller.  Once a worker has ended with it, no report of the worker
reaches the controller any more, so what ran is also read from the files that
the tests leave.

The hooks here that change a node id for good, or until the end of the test,
do so before pytest sets the test up, and give it back only once pytest has
torn it down: pytest 9.0 finds a test by the hash of its node id when it sets
it up and when it tears it down.  In between, a fixture can change the node id
and give it back.
"""
from __future__ import annotations

import re
import textwrap

import pytest

BOTH = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)


@pytest.fixture(autouse=True)
def every_hook_was_called(pytester):
    """Each hook of the conftest file of a project (``project``) was called: without its hook, many tests here would pass."""
    yield
    written = {name for path in pytester.path.rglob("conftest.py") for name in re.findall(CALLED, path.read_text(encoding="utf-8"))}
    assert {name for name in written if not (pytester.path / f"{name}.called").exists()} == set()


#: The first line of each hook of a conftest file (``project``).  The file that it leaves has the name of the function.
CALLED = r'pathlib\.Path\("(\w+)\.called"\)'

#: Where a hook changes the tests: the arguments of the run, and the order of the hook among those of pytest_collection_finish.
#: pytest-waves puts the tests in order in a hook that comes before both.  A worker of pytest-xdist sends its list of tests to the
#: controller in between, so a tryfirst hook changes the list as well and a trylast one only the tests of the worker.  With one
#: worker the scheduler of the controller comes to that list before the worker has ended.
WAYS = {
    "sequential": ([], "tryfirst"),
    "one worker, before it sends its list": (["-n", "1"], "tryfirst"),
    "two workers, before they send their lists": (["-n", "2"], "tryfirst"),
    "two workers, after they have sent their lists": (["-n", "2"], "trylast"),
}
#: The ways to run where the hook that changes the tests comes later: one worker runs all of the tests, and two share them.
WORKERS = pytest.mark.parametrize("args", [[], ["-n", "1"], ["-n", "2"]], ids=["sequential", "one worker", "two workers"])

A1, A2 = "test_a.py::test_a1", "test_a.py::test_a2"
B1, B2 = "test_b.py::test_b1", "test_b.py::test_b2"
C1, C2, D = "test_c.py::test_c1", "test_c.py::test_c2", "test_d.py::test_d"
#: The tests of the project in the order in which pytest-waves puts them, with their waves.  Each module is a group.
TESTS = {A1: "setup", A2: "setup", B1: "main", B2: "main", C1: "main", C2: "main", D: "late"}

#: The beginning of every conftest file.
HELPERS = '''
import contextlib
import copy
import functools
import gc
import os
import pathlib
import weakref

import pytest
from _pytest.runner import SetupState, runtestprotocol


def put(node, nodeid):
    """Give a node another node id: pytest keeps it in _id since 9.2, and before that in _nodeid."""
    if hasattr(node, "_id"):
        node._id = node._id.parse(nodeid)
    else:
        node._nodeid = nodeid


def another(item, name=None):
    """Another test with the function of this one, and with its node id if it gets no name of its own."""
    return pytest.Function.from_parent(item.parent, name=name or item.name, callobj=item.obj)


def named(session, name):
    """The test with this name."""
    return next(item for item in session.items if item.name == name)
'''

#: Writes down what a tryfirst wrapper of pytest_runtest_logreport sees of the reports in the process that runs the tests, each
#: process into a file of its own: two workers that append to one file may lose lines on Windows.
SEES = '''

@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_logreport(report):
    if not hasattr(report, "node"):
        waves = getattr(report, "waves", {"wave": "no attribute", "skip": None})
        with open(f"seen-{os.getpid()}.txt", "a") as file:
            print(report.nodeid, report.when, waves["wave"], waves["skip"] and waves["skip"]["kind"], file=file)
    return (yield)
'''

#: pytest-xdist 3.8.0 takes a worker that ends with a configuration error for one that ended normally.  With this hook a later
#: version does so as well.
LIKE_3_8_0 = '''

@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    if error is None:
        node.workeroutput["exitstatus"] = 0
'''

#: Stands in for pytest-rerunfailures with --reruns 1: a test that fails is run once more (test_reruns.py has more of it).
RERUNS = '''

def pytest_runtest_protocol(item, nextitem):
    for attempt in (1, 2):
        item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
        reports = runtestprotocol(item, nextitem=nextitem, log=False)
        again = attempt == 1 and any(report.failed for report in reports)
        for report in reports:
            if again and report.failed:
                report.outcome = "rerun"
            item.ihook.pytest_runtest_logreport(report=report)
        item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
        if not again:
            return True


def pytest_report_teststatus(report):
    if report.outcome == "rerun":
        return "rerun", "R", "RERUN"
'''


def hook(name: str, body: str, options: str = "") -> str:
    """A hook for a conftest file: its name with its arguments, its body, and the options of its hookimpl.

    For a second one of a hook that the file has already, the options have the ``specname``: a function that is defined
    twice in a file is the second one alone (``project`` looks for that).
    """
    decorator = f"@pytest.hookimpl({options})\n" if options else ""
    return f"\n\n{decorator}def {name}:\n{textwrap.indent(textwrap.dedent(body).strip(), '    ')}\n"


def at_the_end(change: str, order: str = "trylast") -> str:
    """A hook that makes a change in ``items``, the tests of the session, at the end of the collection (see WAYS)."""
    return hook("pytest_collection_finish(session)", f"items = session.items\n{change}", f"{order}=True")


def module(*names: str, wave: str = "main", fails: str = "", stops: bool = False) -> str:
    """A test module of this wave.  Each test leaves a file with its name when it runs, and then ``fails`` fails."""
    marks = [f'pytest.mark.wave("{wave}")']
    if stops:
        marks.append('pytest.mark.wave_group(by="module", stop_on_failure=True)')
    tests = (f'def {name}():\n    pathlib.Path("{name}.ran").touch()\n    assert {name != fails}\n' for name in names)
    return "\n\n".join([f"import pathlib\n\nimport pytest\n\npytestmark = [{', '.join(marks)}]\n", *tests])


def project(pytester, conftest: str, *, fails: str = "", stops: bool = False, below: str = "", **modules: str) -> None:
    """The tests above and the conftest file.  With ``stops``, each group stops at its first failure.

    With ``below`` they are in a directory of this name, and pytest registers
    the conftest file only when it collects the directory: after the plugins
    and, in a worker, after pytest-xdist, so pluggy calls its hooks before
    theirs.  ``modules`` gives a module another text.
    """
    functions = re.findall(r"^def (\w+)", conftest, flags=re.MULTILINE)
    assert sorted(set(functions)) == sorted(functions)
    pytester.makeini("[pytest]\nwaves = setup main late\nwaves_default = main\n")
    # Each hook leaves a file (every_hook_was_called), but for that of LIKE_3_8_0, which is called only where its rule is broken.
    called = r'\1    pathlib.Path("\2.called").touch()\n'
    conftest = re.sub(r"^(def (pytest_(?!testnodedown)\w+)\(.*\):\n)", called, conftest, flags=re.MULTILINE)
    files = {
        "conftest": HELPERS + conftest,
        "test_a": module("test_a1", "test_a2", wave="setup", fails=fails, stops=stops),
        "test_b": module("test_b1", "test_b2", fails=fails, stops=stops),
        "test_c": module("test_c1", "test_c2", fails=fails, stops=stops),
        "test_d": module("test_d", wave="late", fails=fails, stops=stops),
        **modules,
    }
    directory = pytester.path / below
    directory.mkdir(exist_ok=True)
    for name, text in files.items():
        (directory / f"{name}.py").write_text(text, encoding="utf-8")


def ran(pytester) -> list[str]:
    """The names of the tests that ran, by the files that they left."""
    return sorted(path.stem for path in pytester.path.glob("*.ran"))


def seen(pytester) -> list[str]:
    """What SEES wrote down: the lines of one process after those of another, each in their order."""
    return [line for file in pytester.path.glob("seen-*.txt") for line in file.read_text().splitlines()]


def names(nodeids) -> list[str]:
    """The names of these tests, as ``ran`` gives them."""
    return sorted(nodeid.split("::")[1] for nodeid in nodeids)


def unknown(nodeid: str) -> str:
    """The error for a test whose wave is not known."""
    return (
        f"ERROR: {nodeid}: a hook put this test into the run, or gave it this node id, after pytest-waves had read the tests "
        "at the end of the collection, so its wave is not known. Do it in pytest_collection_modifyitems instead; with anyio, "
        "put its marker in the test file or set anyio_mode = auto; with a plugin that collects while the tests run, as "
        "pytest-cleanslate does, run without waves (--no-waves)"
    )


def moved(nodeid: str) -> str:
    """The error for a test that is not in a place of its group."""
    return (
        f"ERROR: {nodeid}: this test is not in a place of its group: after pytest-waves had put the tests in order at the end "
        "of the collection, a hook moved a test, put one in once more or one of an earlier collection, or gave one the node id "
        "of a test of another group. So the waves and the groups would not run in their order. Do it in "
        "pytest_collection_modifyitems instead"
    )


def out_of_order(nodeid: str, when: str) -> str:
    """The error for a test that starts at a moment that the order of the waves does not allow."""
    return (
        f"ERROR: {nodeid}: this test of wave {TESTS[nodeid]!r} starts {when}: a plugin or a hook runs the tests in an order of its "
        "own, so the waves do not hold. Run without it, or without waves (--no-waves)"
    )


def early(nodeid: str, wave: str) -> str:
    """The error for a test that starts while tests of this earlier wave have not run."""
    return out_of_order(nodeid, f"while tests of wave {wave!r} have not run yet")


def behind(nodeid: str, wave: str) -> str:
    """The error for a test that starts once a test of this later wave has started."""
    return out_of_order(nodeid, f"after a test of wave {wave!r}")


def assert_error(pytester, result, error: str, *passed: str) -> None:
    """The run ended with this configuration error, once these tests had passed, and no other test ran."""
    assert (result.ret, result.errors) == (pytest.ExitCode.USAGE_ERROR, [error]), result.outcomes
    assert result.outcomes == dict.fromkeys(passed, "passed")
    assert ran(pytester) == names(passed)


def assert_passed(pytester, result, *nodeids: str) -> None:
    """These tests passed, and no other ran."""
    assert (result.ret, result.outcomes) == (pytest.ExitCode.OK, dict.fromkeys(nodeids, "passed")), result.errors
    assert ran(pytester) == names(TESTS)


# --------------------------------------------------------------------------------------- a test whose wave is not known

#: What a hook does, and the node id of the test whose wave is then not known, of the first one where there are two.
NEW = {
    "another node id for a test": ('put(items[-1], "test_d.py::test_d[x]")', "test_d.py::test_d[x]"),
    "one more test": ('items.append(another(items[-1], "test_new"))', "test_d.py::test_new"),
    "another test in the place of one": ('items[-1] = another(items[-1], "test_d[x]")', "test_d.py::test_d[x]"),
    "another node id for two tests": (
        'put(items[2], "test_b.py::test_b1[x]")\nput(items[4], "test_c.py::test_c1[x]")', "test_b.py::test_b1[x]"
    ),
}


@pytest.mark.parametrize("way", list(WAYS))
@pytest.mark.parametrize("change", list(NEW))
def test_test_whose_wave_is_not_known_ends_the_run_before_any_test(pytester, run, change, way):
    (what, nodeid), (args, order) = NEW[change], WAYS[way]
    # test_a1 would fail, and nobody can say whether that blocks the test.
    project(pytester, at_the_end(what, order), fails="test_a1")

    assert_error(pytester, run(*args), unknown(nodeid))


@BOTH
def test_hook_of_a_conftest_file_below_the_root_directory_is_no_exception(pytester, run):
    project(pytester, hook("pytest_collection_finish(session)", 'put(session.items[-1], "sub/test_d.py::test_d[x]")'), below="sub")

    assert_error(pytester, run(), unknown("sub/test_d.py::test_d[x]"))


def test_worker_hands_the_error_to_the_controller_itself(pytester, run):
    what, nodeid = NEW["another node id for a test"]
    project(pytester, at_the_end(what) + LIKE_3_8_0)

    assert_error(pytester, run("-n", "2"), unknown(nodeid))


@BOTH
@pytest.mark.parametrize("option", ["--collect-only", "--waves-plan"])
@pytest.mark.parametrize("change", ["another test in the place of one", "the other way round"])
def test_options_that_run_no_test_give_the_error(pytester, run, change, option):
    what, nodeid = {**NEW, **MOVES}[change]
    project(pytester, at_the_end(what))

    result = run(option)
    assert_error(pytester, result, unknown(nodeid) if change in NEW else moved(nodeid))
    assert result.plan == {}


@BOTH
@pytest.mark.parametrize("option", [[], ["--continue-on-collection-errors"]], ids=["alone", "with the option to go on"])
def test_collection_errors_that_stop_the_run_come_first(pytester, run, option):
    project(pytester, at_the_end(NEW["another test in the place of one"][0]), test_broken="import a_module_that_is_not_there\n")

    result = run(*option)
    assert (result.ret, result.errors) == (pytest.ExitCode.INTERRUPTED, [])
    assert (result.outcomes, ran(pytester)) == ({}, [])


@BOTH
@pytest.mark.parametrize("option", ["--collect-only", "--waves-plan"])
def test_collection_errors_that_do_not_stop_the_run_leave_the_error_to_it(pytester, run, option):
    what, nodeid = NEW["another test in the place of one"]
    project(pytester, at_the_end(what), test_broken="import a_module_that_is_not_there\n")

    assert_error(pytester, run("--continue-on-collection-errors", option), unknown(nodeid))


@pytest.mark.parametrize(
    "run, change",
    [("sequential", "one more test"), ("sequential", "another test in the place of one"), ("parallel", "another test in the place of one")],
    indirect=["run"],
)
def test_run_with_pytest_waves_turned_off_is_no_error(pytester, run, change):
    what, nodeid = NEW[change]
    project(pytester, at_the_end(what))

    assert_passed(pytester, run("--no-waves"), *(TESTS if change == "one more test" else list(TESTS)[:-1]), nodeid)


@BOTH
def test_run_that_is_left_alone_is_no_error(pytester, run):
    what, nodeid = NEW["another test in the place of one"]
    project(pytester, at_the_end(what), test_a="", test_b="", test_c="", test_d="def test_d():\n    pass\n")
    pytester.makeini("[pytest]\n")

    # Neither the setting nor a marker is used.
    result = run()
    assert (result.ret, result.outcomes) == (pytest.ExitCode.OK, {nodeid: "passed"})


@BOTH
@pytest.mark.parametrize("change", ["another node id for a test", "one more test", "the other way round"])
def test_change_in_pytest_collection_modifyitems_is_no_error(pytester, run, change):
    what, nodeid = NEW.get(change, ("items.reverse()", D))
    project(pytester, hook("pytest_collection_modifyitems(items)", what, "trylast=True"))

    # pytest calls this hook before pytest-waves reads the tests, as the errors say.
    tests = [*TESTS, nodeid] if change == "one more test" else [*list(TESTS)[:-1], nodeid]
    assert_passed(pytester, run(), *tests)


# --------------------------------------------------------------------------- a test that is not in a place of its group

#: What a hook does, and the test that the error names: the first one for whose group no place is left, or whose node id is
#: that of a test of another group.
MOVES = {
    "the other way round": ("items.reverse()", C2),
    "two groups of one wave": ("items[2:6] = items[4:6] + items[2:4]", B1),
    "each test twice": ("items[:] = [item for item in items for _ in range(2)]", A2),
    "the whole run twice": ("items *= 2", A1),
    "a copy of a test in the place of one of another group": ("items[2] = copy.copy(items[0])", A1),
    "the node id of its neighbour, of another group, for a test": (f'put(items[2], "{A2}")', A2),
    "the node id of its neighbour, which is gone, for a test": (f'del items[1]\nput(items[1], "{A2}")', A2),
}


@pytest.mark.parametrize("way", list(WAYS))
@pytest.mark.parametrize("move", list(MOVES))
def test_test_that_is_not_in_a_place_of_its_group_ends_the_run_before_any_test(pytester, run, move, way):
    (what, nodeid), (args, order) = MOVES[move], WAYS[way]
    project(pytester, at_the_end(what, order))

    assert_error(pytester, run(*args), moved(nodeid))


def test_test_whose_wave_is_not_known_comes_before_one_that_is_not_in_its_place(pytester, run):
    what, nodeid = NEW["one more test"]
    project(pytester, at_the_end(f"items.reverse()\n{what.replace('items[-1]', 'items[0]')}"))

    # The error for the order would name the second test of the run, and not the last.
    assert_error(pytester, run(), unknown(nodeid))


#: What a hook does that leaves the groups in their places, and the tests that it takes out of the run.
KEEPS = {
    "a test in its group": ("items[0], items[1] = items[1], items[0]", []),
    "the node ids of two tests of a group for each other": (f'put(items[2], "{B2}")\nput(items[3], "{B1}")', []),
    "another test with the same node id in the place of each": ("items[:] = [another(item) for item in items]", []),
    "a test that is gone": ("del items[0]", [A1]),
    "a group that is gone": ("del items[2:4]", [B1, B2]),
}


# A worker without a test that is in the list that it has sent ends the run by pytest-xdist (a limit, open item 28).
@pytest.mark.parametrize(
    "change, way",
    [(change, way) for change, (_, gone) in KEEPS.items() for way, (_, order) in WAYS.items() if not gone or order == "tryfirst"],
)
def test_change_that_leaves_the_groups_in_their_places_is_no_error(pytester, run, change, way):
    (what, gone), (args, order) = KEEPS[change], WAYS[way]
    project(pytester, at_the_end(what, order))

    result = run(*args)
    left = [nodeid for nodeid in TESTS if nodeid not in gone]
    assert (result.ret, result.outcomes) == (pytest.ExitCode.OK, dict.fromkeys(left, "passed")), result.errors
    assert ran(pytester) == names(left)


# ------------------------------------------------------------------------------ changes once the run loop has begun

#: What a plain pytest_runtestloop does, which comes after that of pytest-waves, and the error, if it is one.  By then each test is
#: known, so another node id is none, also not that of a test of another group.
LOOPS = {
    "the other way round": ("items.reverse()", moved("sub/test_c.py::test_c2")),
    "one more test": ('items.append(another(items[-1], "test_new"))', unknown("sub/test_d.py::test_new")),
    "a test in its group": ("items[0], items[1] = items[1], items[0]", None),
    "another node id for the first test": ('put(items[0], items[0].nodeid + "[x]")', None),
    "another node id for the last test": ('put(items[-1], items[-1].nodeid + "[x]")', None),
    "the node ids of two tests of two groups for each other": (
        "one, other = items[0].nodeid, items[2].nodeid\nput(items[0], other)\nput(items[2], one)", None
    ),
}


@WORKERS
@pytest.mark.parametrize("change", list(LOOPS))
def test_tests_are_compared_once_more_when_the_first_one_starts(pytester, run, change, args):
    what, error = LOOPS[change]
    # In a worker, only the loop of a conftest file that pytest registers after pytest-xdist comes before that of pytest-xdist.
    # The command names the root directory, so pytest finds this one while it collects.
    project(pytester, hook("pytest_runtestloop(session)", f"items = session.items\n{what}"), below="sub")

    result = run(*args)
    if error is not None:
        assert_error(pytester, result, error)
        return
    shown = {"another node id for the first test": A1, "another node id for the last test": D}.get(change)
    tests = [f"sub/{nodeid}[x]" if nodeid == shown else f"sub/{nodeid}" for nodeid in TESTS]
    assert_passed(pytester, result, *tests)


#: A run loop of a plugin's own, which puts the tests in another order before.  "catches" keeps the errors for the end and goes on
#: with the next test, as pytest-robotframework does.
OWN_LOOP = {
    "raises": '''

@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    session.items.reverse()
    for item, following in zip(session.items, [*session.items[1:], None]):
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=following)
    return True
''',
    "catches": '''

@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    session.items.reverse()
    errors = []
    for item, following in zip(session.items, [*session.items[1:], None]):
        try:
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=following)
        except pytest.UsageError as error:
            errors.append(error)
    raise errors[0]
''',
}


@pytest.mark.parametrize("loop", list(OWN_LOOP))
def test_tests_are_compared_before_the_first_test_of_a_run_loop_of_a_plugin(pytester, run, loop):
    project(pytester, OWN_LOOP[loop])

    # The loop comes before that of pytest-waves, whose comparison is never made.
    assert_error(pytester, run(), moved(C2))


def test_test_that_a_plugin_starts_before_the_run_loop_hides_no_node_id(pytester, run):
    what, nodeid = NEW["another node id for a test"]
    project(pytester, at_the_end(f"session.config.hook.pytest_runtest_protocol(item=items[0], nextitem=None)\n{what}"))

    # The tests are compared when test_a1 starts.  The run loop has not begun by then, so the node id counts when it does.
    assert_error(pytester, run(), unknown(nodeid), A1)


@BOTH
@pytest.mark.parametrize("options", ["wrapper=True", "tryfirst=True"], ids=["a wrapper", "a tryfirst hook"])
def test_node_id_that_changes_before_the_run_loop_begins_is_an_error(pytester, run, options):
    # Of the hooks of pytest_runtestloop, these come before that of pytest-waves.  The session of the controller has no tests.
    body = 'if session.items:\n    put(session.items[-1], "test_d.py::test_d[x]")'
    after = "\nreturn (yield)" if options == "wrapper=True" else ""
    project(pytester, hook("pytest_runtestloop(session)", body + after, options))

    assert_error(pytester, run(), unknown("test_d.py::test_d[x]"))


def test_run_loop_that_gives_each_test_another_node_id_before_it_starts_it_is_no_error(pytester, run):
    loop = '''

    def pytest_runtestloop(session):
        """Runs the tests twice, with the number of the pass in the node ids, as pytest-loop 1.0.13 does with --seconds."""
        names = [item.nodeid for item in session.items]
        for number in (1, 2):
            for name, item, following in zip(names, session.items, [*session.items[1:], None]):
                put(item, f"{name}[{number}]")
                item.config.hook.pytest_runtest_protocol(item=item, nextitem=following)
        return True
    '''
    project(pytester, textwrap.dedent(loop), fails="test_a1")

    result = run()
    assert result.outcomes == {
        f"{nodeid}[{number}]": {A1: "failed", A2: "passed"}.get(nodeid, "skipped") for number in (1, 2) for nodeid in TESTS
    }
    assert ran(pytester) == names([A1, A2])


#: What a hook does while the first test of a process is torn down, the test that is an error when it starts, and the tests that have
#: passed by then.
LATER = {
    "another test in the place of one of its wave": (
        'items[items.index(named(session, "test_a2"))] = another(named(session, "test_a2"), "test_a2[x]")',
        f"{A2}[x]",
        [A1],
    ),
    "another test in the place of the last one": (
        'items[-1] = another(items[-1], "test_d[x]")', f"{D}[x]", [A1, A2, B1, B2, C1, C2]
    ),
    "a copy of a later test with a node id of its own": (
        'items.insert(1, copy.copy(named(session, "test_b1")))\nput(items[1], "test_b.py::test_b1[x]")', f"{B1}[x]", [A1]
    ),
}
FIRST_TIME = '''
session = item.session
items = session.items
if not hasattr(session, "changed"):
    session.changed = True
'''


def at_the_first_teardown(change: str) -> str:
    """A hook that makes a change in ``items``, the tests of the session, while the first test of a process is torn down."""
    return hook("pytest_runtest_teardown(item)", FIRST_TIME + textwrap.indent(change, "    "), "tryfirst=True")


@WORKERS
@pytest.mark.parametrize("change", list(LATER))
def test_test_that_comes_later_is_an_error_when_it_starts(pytester, run, change, args):
    what, nodeid, passed = LATER[change]
    project(pytester, at_the_first_teardown(what))

    # A copy has the marks of the test, and pytest-waves knows the test: the copy is another one all the same.
    assert_error(pytester, run(*args), unknown(nodeid), *passed)


def test_test_that_comes_later_is_not_taken_for_one_that_is_gone(pytester, run):
    # A test is known by its object, so a test that is gone must not make way for another object at its place in the memory.
    # This hook takes one out that nothing but pytest-waves keeps, since it came after the collection, and looks for that.
    # Whether another one would get its place is chance, so the hook also writes down whether the test is still there.
    change = """
gone, parent, function, kept = id(items[-1]), items[-1].parent, items[-1].obj, weakref.ref(items[-1])
del items[-1]
gc.collect()
pathlib.Path("kept.txt").write_text(str(kept() is not None))
new = []
while len(new) < 1000 and (not new or id(new[-1]) != gone):
    new.append(pytest.Function.from_parent(parent, name="test_new", callobj=function))
items.append(new[-1])
"""
    project(pytester, at_the_end("items[-1] = another(items[-1])") + at_the_first_teardown(change))

    assert_error(pytester, run(), unknown("test_d.py::test_new"), *list(TESTS)[:-1])
    assert (pytester.path / "kept.txt").read_text() == "True"


def own_test(when: str) -> str:
    """A hook that runs a test of its own, by the hook of pytest, before or after test_a1 and inside its protocol."""
    own = 'own = another(item, "test_own")\nitem.config.hook.pytest_runtest_protocol(item=own, nextitem=None)'
    before, after = (own, "") if when == "before" else ("", own)
    body = f"if item.name != 'test_a1':\n    return (yield)\n{before}\nresult = yield\n{after}\nreturn result"
    return hook("pytest_runtest_protocol(item)", body, "wrapper=True")


@BOTH
@pytest.mark.parametrize("when", ["before", "after"])
def test_test_of_its_own_that_a_plugin_runs_inside_another_is_an_error(pytester, run, when):
    project(pytester, own_test(when))

    assert_error(pytester, run(), unknown("test_a.py::test_own"), *([] if when == "before" else [A1]))


@pytest.mark.parametrize(
    "conftest, nodeid",
    [
        (at_the_first_teardown(LATER["another test in the place of one of its wave"][0]), f"{A2}[x]"),
        (own_test("after"), "test_a.py::test_own"),
    ],
    ids=["in the place of one", "inside another"],
)
def test_worker_hands_the_error_for_a_test_that_comes_later_to_the_controller_itself(pytester, run, conftest, nodeid):
    project(pytester, conftest + LIKE_3_8_0)

    assert_error(pytester, run("-n", "2"), unknown(nodeid), A1)


def test_error_comes_before_a_hook_that_runs_the_new_test(pytester, run):
    # A plugin's own protocol of a test, as those that run one again have it, and first of all: pytest registers it late.
    body = "runtestprotocol(item, nextitem=nextitem)\nreturn True"
    conftest = hook("pytest_runtest_protocol(item, nextitem)", body, "tryfirst=True")
    what, nodeid, _ = LATER["another test in the place of one of its wave"]
    project(pytester, conftest + at_the_first_teardown(what), below="sub")

    assert_error(pytester, run(), unknown(f"sub/{nodeid}"), f"sub/{A1}")


#: Runs the tests of each module together, as pytest-asyncio-concurrent does with those of a group: it enters the wrappers of
#: pytest_runtest_protocol, and them alone, with an object that stands for them, sets that one up, and starts each test itself.
TOGETHER = '''

@contextlib.contextmanager
def entered(hook, **arguments):
    with contextlib.ExitStack() as stack:
        for one in hook.get_hookimpls():
            if one.wrapper:
                enter = contextlib.contextmanager(one.function)
                stack.enter_context(enter(**{name: arguments[name] for name in one.argnames}))
        yield


def pytest_runtestloop(session):
    modules = {}
    for item in session.items:
        modules.setdefault(item.parent, []).append(item)
    for module, items in modules.items():
        group = pytest.Function.from_parent(module, name="group", callobj=lambda: None)
        with entered(session.config.hook.pytest_runtest_protocol, item=group, nextitem=None):
            group.ihook.pytest_runtest_setup(item=group)
            group.ihook.pytest_runtest_teardown(item=group, nextitem=items[0])
            for item in items:
                item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
                runtestprotocol(item, nextitem=None)
                item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
    return True
'''


def test_object_of_a_plugin_that_stands_for_tests_and_never_starts_is_no_new_test(pytester, run):
    project(pytester, TOGETHER, fails="test_a1", stops=True)

    result = run()
    assert (result.ret, result.errors) == (pytest.ExitCode.TESTS_FAILED, [])
    assert result.outcomes == {nodeid: "failed" if nodeid == A1 else "skipped" for nodeid in TESTS}


def test_test_of_its_own_that_a_plugin_runs_with_pytest_waves_turned_off_is_no_error(pytester, run):
    project(pytester, own_test("after"))

    assert_passed(pytester, run("--no-waves"), *TESTS, "test_a.py::test_own")


# --------------------------------------------------------------------------------------------- an order of a plugin's own


COLLECTS_NOTHING = hook("pytest_collection(session)", "return True", "tryfirst=True")


def runs(order: str) -> str:
    """A run loop that leaves the tests of the session, ``items``, in their places and runs them in this order."""
    return hook("pytest_runtestloop(session)", f"""
    items = session.items
    for item in {order}:
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
    return True
    """)


@pytest.mark.parametrize(
    "order, error, passed",
    [
        ("reversed(items)", early(D, "setup"), []),
        ("[items[0], items[2]]", early(B1, "setup"), [A1]),
        ("[*items[:3], items[-1]]", early(D, "main"), [A1, A2, B1]),
    ],
    ids=["the last wave first", "the next wave too early", "the last wave too early"],
)
def test_test_that_a_run_loop_starts_before_an_earlier_wave_is_over_ends_the_run(pytester, run, order, error, passed):
    # As pytest-asyncio-cooperative does, which runs its async tests before all others.
    project(pytester, runs(order))

    assert_error(pytester, run(), error, *passed)


@pytest.mark.parametrize("goes_on", [False, True], ids=["that blocks the next one", "that blocks none"])
def test_order_of_a_run_loop_is_an_error_after_a_failure_of_the_earlier_wave_as_well(pytester, run, goes_on):
    project(pytester, runs("[items[0], items[2]]"), fails="test_a1")
    if goes_on:
        with (pytester.path / "tox.ini").open("a", encoding="utf-8") as settings:
            settings.write("\nwaves_continue_on_failure = setup\n")

    result = run()
    assert (result.ret, result.errors, result.outcomes) == (pytest.ExitCode.USAGE_ERROR, [early(B1, "setup")], {A1: "failed"})


def test_test_of_an_earlier_wave_that_starts_after_one_of_a_later_wave_ends_the_run(pytester, run):
    loop = """
    items, session.items = session.items, []
    for item in [*items[:5], items[6], items[5]]:
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
    return True
    """
    project(pytester, hook("pytest_runtestloop(session)", loop))

    # Nothing waits for a test that is not in the session any more, so test_d can start.  Then test_c2 comes too late.
    assert_error(pytester, run(), behind(C2, "late"), A1, A2, B1, B2, C1, D)


def test_test_that_a_hook_puts_back_into_the_run_is_waited_for_when_the_next_wave_begins(pytester, run):
    takes_out = hook("pytest_runtestloop(session)", "session.kept = session.items.pop(1)", "tryfirst=True")
    puts_back = hook("pytest_runtest_teardown(item)", "if item.name == 'test_b1':\n    item.session.items.append(item.session.kept)")
    project(pytester, takes_out + puts_back)

    # test_a2 is not in the session when the wave main begins, and is once more when its first test is over.
    assert_error(pytester, run(), early(D, "setup"), A1, B1, B2, C1, C2)


def test_order_that_a_hook_changes_while_the_tests_run_ends_the_run(pytester, run):
    project(pytester, at_the_first_teardown("items[2:] = reversed(items[2:])"))

    # pytest goes through the list that the hook changes, and comes to test_d after the first two.
    assert_error(pytester, run(), early(D, "main"), A1, A2)


@pytest.mark.parametrize(
    "order",
    ["[items[index] for index in (1, 0, 5, 2, 4, 3, 6)]", "(items.pop(0) for _ in [*items])"],
    ids=["another one inside each wave", "each test taken out of the session when it starts"],
)
def test_order_of_a_run_loop_that_keeps_to_the_waves_is_no_error(pytester, run, order):
    project(pytester, runs(order))

    assert_passed(pytester, run(), *TESTS)


def test_order_of_a_run_loop_with_pytest_waves_turned_off_is_no_error(pytester, run):
    project(pytester, runs("reversed(items)"))

    assert_passed(pytester, run("--no-waves"), *TESTS)


#: A hook that has test_b1 run inside the protocol of test_a2, the last test of its wave, and the tests that have run by then: before
#: pytest-waves sees the start of that one, after its start, also once it is taken out of the run, once it is torn down and not
#: reported, and when it is over.
INSIDE = "if item.name == 'test_a2':\n    run_inside(named(item.session, 'test_b1'))"
RUNS_INSIDE = {
    "before it starts": (hook("pytest_runtest_protocol(item)", f"{INSIDE}\nreturn (yield)", "wrapper=True"), [A1]),
    "once it has started": (hook("pytest_runtest_protocol(item)", INSIDE), [A1]),
    "once it is taken out of the run": (
        hook("pytest_runtest_protocol(item)", f"if item.name == 'test_a2':\n    item.session.items.remove(item)\n{INSIDE}"), [A1]
    ),
    "before its last report": (
        hook("pytest_runtest_makereport(item, call)", f"if call.when == 'teardown':\n{textwrap.indent(INSIDE, '    ')}"), [A1, A2]
    ),
    "once it is over": (hook("pytest_runtest_protocol(item)", f"result = yield\n{INSIDE}\nreturn result", "wrapper=True"), list(TESTS)),
}


#: Runs a test inside another one: what pytest has set up for that one stays as it is.
INSIDE_ANOTHER = '''

def run_inside(test):
    session = test.session
    outer, session._setupstate = session._setupstate, SetupState()
    try:
        {way}
    finally:
        session._setupstate = outer
'''


@pytest.mark.parametrize(
    "way", ["test.ihook.pytest_runtest_protocol(item=test, nextitem=None)", "runtestprotocol(test, nextitem=None)"],
    ids=["with the hook", "without the hook"],
)
@pytest.mark.parametrize("when", list(RUNS_INSIDE))
def test_test_of_the_next_wave_that_a_plugin_runs_inside_another_is_early_until_that_one_is_over(pytester, run, when, way):
    conftest, passed = RUNS_INSIDE[when]
    project(pytester, INSIDE_ANOTHER.format(way=way) + conftest)

    if when == "once it is over":
        result = run()
        assert (result.ret, result.errors) == (pytest.ExitCode.OK, [])
        assert result.outcomes == {**dict.fromkeys(passed, "passed"), B1: "passed, passed"}
    else:
        assert_error(pytester, run(), early(B1, "setup"), *passed)


def test_test_that_a_hook_takes_out_of_the_run_is_not_waited_for(pytester, run):
    project(pytester, at_the_first_teardown("del items[4:6]"))

    result = run()
    left = [nodeid for nodeid in TESTS if nodeid not in (C1, C2)]
    assert (result.ret, result.outcomes) == (pytest.ExitCode.OK, dict.fromkeys(left, "passed")), result.errors


@pytest.mark.parametrize(
    "order, error", [("session.items", None), ("reversed(session.items)", early(B2, "setup"))], ids=["in it", "out of it"]
)
def test_order_of_the_waves_begins_anew_when_the_tests_of_the_run_are_collected_anew(pytester, run, order, error):
    loop = f"""
    for paths in ["test_d.py"], ["test_a.py", "test_b.py"]:
        session.config.args = paths
        session.config.hook.pytest_collection(session=session)
        for item in {order}:
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
    return True
    """
    project(pytester, hook("pytest_runtestloop(session)", loop))

    result = run("test_d.py")
    if error is not None:
        assert_error(pytester, result, error, D)
    else:
        assert (result.ret, result.outcomes) == (pytest.ExitCode.OK, dict.fromkeys([D, A1, A2, B1, B2], "passed")), result.errors


def test_order_of_the_waves_holds_for_the_run_also_where_a_plugin_has_had_the_session_collect_before(pytester, run):
    project(pytester, hook("pytest_sessionstart(session)", "session.perform_collect()") + runs("reversed(items)"))

    assert_error(pytester, run(), early(D, "setup"))


#: What comes before a plugin has the session collect while the tests run: a conftest hook, and the beginning of the run loop.
BEFORE = {
    "after a collection of the run": ("", ""),
    "in place of it": (COLLECTS_NOTHING, ""),
    "after one of the run that failed": ("", """
    session.config.args = ["gone.py"]
    with contextlib.suppress(pytest.UsageError):
        session.config.hook.pytest_collection(session=session)
    """),
}


@pytest.mark.parametrize("before", list(BEFORE))
def test_tests_that_a_plugin_has_the_session_collect_while_the_tests_run_start_in_its_order(pytester, run, before):
    collection, begins = BEFORE[before]
    loop = f"""{begins}
    known = {{}}
    for batch in {[[A1, B1], [D], [A2, C1]]}:
        paths = [nodeid.split("::")[0] for nodeid in batch if nodeid not in known]
        known.update((item.nodeid, item) for item in session.perform_collect(paths))
        for nodeid in batch:
            known[nodeid].config.hook.pytest_runtest_protocol(item=known[nodeid], nextitem=None)
    return True
    """
    project(pytester, collection + hook("pytest_runtestloop(session)", loop))

    # The runner of buildkite-test-collector does so: it is given some tests of a few files at a time, and collects these files.
    result = run()
    assert (result.ret, result.outcomes) == (pytest.ExitCode.OK, dict.fromkeys([A1, B1, D, A2, C1], "passed")), result.errors


def test_test_that_has_run_can_start_again_after_a_later_collection_of_the_run(pytester, run):
    loop = """
    run = []
    for paths in ["test_d.py"], ["test_a.py", "test_b.py"]:
        session.config.args = paths
        session.config.hook.pytest_collection(session=session)
        for item in [*run, *session.items]:
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
        run += session.items
    return True
    """
    project(pytester, hook("pytest_runtestloop(session)", loop))

    result = run("test_d.py")
    assert (result.ret, result.errors) == (pytest.ExitCode.OK, [])
    assert result.outcomes == {D: "passed, passed", **dict.fromkeys([A1, A2, B1, B2], "passed")}


def test_test_that_did_not_come_to_its_end_is_not_waited_for_after_a_later_collection_of_the_run(pytester, run):
    loop = """
    for path in "test_a.py", "test_b.py":
        session.config.args = [path]
        session.config.hook.pytest_collection(session=session)
        for item in session.items:
            with contextlib.suppress(RuntimeError):
                item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
    return True
    """
    breaks = hook("pytest_runtest_protocol(item)", "if item.name == 'test_a1':\n    raise RuntimeError('a hook fails')")
    project(pytester, hook("pytest_runtestloop(session)", loop) + breaks)

    result = run("test_d.py")
    assert (result.ret, result.outcomes) == (pytest.ExitCode.OK, dict.fromkeys([A2, B1, B2], "passed")), result.errors


def test_test_that_did_not_come_to_its_end_has_not_run(pytester, run):
    loop = """
    for item in session.items:
        with contextlib.suppress(RuntimeError):
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
    return True
    """
    breaks = hook("pytest_runtest_protocol(item)", "if item.name == 'test_a1':\n    raise RuntimeError('a hook fails')")
    project(pytester, hook("pytest_runtestloop(session)", loop) + breaks)

    assert_error(pytester, run(), early(B1, "setup"), A2)


def test_copies_of_the_tests_can_run_once_all_others_have_run(pytester, run):
    # pytest-rerun-all does so, with pytest 9.2: tests with one node id count as one.
    project(pytester, runs("(copy.copy(item) if again else item for again in (False, True) for item in items)"))

    result = run()
    assert (result.ret, result.outcomes) == (pytest.ExitCode.OK, dict.fromkeys(TESTS, "passed, passed")), result.errors


def test_early_test_is_an_error_before_a_hook_that_runs_each_test_itself(pytester, run):
    # pytest registers the conftest file late, so its tryfirst hook comes before those that a plugin registers before.
    own = hook("pytest_runtest_protocol(item, nextitem)", "runtestprotocol(item, nextitem=nextitem)\nreturn True", "tryfirst=True")
    project(pytester, own + runs("[items[0], items[2]]").replace("item.config.hook", "item.ihook"), below="sub")

    assert_error(pytester, run(), early(B1, "setup").replace(B1, f"sub/{B1}"), f"sub/{A1}")


#: Hooks that have the session collect once more in pytest_collection: a wrapper, and one that calls that hook first, inside itself.
COLLECTS_IN_IT = {
    "in a wrapper": hook("pytest_collection(session)", """
    result = yield
    session.perform_collect()
    return result
    """, "wrapper=True, tryfirst=True"),
    "after one inside it": hook("pytest_collection(session)", """
    if not hasattr(session, "inside"):
        session.inside = True
        session.config.hook.pytest_collection(session=session)
        session.perform_collect()
        return True
    """, "tryfirst=True"),
}


@pytest.mark.parametrize("where", list(COLLECTS_IN_IT))
def test_what_a_hook_of_the_collection_has_the_session_collect_is_of_the_run(pytester, run, where):
    project(pytester, COLLECTS_IN_IT[where] + runs("reversed(items)"))

    assert_error(pytester, run(), early(D, "setup"))


@pytest.mark.parametrize(
    "way", ["item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)", "runtestprotocol(item, nextitem=None)"],
    ids=["with the hook", "without the hook"],
)
@pytest.mark.parametrize("name", [f"{A2}[1]", A1], ids=["of its own", "of a test that has run"])
def test_order_of_the_waves_goes_by_the_tests_whatever_their_node_ids_are(pytester, run, name, way):
    loop = f"""
    items = session.items
    put(items[1], "{name}")
    put(items[2], items[2].nodeid + "[1]")
    for item in [items[0], items[2]]:
        {way}
    return True
    """
    project(pytester, hook("pytest_runtestloop(session)", loop))

    # The error names the node id that the test has by then.
    assert_error(pytester, run(), early(B1, "setup").replace(B1, f"{B1}[1]"), A1)


@pytest.mark.parametrize(
    "order, refused, passed",
    [
        ("reversed(items)", [D, C2, C1, B2, B1], [A2, A1]),
        ("[items[2], items[2], *items]", [B1, B1], list(TESTS)),
    ],
    ids=["others", "the same one once more"],
)
def test_order_error_that_a_plugin_catches_comes_for_each_test_that_starts_too_early(pytester, run, order, refused, passed):
    loop = f"""
    items, errors = session.items, []
    for item in {order}:
        try:
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
        except pytest.UsageError as error:
            errors.append(f"ERROR: {{error}}")
    pathlib.Path("errors.txt").write_text("\\n".join(errors), encoding="utf-8")
    return True
    """
    project(pytester, hook("pytest_runtestloop(session)", loop))

    # pytest-robotframework catches it so, and goes on with the next test.  One that was refused has not run.
    result = run()
    assert (result.ret, list(result.outcomes.items())) == (pytest.ExitCode.OK, [(nodeid, "passed") for nodeid in passed])
    errors = (pytester.path / "errors.txt").read_text(encoding="utf-8").splitlines()
    assert errors == [early(nodeid, "setup") for nodeid in refused]


def outside(way: str, order: str = "session.items", which: str = "True") -> str:
    """A run loop that runs the tests, or those for which ``which`` holds, in a way of its own, without pytest_runtest_protocol."""
    return hook("pytest_runtestloop(session)", f"""
    for item in {order}:
        if {which}:
{textwrap.indent(textwrap.dedent(way).strip(), " " * 12)}
        else:
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
    return True
    """)


#: Ways of a plugin to run a test without pytest_runtest_protocol, and whether the test has run when pytest makes the first report of it.
OUTSIDE = {
    "each report as it comes": ("runtestprotocol(item, nextitem=None)", False),
    "each report once it is over": ("""
    for report in runtestprotocol(item, nextitem=None, log=False):
        item.ihook.pytest_runtest_logreport(report=report)
    """, False),
    "no report": ("runtestprotocol(item, nextitem=None, log=False)", False),
    "no phase but its call": ("""
    report = item.ihook.pytest_runtest_makereport(item=item, call=pytest.CallInfo.from_call(item.obj, "call"))
    item.ihook.pytest_runtest_logreport(report=report)
    """, True),
}


@pytest.mark.parametrize("way", list(OUTSIDE))
def test_early_test_that_a_plugin_runs_without_the_hook_for_it_ends_the_run(pytester, run, way):
    runs_it, over = OUTSIDE[way]
    project(pytester, outside(runs_it, "reversed(session.items)"))

    result = run()
    assert (result.ret, result.errors) == (pytest.ExitCode.USAGE_ERROR, [early(D, "setup")])
    assert (result.outcomes, ran(pytester)) == ({}, ["test_d"] if over else [])


def fails_in_its_setup(name: str, wave: str) -> str:
    """A module of this wave with one test, whose setup fails."""
    fixture = "@pytest.fixture\ndef gone():\n    assert False\n\n\n@pytest.mark.usefixtures('gone')\n"
    return module(name, wave=wave).replace("def ", f"{fixture}def ")


def test_early_test_whose_setup_fails_has_started_where_a_plugin_runs_it_without_the_hook(pytester, run):
    project(
        pytester, outside(OUTSIDE["each report as it comes"][0], "reversed(session.items)"), test_d=fails_in_its_setup("test_d", "late")
    )

    assert_error(pytester, run(), early(D, "setup"))


#: Runs the first test after all others and without pytest_runtest_protocol, as pytest-asyncio-concurrent does with its tests, which
#: it takes out of the session before.
FIRST_COMES_LAST = hook("pytest_runtestloop(session)", """
*session.items, last = [*session.items[1:], session.items[0]]
for item in session.items:
    item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
runtestprotocol(last, nextitem=None)
return True
""")


@pytest.mark.parametrize("first", [module, fails_in_its_setup], ids=["that passes", "whose setup fails"])
def test_late_test_that_a_plugin_runs_without_the_hook_for_it_ends_the_run(pytester, run, first):
    project(pytester, FIRST_COMES_LAST, test_a=first("test_a1", wave="setup"))

    assert_error(pytester, run(), behind(A1, "late"), B1, B2, C1, C2, D)


@pytest.mark.parametrize("mark", ['skip(reason="not here")', "xfail(run=False)"])
def test_late_test_that_is_skipped_does_not_start_where_a_plugin_runs_it_without_the_hook(pytester, run, mark):
    project(pytester, FIRST_COMES_LAST, test_a=module("test_a1", wave="setup").replace("def ", f"@pytest.mark.{mark}\ndef "))

    # Where nothing of the test runs, the waves hold.
    result = run()
    assert (result.ret, result.errors, ran(pytester)) == (pytest.ExitCode.OK, [], names([B1, B2, C1, C2, D]))


@pytest.mark.parametrize("mark", ['skip(reason="not here")', "xfail(run=False)"])
@pytest.mark.parametrize("way", [way for way, (_, over) in OUTSIDE.items() if not over])
def test_early_test_that_is_skipped_does_not_start_where_a_plugin_runs_it_without_the_hook(pytester, run, way, mark):
    late = module("test_d", wave="late").replace("def ", f"@pytest.mark.{mark}\ndef ")
    project(pytester, outside(OUTSIDE[way][0], "[session.items[-1], *session.items[:-1]]"), test_d=late)

    result = run()
    assert (result.ret, result.errors, ran(pytester)) == (pytest.ExitCode.OK, [], names([*TESTS][:-1]))


@pytest.mark.parametrize(
    ("run", "conftest"), [("sequential", ""), ("parallel", ""), ("sequential", outside(OUTSIDE["each report as it comes"][0]))],
    indirect=["run"], ids=["sequential", "parallel", "without the hook"],
)
def test_tests_that_do_not_pass_are_reported_where_a_plugin_replaces_functions_of_pytest(pytester, run, conftest):
    replaces = hook("pytest_configure(config)", """
    for name in "fail", "xfail":
        own = getattr(pytest, name)
        config.add_cleanup(functools.partial(setattr, pytest, name, own))
        setattr(pytest, name, functools.partial(own))
    """)
    last = module("test_d", "test_xfails", wave="late", fails="test_d") + '    pytest.xfail("not here")\n'
    project(pytester, replaces + conftest, test_d=last)

    # So does pytest-robotframework for the whole run.  The functions that it puts there have no attribute Exception.
    result = run()
    assert (result.ret, result.errors) == (pytest.ExitCode.TESTS_FAILED, [])
    assert result.outcomes == {**dict.fromkeys(TESTS, "passed"), D: "failed", "test_d.py::test_xfails": "xfailed"}


def test_tests_that_do_not_pass_are_reported_where_a_plugin_loaded_first_has_replaced_functions_of_pytest(pytester):
    replaces = """
    import functools

    import pytest

    for name in "fail", "xfail":
        setattr(pytest, name, functools.partial(getattr(pytest, name)))
    """
    last = module("test_d", "test_xfails", wave="late", fails="test_d") + '    pytest.xfail("not here")\n'
    project(pytester, outside(OUTSIDE["each report as it comes"][0]), test_d=last, replaces=textwrap.dedent(replaces))

    # pytest loads what -p names before pytest-waves, but this process has loaded pytest-waves already: so the run is one of its own.
    result = pytester.runpytest_subprocess("-p", "replaces", timeout=60)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.assert_outcomes(passed=len(TESTS) - 1, failed=1, xfailed=1)


def test_early_test_of_which_a_plugin_runs_the_body_alone_ends_the_run_also_where_that_is_skipped(pytester, run):
    late = module("test_d", wave="late") + '    pytest.skip("not here")\n'
    project(pytester, outside(OUTSIDE["no phase but its call"][0], "reversed(session.items)"), test_d=late)

    result = run()
    assert (result.ret, result.errors) == (pytest.ExitCode.USAGE_ERROR, [early(D, "setup")])
    assert (result.outcomes, ran(pytester)) == ({}, ["test_d"])


def test_early_test_that_a_plugin_runs_together_with_others_ends_the_run(pytester, run):
    project(pytester, TOGETHER.replace("in modules.items()", "in reversed(modules.items())"))

    # pytest-asyncio-concurrent runs such tests after all others, whatever their waves.
    assert_error(pytester, run(), early(D, "setup"))


def test_tests_of_two_waves_that_a_plugin_runs_together_end_the_run(pytester, run):
    loop = """
    items, session.items = session.items, []
    for when, phase in ("setup", lambda: None), ("call", None), ("teardown", lambda: None):
        for item in items:
            call = pytest.CallInfo.from_call(phase or item.obj, when)
            item.ihook.pytest_runtest_logreport(report=item.ihook.pytest_runtest_makereport(item=item, call=call))
    return True
    """
    project(pytester, hook("pytest_runtestloop(session)", loop))

    # The setup of all tests, then the call of all, and then the teardown: so runs a group of pytest-asyncio-concurrent, which takes
    # its tests out of the session before.
    result = run()
    assert (result.ret, result.errors) == (pytest.ExitCode.USAGE_ERROR, [early(B1, "setup")])
    assert ([report[:2] for report in result.reports], ran(pytester)) == ([(A1, "setup"), (A2, "setup")], [])


#: Ways of a plugin to run the tests of test_a.py, and the phases that it reports: without the hook, as pytest-asyncio-concurrent does
#: with those that it runs together; so, but with no report of the teardown, or with none, by itself or before the test after them in
#: the hook of that one; with the hook, but without a report, or without the phases of pytest; and with that next test inside the hook
#: of the last one, once that is torn down.
OF_A = 'item.path.name == "test_a.py"'
NO_TEARDOWN = """
for report in runtestprotocol(item, nextitem=None, log=False)[:-1]:
    item.ihook.pytest_runtest_logreport(report=report)
"""


def in_the_hook_of_b1(way: str) -> str:
    """A run loop that passes over the tests of test_a.py, and a hook that runs them in this way before test_b1, in the hook of that one."""
    return hook("pytest_runtestloop(session)", f"""
    for item in session.items:
        if not {OF_A}:
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
    return True
    """) + hook("pytest_runtest_protocol(item)", f"""
    if item.name == "test_b1":
        for item in [item for item in item.session.items if {OF_A}]:
{textwrap.indent(textwrap.dedent(way).strip(), " " * 12)}
    return (yield)
    """, "wrapper=True")


ITS_WAY = {
    "without the hook": (outside(OUTSIDE["each report as it comes"][0], which=OF_A), ("setup", "call", "teardown")),
    "without the hook and a report of the teardown": (outside(NO_TEARDOWN, which=OF_A), ("setup", "call")),
    "without the hook and a report": (outside(OUTSIDE["no report"][0], which=OF_A), ()),
    "in the hook of the next test, without a report of the teardown": (in_the_hook_of_b1(NO_TEARDOWN), ("setup", "call")),
    "without a report": (hook("pytest_runtest_protocol(item, nextitem)", f"""
    if {OF_A}:
        runtestprotocol(item, nextitem=nextitem, log=False)
        return True
    """), ()),
    "without the phases of pytest": (hook("pytest_runtest_protocol(item)", f"""
    if {OF_A}:
        item.obj()
        return True
    """), ()),
    "with the next test in the hook of the last one": (hook("pytest_runtest_protocol(item, nextitem)", f"""
    result = yield
    if {OF_A} and nextitem.path.name == "test_b.py":
        nextitem.ihook.pytest_runtest_protocol(item=nextitem, nextitem=None)
    return result
    """, "wrapper=True"), ("setup", "call", "teardown")),
}


@pytest.mark.parametrize("way", list(ITS_WAY))
def test_test_that_a_plugin_runs_in_a_way_of_its_own_is_over_when_it_has_run(pytester, run, way):
    conftest, _ = ITS_WAY[way]
    project(pytester, conftest)

    result = run()
    assert (result.ret, result.errors, ran(pytester)) == (pytest.ExitCode.OK, [], names(TESTS))


#: What stands above test_a1, so that it does not pass, and the phase that fails.
NOT_PASSED = {
    "skipped": ('@pytest.mark.skip(reason="not here")', None),
    "failed in its setup": ("@pytest.fixture(autouse=True)\ndef gone():\n    assert False\n\n", "setup"),
    "failed in its teardown": ("@pytest.fixture(autouse=True)\ndef gone():\n    yield\n    assert False\n\n", "teardown"),
}


@pytest.mark.parametrize("why", list(NOT_PASSED))
@pytest.mark.parametrize("way", list(ITS_WAY))
def test_test_that_does_not_pass_is_over_as_well(pytester, run, way, why):
    (conftest, reported), (above, fails) = ITS_WAY[way], NOT_PASSED[why]
    project(pytester, conftest, test_a=module("test_a1", wave="setup").replace("def ", f"{above}\ndef "))

    # Whether the tests after it run or are skipped, they start.  A failure that is not reported counts for nothing.
    result = run()
    assert result.ret == (pytest.ExitCode.TESTS_FAILED if fails in reported else pytest.ExitCode.OK)
    assert (result.errors, {A1, *result.outcomes}) == ([], {*TESTS} - {A2})


def test_test_of_a_group_that_is_stopped_is_over_as_well(pytester, run):
    project(pytester, ITS_WAY["with the next test in the hook of the last one"][0], fails="test_a1", stops=True)

    result = run()
    assert (result.ret, result.errors, {*result.outcomes}) == (pytest.ExitCode.TESTS_FAILED, [], {*TESTS})
    assert result.skip_reasons[A2] == f"group 'test_a.py' is stopped: {A1} failed"


#: Reports a result that a plugin has of a test, without a word of pytest: ``tell`` in the conftest file.
TELLS = '''

def tell(item, when, outcome):
    item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
    why = {"passed": None, "failed": "it failed", "skipped": (str(item.path), 1, "Skipped: left out")}[outcome]
    report = pytest.TestReport(item.nodeid, item.location, {}, outcome, why, when)
    item.ihook.pytest_runtest_logreport(report=report)
'''


@pytest.mark.parametrize(
    "when, outcome, over",
    [
        ("call", "passed", True), ("call", "failed", True), ("teardown", "passed", True), ("setup", "skipped", True),
        ("setup", "failed", True), ("setup", "passed", False),
    ],
)
@pytest.mark.parametrize("inside", [False, True], ids=["by itself", "in the hook of the next test"])
def test_test_has_run_once_a_plugin_reports_its_call_its_teardown_or_a_setup_that_did_not_pass(pytester, run, when, outcome, over, inside):
    way = f"tell(item, {when!r}, {outcome!r})"
    project(pytester, TELLS + (in_the_hook_of_b1(way) if inside else outside(way, which=OF_A)))

    # As a plugin does that runs these tests on another machine.
    result = run()
    failed = outcome == "failed"
    assert result.ret == (pytest.ExitCode.USAGE_ERROR if not over else pytest.ExitCode.TESTS_FAILED if failed else pytest.ExitCode.OK)
    assert result.errors == ([] if over else [early(B1, "setup")])
    assert ran(pytester) == ([] if failed or not over else names([B1, B2, C1, C2, D]))


@pytest.mark.parametrize("order", ["[*left, *items]", "[*items, *left]"], ids=["before the others", "after the others"])
@pytest.mark.parametrize("when, outcome", [("setup", "skipped"), ("call", "passed"), ("call", "failed")])
def test_test_that_a_hook_only_reports_does_not_start(pytester, run, when, outcome, order):
    loop = f"""
    left = [item for item in session.items if item.name in ("test_b2", "test_d")]
    session.items = items = [item for item in session.items if item not in left]
    for item in {order}:
        if item in left:
            tell(item, {when!r}, {outcome!r})
        else:
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
    return True
    """
    project(pytester, TELLS + hook("pytest_runtestloop(session)", loop))

    # As a plugin does that leaves tests out, or keeps the results of those for which nothing has changed.
    result = run()
    assert (result.ret, result.errors) == (pytest.ExitCode.TESTS_FAILED if outcome == "failed" else pytest.ExitCode.OK, [])
    assert (result.outcomes[D], ran(pytester)) == (outcome, names([A1, A2, B1, C1, C2]))


@pytest.mark.parametrize("gone", [True, False], ids=["taken out", "left in their places"])
def test_tests_that_a_run_loop_reports_as_left_out_have_run(pytester, run, gone):
    loop = f"""
    for item in session.items[1::2]:
        tell(item, "setup", "skipped")
    items = session.items[::2]
    if {gone}:
        session.items = items
    for item in items:
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
    return True
    """
    project(pytester, TELLS + hook("pytest_runtestloop(session)", loop))

    result = run()
    assert (result.ret, result.errors, ran(pytester)) == (pytest.ExitCode.OK, [], names([A1, B1, C1, D]))


# --------------------------------------------------------------------------------- node ids that change while tests run


def waves(nodeid: str, skip: dict | None = None, *, below: str = "") -> dict:
    """The attribute of a report of this test."""
    return {"wave": TESTS[nodeid], "group": {"kind": "module", "key": below + nodeid.split("::")[0]}, "skip": skip}


BLOCKED = {"kind": "blocked", "cause": {"wave": "setup", "group": None, "test": None}}

SHOW = 'put(item, item.nodeid + " - shown")'
SHOW_ALL = FIRST_TIME + "    for item in items:\n        " + SHOW
#: The hooks that give tests another node id for good, and whether they do so to all of them or to test_a1 alone.
SHOWN = {
    "in pytest_runtest_setup": (hook("pytest_runtest_setup(item)", f"if item.name == 'test_a1':\n    {SHOW}"), False),
    "in a wrapper of it": (hook("pytest_runtest_setup(item)", f"{SHOW}\nreturn (yield)", "wrapper=True"), True),
    "in a wrapper of pytest_runtest_protocol": (
        hook("pytest_runtest_protocol(item)", f"{SHOW}\nreturn (yield)", "wrapper=True"), True
    ),
    "in a tryfirst wrapper of pytest_runtest_protocol": (
        hook("pytest_runtest_protocol(item)", f"{SHOW}\nreturn (yield)", "wrapper=True, tryfirst=True"), True
    ),
    "of all tests when the first one is set up": (hook("pytest_runtest_setup(item)", SHOW_ALL, "tryfirst=True"), True),
    "of all tests, others with the same node ids since the end of the collection": (
        at_the_end("items[:] = [another(item) for item in items]")
        + hook("pytest_runtest_setup(item)", SHOW_ALL, "tryfirst=True"),
        True,
    ),
    "of all tests when the first one is set up, others with the same node ids since the run loop began": (
        hook("pytest_runtestloop(session)", "session.items[:] = [another(item) for item in session.items]")
        + hook("pytest_runtest_setup(item)", SHOW_ALL, "tryfirst=True"),
        True,
    ),
    "of all tests in a tryfirst wrapper around the first, others with the same node ids since the loop": (
        hook("pytest_runtestloop(session)", "session.items[:] = [another(item) for item in session.items]")
        + hook("pytest_runtest_protocol(item)", f"{SHOW_ALL}\nreturn (yield)", "wrapper=True, tryfirst=True"),
        True,
    ),
    "of each test, others with the same node ids since the setup of the first one": (
        hook(
            "pytest_runtest_setup(item)",
            f"{FIRST_TIME}    items[:] = [one if one is item else another(one) for one in items]\n{SHOW}",
            "tryfirst=True",
        ),
        True,
    ),
}


@BOTH
@pytest.mark.parametrize("place", list(SHOWN))
def test_failure_of_a_test_with_another_node_id_counts_for_its_own_wave_and_group(pytester, run, place):
    conftest, every = SHOWN[place]
    # pytest registers the conftest file late, so its tryfirst hooks come before those that other plugins register before.
    project(pytester, conftest, fails="test_a1", stops=True, below="sub")

    result = run()
    shown = {nodeid: f"sub/{nodeid} - shown" if every or nodeid == A1 else f"sub/{nodeid}" for nodeid in TESTS}
    assert result.outcomes == {shown[nodeid]: "failed" if nodeid == A1 else "skipped" for nodeid in TESTS}
    assert result.skip_reasons == {
        shown[A2]: f"group 'sub/test_a.py' is stopped: sub/{A1} failed",
        **{shown[nodeid]: f"wave {wave!r} is blocked: wave 'setup' failed" for nodeid, wave in TESTS.items() if wave != "setup"},
    }
    stopped = {"kind": "stopped", "cause": {**waves(A1, below="sub/"), "test": f"sub/{A1}"}}
    del stopped["cause"]["skip"]
    for nodeid in TESTS:
        phases = {when: attribute for (reported, when), attribute in result.attributes.items() if reported == shown[nodeid]}
        assert phases.pop("setup") == waves(nodeid, {A1: None, A2: stopped}.get(nodeid, BLOCKED), below="sub/")
        assert list(phases.values()) == [waves(nodeid, below="sub/")] * len(phases)


#: The node id that test_a1 has while it runs, and whether it gets its own back before pytest makes the report of its teardown.
OTHER_IDS = {
    "of a test of the next wave": (B1, False),
    "of the test of the last wave": (D, False),
    "of a test of the next wave, until it is torn down": (B1, True),
}


@BOTH
@pytest.mark.parametrize("other", list(OTHER_IDS))
def test_failure_of_a_test_with_the_node_id_of_another_counts_for_its_own_wave(pytester, run, other):
    nodeid, back = OTHER_IDS[other]
    conftest = hook("pytest_runtest_setup(item)", f"if item.name == 'test_a1':\n    put(item, '{nodeid}')")
    if back:
        body = f"result = yield\nif item.name == 'test_a1':\n    put(item, '{A1}')\nreturn result"
        conftest += hook("pytest_runtest_teardown(item)", body, "wrapper=True")
    project(pytester, conftest, fails="test_a1")

    result = run()
    assert [report for report in result.reports if report[0] in (A1, nodeid)] == [
        (nodeid, "setup", "passed", waves(A1)),
        (nodeid, "call", "failed", waves(A1)),
        (A1 if back else nodeid, "teardown", "passed", waves(A1)),
        (nodeid, "setup", "skipped", waves(nodeid, BLOCKED)),
        (nodeid, "teardown", "passed", waves(nodeid)),
    ]
    assert ran(pytester) == names([A1, A2])


def test_report_that_is_logged_late_keeps_the_attribute_of_its_test(pytester, run):
    # test_a1 has its own node id again when its reports are logged, all at the end, as by a plugin that can run it again.
    conftest = RERUNS.replace("again = attempt == 1 and", "again = False and")
    conftest += hook("pytest_runtest_setup(item)", f"if item.name == 'test_a1':\n    put(item, '{B1}')")
    body = f"result = yield\nif item.name == 'test_a1':\n    put(item, '{A1}')\nreturn result"
    project(pytester, conftest + hook("pytest_runtest_teardown(item)", body, "wrapper=True"), fails="test_a1")

    # Only the attribute: the failure counts for test_b1, whose node id the report has (a limit, open item 28).
    assert (B1, "call", "failed", waves(A1)) in run().reports


@BOTH
@pytest.mark.parametrize("passes", [False, True], ids=["fails again", "passes then"])
def test_test_with_another_node_id_that_is_run_again(pytester, run, passes):
    test_a = module("test_a1", "test_a2", wave="setup", stops=True).replace(
        "    assert True", '    with open("attempts", "a+") as file:\n        file.write("x")\n    assert ' + (
            'pathlib.Path("attempts").stat().st_size > 1' if passes else "False"
        ), 1
    )
    conftest = RERUNS + hook("pytest_runtest_setup(item)", f"if item.name == 'test_a1' and 'shown' not in item.nodeid:\n    {SHOW}")
    project(pytester, conftest, test_a=test_a)

    result = run()
    shown = f"{A1} - shown"
    assert result.outcomes.pop(shown).split(", ")[-1] == ("passed" if passes else "failed")
    assert [report[2] for report in result.reports if report[:2] == (shown, "call")] == ["rerun", "passed" if passes else "failed"]
    assert set(outcome for nodeid, outcome in result.outcomes.items() if nodeid != shown) == {"passed" if passes else "skipped"}


#: A fixture that gives the test another node id for a while and then its own back, as schemathesis does for each operation.
SHOWN_FOR_A_WHILE = '''

@pytest.fixture
def shown(request):
    @contextlib.contextmanager
    def shown(name):
        own = request.node.nodeid
        put(request.node, f"{own}[{name}]")
        yield
        put(request.node, own)

    return shown
'''


def with_subtests(assertion: str, *, last: str = "pass") -> str:
    """test_a.py with two subtests in test_a1, one for each operation, each with a node id of its own while it runs."""
    test_a1 = f'''
SEEN = []


def test_a1(shown, subtests):
    SEEN.append(1)
    for name in ("orders", "users"):
        with shown(name), subtests.test(name):
            {assertion}
    {last}
'''
    text = module("test_a2", wave="setup", stops=True)
    return text.replace("\n\n\ndef test_a2", f"\n{test_a1}\n\ndef test_a2")


@BOTH
def test_failed_subtest_with_another_node_id_counts_for_the_wave_and_the_group_of_its_test(pytester, run):
    project(pytester, SHOWN_FOR_A_WHILE, test_a=with_subtests('assert name != "orders"'))

    result = run()
    assert result.outcomes[f"{A1}[orders]"] == "failed"
    assert result.attributes[f"{A1}[orders]", "call"] == waves(A1)
    assert result.skip_reasons[A2] == f"group 'test_a.py' is stopped: {A1} failed"
    assert {result.outcomes[nodeid] for nodeid in (B1, B2, C1, C2, D)} == {"skipped"}


@BOTH
@pytest.mark.parametrize(
    "started", [None, "services::check", B1], ids=["alone", "with a check of a plugin that starts after it", "with another test"]
)
def test_failed_subtest_with_another_node_id_is_taken_back_when_its_test_is_run_again(pytester, run, started):
    test_a = with_subtests("assert len(SEEN) > 1", last="assert len(SEEN) > 1")
    conftest = SHOWN_FOR_A_WHILE + RERUNS
    if started is not None:
        # The start of something else, a test or not, is none of the test that runs, whose failures it would close.
        body = f'item.ihook.pytest_runtest_logstart(nodeid="{started}", location=("services", 0, "check"))'
        conftest += hook("pytest_runtest_teardown(item)", f"if item.name == 'test_a1':\n    {body}")
    project(pytester, conftest, test_a=test_a)

    result = run()
    assert [report[2] for report in result.reports if report[0] == f"{A1}[orders]"] == ["failed", "passed"]
    assert {result.outcomes[nodeid] for nodeid in (A2, B1, B2, C1, C2, D)} == {"passed"}


# ------------------------------------------------------------------------------------------------- crashes and -x


def test_worker_that_crashes_while_its_test_has_another_node_id(pytester, run):
    test_a = with_subtests('assert name != "orders"', last="with shown('users'):\n        os._exit(1)")
    project(pytester, SHOWN_FOR_A_WHILE, test_a=test_a.replace("import pathlib", "import os\nimport pathlib", 1))

    # The crash is a failure of test_a1, and the first one of its group is a failure of the same test, so it is reported.
    result = run("-n", "2")
    assert result.outcomes[A1] == "failed"
    assert result.attributes[A1, "???"] == waves(A1)
    assert result.collection_errors == []


@pytest.mark.parametrize("named", ["by pytest-xdist", "by a plugin"])
def test_worker_that_crashes_in_a_test_that_got_another_node_id_before_its_start(pytester, run, named):
    test_a = module("test_a1", "test_a2", wave="setup").replace("assert True", "__import__('os')._exit(1)", 1)
    conftest = hook("pytest_runtest_protocol(item)", f"if item.name == 'test_a1':\n    {SHOW}\nreturn (yield)", "wrapper=True")
    if named == "by a plugin":
        body = 'report.nodeid += " (crashed)"'
        conftest += hook("pytest_handlecrashitem(crashitem, report, sched)", body, "optionalhook=True")
    project(pytester, conftest, test_a=test_a)

    # The controller hears of the start by the other node id.  It knows the test by the first report of it, that of the setup.
    result = run("-n", "2")
    assert (result.ret, result.collection_errors) == (pytest.ExitCode.TESTS_FAILED, [])
    crashed = A1 if named == "by pytest-xdist" else f"{A1} (crashed)"
    assert result.outcomes[crashed] == "failed"
    assert result.attributes[crashed, "???"] == waves(A1)


def test_worker_leaves_out_a_test_with_another_node_id_that_has_no_verdict(pytester, run):
    conftest = hook("pytest_runtest_protocol(item)", f"if item.name == 'test_b1':\n    {SHOW}\nreturn (yield)", "wrapper=True")
    project(pytester, conftest, fails="test_a1", test_a=module("test_a1", wave="setup", fails="test_a1"))

    # With -x, pytest-xdist ends the run at the failure.  The workers get their next tests, test_b1 among them, without a next
    # one, and no verdict for wave main ever comes: they leave these out, and do not fail them.
    result = run("-n", "2", "-x")
    assert (result.ret, result.outcomes) == (pytest.ExitCode.INTERRUPTED, {A1: "failed"})
    assert result.collection_errors == []


def test_test_with_another_node_id_that_a_worker_leaves_out_is_named_as_it_was_collected(pytester, run):
    conftest = hook("pytest_runtest_protocol(item)", f"{SHOW}\nreturn (yield)", "wrapper=True")
    body = "from xdist.scheduler import LoadScheduling\nreturn LoadScheduling(config, log)"
    project(pytester, conftest + hook("pytest_xdist_make_scheduler(config, log)", body, "tryfirst=True, optionalhook=True"))

    # No wave gets a verdict in a run with the scheduler of another hook, so the worker leaves out its last test.
    result = run("-n", "1")
    assert result.collection_errors == ["gw0"]
    result.stdout.fnmatch_lines([f"worker gw0 did not run {D}: it did not find the verdict for wave 'late' in *"])


# -------------------------------------------------------------------------------------- reports that a plugin makes

LEAK = '''
report = pytest.TestReport(item.nodeid, item.location, {}, "failed", "a connection is still open", "teardown")
item.ihook.pytest_runtest_logreport(report=report)
'''


@BOTH
@pytest.mark.parametrize("options", ["wrapper=True", "wrapper=True, tryfirst=True"], ids=["a wrapper", "a tryfirst wrapper"])
def test_report_that_a_plugin_makes_once_the_test_is_over_counts_for_it(pytester, run, options):
    conftest = hook("pytest_runtest_setup(item)", f"if item.name == 'test_a1':\n    {SHOW}") + SEES
    body = f"result = yield\nif item.name == 'test_a1':\n{textwrap.indent(LEAK, '    ')}\nreturn result"
    project(pytester, conftest + hook("pytest_runtest_protocol(item)", body, options), stops=True, below="sub")

    result = run()
    shown = f"sub/{A1} - shown"
    assert [report for report in result.reports if report[0] == shown] == [
        (shown, "setup", "passed", waves(A1, below="sub/")),
        (shown, "call", "passed", waves(A1, below="sub/")),
        (shown, "teardown", "passed", waves(A1, below="sub/")),
        (shown, "teardown", "failed", waves(A1, below="sub/")),
    ]
    assert result.skip_reasons[f"sub/{A2}"] == f"group 'sub/test_a.py' is stopped: sub/{A1} failed"
    assert {result.outcomes[f"sub/{nodeid}"] for nodeid in (B1, B2, C1, C2, D)} == {"skipped"}
    # The attribute is there before any other hook sees the report.
    assert [line for line in seen(pytester) if line.startswith(shown)] == [
        f"{shown} {when} setup None" for when in ("setup", "call", "teardown", "teardown")
    ]


@BOTH
@pytest.mark.parametrize("options", ["wrapper=True", "wrapper=True, tryfirst=True"], ids=["a wrapper", "a tryfirst wrapper"])
def test_report_that_a_plugin_makes_anew_gets_the_attribute(pytester, run, options):
    fields = ("nodeid", "location", "keywords", "outcome", "longrepr", "when")
    # The dicts of each report are its own: what the plugin does with those of the first one changes nothing in the other.
    body = f"report = yield\nif report.waves['skip']:\n    report.waves['skip'].clear()\n"
    body += f"return pytest.TestReport({', '.join(f'report.{field}' for field in fields)})"
    project(pytester, hook("pytest_runtest_makereport(item, call)", body, options) + SEES, fails="test_a1", stops=True)

    result = run()
    stopped = {"kind": "stopped", "cause": {"wave": "setup", "group": waves(A1)["group"], "test": A1}}
    skips = {A2: stopped, **dict.fromkeys([nodeid for nodeid, wave in TESTS.items() if wave != "setup"], BLOCKED)}
    assert result.attributes == {
        (nodeid, when): waves(nodeid, skips.get(nodeid) if when == "setup" else None)
        for nodeid in TESTS
        for when in (("setup", "call", "teardown") if nodeid == A1 else ("setup", "teardown"))
    }
    assert sorted(seen(pytester)) == sorted(
        f"{nodeid} {when} {attribute['wave']} {attribute['skip'] and attribute['skip']['kind']}"
        for (nodeid, when), attribute in result.attributes.items()
    )


@BOTH
def test_outcome_that_a_hook_changes_before_the_report_is_logged_counts(pytester, run):
    body = 'if report.failed:\n    report.outcome, report.longrepr = "skipped", ("test_a.py", 1, "Skipped: a known bug")'
    project(pytester, hook("pytest_runtest_logreport(report)", body, "tryfirst=True"), fails="test_a1", stops=True)

    result = run()
    # In one process pytest has counted the failure before the hook of the conftest file changes the report.
    assert result.ret == (pytest.ExitCode.OK if run.parallel else pytest.ExitCode.TESTS_FAILED)
    assert result.outcomes == {nodeid: "skipped" if nodeid == A1 else "passed" for nodeid in TESTS}


def test_report_whose_node_id_a_hook_changes_counts_for_the_test_that_runs(pytester, run):
    body = 'report = yield\nreport.nodeid += " - shown"\nreturn report'
    project(pytester, hook("pytest_runtest_makereport(item, call)", body, "wrapper=True"), fails="test_a1", stops=True)

    # In a parallel run it ends the run by pytest-xdist, which looks at the node id of each report (a limit, open item 28).
    result = run()
    assert result.outcomes == {f"{nodeid} - shown": "failed" if nodeid == A1 else "skipped" for nodeid in TESTS}


def test_report_of_a_test_that_does_not_run_counts_for_that_test(pytester, run):
    body = '''
    if item.name == "test_a1":
        call = pytest.CallInfo.from_call(lambda: 1 / 0, "call")
        item.ihook.pytest_runtest_logreport(report=pytest.TestReport.from_item_and_call(named(item.session, "test_b1"), call))
    '''
    project(pytester, SEES + hook("pytest_runtest_teardown(item)", body, "trylast=True"))

    # A plugin makes a failed report of test_b1 while test_a1 runs.  So the wave main fails, and not the wave setup.
    result = run()
    assert result.outcomes == {**dict.fromkeys(TESTS, "passed"), B1: "failed, passed", D: "skipped"}
    assert result.skip_reasons == {D: "wave 'late' is blocked: wave 'main' failed"}
    assert result.reports[2] == (B1, "call", "failed", waves(B1))
    assert seen(pytester)[2] == f"{B1} call main None"


def test_failed_report_of_the_test_before_stops_the_test_that_is_about_to_run(pytester, run):
    body = '''
    if item.name == "test_a2":
        call = pytest.CallInfo.from_call(lambda: 1 / 0, "teardown")
        item.ihook.pytest_runtest_logreport(report=pytest.TestReport.from_item_and_call(named(item.session, "test_a1"), call))
    return (yield)
    '''
    project(pytester, hook("pytest_runtest_protocol(item)", body, "wrapper=True"), stops=True)

    # The failure is one of test_a1, which has passed, and not of test_a2, which runs by then and is not set up yet.
    result = run()
    assert (result.outcomes[A1], result.outcomes[A2]) == ("passed, error", "skipped")
    assert result.skip_reasons[A2] == f"group 'test_a.py' is stopped: {A1} failed"


def test_report_of_a_test_that_comes_once_all_tests_have_run_gets_the_attribute(pytester, run):
    body = '''
    call = pytest.CallInfo.from_call(lambda: 1 / 0, "teardown")
    report = pytest.TestReport.from_item_and_call(named(session, "test_a2"), call)
    session.config.hook.pytest_runtest_logreport(report=report)
    '''
    project(pytester, hook("pytest_sessionfinish(session)", body))

    assert run().reports[-1] == (A2, "teardown", "failed", waves(A2))


def test_tests_that_a_plugin_runs_without_the_hook_for_it_block_and_stop_as_all_others(pytester, run):
    body = """
    for item, nextitem in zip(session.items, [*session.items[1:], None]):
        item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
        runtestprotocol(item, nextitem=nextitem)
        item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
    return True
    """
    project(pytester, hook("pytest_runtestloop(session)", body), fails="test_a1", stops=True)

    # As pytest-asyncio-concurrent does with tests that it runs together.  pytest-waves does not know then which test runs, so it
    # goes by the node ids.
    result = run()
    assert result.outcomes == {nodeid: "failed" if nodeid == A1 else "skipped" for nodeid in TESTS}
    assert result.skip_reasons[A2] == f"group 'test_a.py' is stopped: {A1} failed"
    assert result.skip_reasons[B1] == "wave 'main' is blocked: wave 'setup' failed"
    assert {nodeid: attribute["wave"] for (nodeid, _), attribute in result.attributes.items()} == TESTS


class Outside:
    """Logs a report of its own in the process of the run, of something that is no test: in a parallel run that is the controller."""

    def __init__(self, when: str, outcome: str = "failed", nodeid: str = "services::check") -> None:
        self._when, self._outcome, self._nodeid = when, outcome, nodeid

    def pytest_configure(self, config: pytest.Config) -> None:
        self._config = config

    def _log(self, when: str) -> None:
        if when == self._when:
            report = pytest.TestReport(self._nodeid, ("services", 0, "check"), {}, self._outcome, None, "call")
            self._config.hook.pytest_runtest_logreport(report=report)

    def pytest_runtest_logstart(self) -> None:
        self._log("when a test starts")

    def pytest_runtest_logfinish(self) -> None:
        self._log("when a test has ended")

    @pytest.hookimpl(wrapper=True)
    def pytest_runtestloop(self) -> object:
        result = yield
        self._log("after the last test")
        return result

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodeready(self) -> None:
        self._log("before the workers have sent their tests")


@BOTH
@pytest.mark.parametrize("when", ["when a test starts", "when a test has ended", "after the last test"])
def test_report_of_something_that_is_no_test_counts_for_none(pytester, run, when):
    project(pytester, "")

    result = run(plugins=[Outside(when)])
    logged = 1 if when == "after the last test" else len(TESTS)
    assert result.outcomes == {**dict.fromkeys(TESTS, "passed"), "services::check": ", ".join(["failed"] * logged)}
    assert result.attributes["services::check", "call"] == result.NO_ATTRIBUTE


@BOTH
def test_failed_report_that_a_plugin_makes_in_the_process_of_the_run_counts_for_its_test(pytester, run):
    project(pytester, "")

    result = run(plugins=[Outside("when a test has ended", nodeid=A1)])
    assert (result.outcomes[A1].split(", ")[:2], result.outcomes[A2]) == (["passed", "failed"], "passed")
    assert {result.outcomes[nodeid] for nodeid in (B1, B2, C1, C2, D)} == {"skipped"}


def test_report_that_a_worker_makes_once_its_tests_have_run_is_one_of_the_last_test(pytester, run):
    body = """
    if hasattr(session, "last"):  # not in the controller
        call = pytest.CallInfo.from_call(lambda: 1 / 0, "teardown")
        session.config.hook.pytest_runtest_logreport(report=pytest.TestReport.from_item_and_call(session.last, call))
    """
    project(pytester, hook("pytest_runtest_setup(item)", "item.session.last = item") + hook("pytest_sessionfinish(session)", body))

    # pytest-xdist takes no other report of a worker by then.
    result = run("-n", "1")
    assert (result.ret, result.outcomes) == (pytest.ExitCode.TESTS_FAILED, {**dict.fromkeys(TESTS, "passed"), D: "passed, error"})


@pytest.mark.parametrize("workers", ["1", "2"])
def test_report_that_the_controller_gets_before_the_tests_counts_for_none(pytester, run, workers):
    project(pytester, "")

    result = run("-n", workers, plugins=[Outside("before the workers have sent their tests", "passed")])
    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes == {**dict.fromkeys(TESTS, "passed"), "services::check": ", ".join(["passed"] * int(workers))}


# ------------------------------------------------------------------------------------------------ attempts and copies


@pytest.mark.parametrize(
    "run, nodeid", [("sequential", A1), ("sequential", f"{A1} - shown"), ("sequential", B1), ("parallel", A1)], indirect=["run"],
    ids=["sequential", "sequential, with another node id", "sequential, with that of another test", "parallel"],
)
def test_attempt_that_no_plugin_says_is_run_again_counts(pytester, run, nodeid):
    conftest = '''

    def pytest_runtest_protocol(item, nextitem):
        """Runs test_a1 three times.  Only the failure of the second attempt is reported as run again."""
        if item.name != "test_a1":
            return None
        for attempt in (1, 2, 3):
            item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
            for report in runtestprotocol(item, nextitem=nextitem, log=False):
                if attempt == 2 and report.failed:
                    report.outcome = "rerun"
                item.ihook.pytest_runtest_logreport(report=report)
            item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
        return True
    '''
    test_a = module("test_a1", wave="setup").replace("import pytest\n", "import pytest\n\nSEEN = []\n")
    test_a = test_a.replace("    assert True", "    SEEN.append(1)\n    assert len(SEEN) == 3")
    conftest = textwrap.dedent(conftest)
    if nodeid != A1:
        conftest += hook("pytest_runtest_setup(item)", f"if item.name == 'test_a1':\n    put(item, {nodeid!r})")
    project(pytester, conftest, test_a=test_a)

    # In a parallel run the controller would know the starts of the later attempts by the new node id alone (a limit, open item 28).
    result = run()
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert [report[2] for report in result.reports if report[:2] == (nodeid, "call")] == ["failed", "rerun", "passed"]
    assert {result.outcomes[later] for later in (B1, B2, C1, C2, D) if later != nodeid} == {"skipped"}


@BOTH
@pytest.mark.parametrize("where", ["nowhere", "in pytest_runtest_setup", "in a tryfirst wrapper of pytest_runtest_protocol"])
def test_attempt_of_another_test_with_the_same_node_id_takes_nothing_back(pytester, run, where):
    show = f"if item.name == 'test_a1' and 'shown' not in item.nodeid:\n    {SHOW}\n"
    conftest = {
        "nowhere": "",
        "in pytest_runtest_setup": hook("pytest_runtest_setup(item)", show),
        "in a tryfirst wrapper of pytest_runtest_protocol": hook(
            "pytest_runtest_protocol_around(item)", show + "return (yield)",
            'wrapper=True, tryfirst=True, specname="pytest_runtest_protocol"',
        ),
    }[where]
    test_a = module("test_a1", wave="setup").replace("import pytest\n", "import pytest\n\nSEEN = []\n")
    test_a = test_a.replace("    assert True", "    SEEN.append(1)\n    assert len(SEEN) == 4")
    project(pytester, conftest + RERUNS, test_a=test_a)

    # The file is given twice, so two tests have the node id of test_a1.  The first one fails twice, and the second one passes
    # when it is run again, which takes back its own first failure and nothing of the first test.
    result = run("--keep-duplicates", "test_a.py", "test_a.py", "test_b.py")
    assert [report[2] for report in result.reports if report[1] == "call"] == ["rerun", "failed", "rerun", "passed"]
    assert {result.outcomes[nodeid] for nodeid in (B1, B2)} == {"skipped"}


#: Runs each test twice: once more by itself after all others, as the runner of buildkite-test-collector can do, or at once, in a
#: tryfirst hook as that in which pytest-forked runs a test.  No report says of a failed attempt that its test is run again.
TWICE = {
    "after all others": hook("pytest_runtestloop(session)", """
    for item in session.items * 2:
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=session)
    return True
    """),
    "at once": hook("pytest_runtest_protocol(item, nextitem)", """
    for attempt in "ab":
        item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
        runtestprotocol(item, nextitem=nextitem)
        item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
    return True
    """, "tryfirst=True"),
}
#: A fixture of a module that fails in its teardown.
TORN = '@pytest.fixture(scope="module", autouse=True)\ndef browser():\n    yield\n    assert False\n\n\n'


def in_batches(*batches: str, last: str = "session", calls: int = 1) -> str:
    """A run loop that runs these batches of tests, as the runner of buildkite-test-collector does.

    A batch has the names of its tests without "test_", or it is a file, which is collected only then.  The last test of a batch
    names the session as the next one, so its module is torn down then, or what LAST gives.  Each test comes CALLS times at once.
    """
    return hook("pytest_runtestloop(session)", f"""
    known = {{item.name: item for item in session.items}}
    for batch in {batches}:
        tests = session.perform_collect([batch]) if batch.endswith(".py") else [known[f"test_{{name}}"] for name in batch.split()]
        known.update((item.name, item) for item in tests)
        for item, nextitem in zip(tests, [*tests[1:], {last}]):
            for _ in range({calls}):
                item.config.hook.pytest_runtest_protocol(item=item, nextitem=nextitem)
    return True
    """)


@pytest.mark.parametrize("passes", [False, True], ids=["fails again", "passes then"])
@pytest.mark.parametrize(
    "run, again", [("sequential", "after all others"), ("sequential", "at once"), ("parallel", "at once")], indirect=["run"]
)
def test_stop_does_not_reach_the_failed_test_when_a_plugin_runs_it_once_more(pytester, run, again, passes):
    source = module("test_a1", "test_a2", "test_a3", wave="setup", fails="test_a2", stops=True)
    source = source.replace("import pytest\n", "import pytest\n\nSEEN = []\n")
    source = source.replace("    assert False", f"    SEEN.append(1)\n    assert len(SEEN) == {2 if passes else 3}")
    project(pytester, TWICE[again], test_a=source)

    # The runner of buildkite-test-collector runs a failed test again so.  The stop reaches the other tests, also one that has passed.
    result = run()
    a3, second = "test_a.py::test_a3", "passed" if again == "at once" else "skipped"
    assert {nodeid: result.outcomes[nodeid] for nodeid in (A1, A2, a3)} == {
        A1: f"passed, {second}", A2: f"failed, {'passed' if passes else 'failed'}", a3: "skipped, skipped"
    }
    assert result.skip_reasons[a3] == f"group 'test_a.py' is stopped: {A2} failed"
    assert result.skip_reasons[B1] == "wave 'main' is blocked: wave 'setup' failed"
    assert A2 not in result.skip_reasons and result.attributes[A2, "setup"] == waves(A2)


@pytest.mark.parametrize(
    "fails, batches",
    [
        pytest.param("b2", ["b1 b2 -b3", "-b1 -b2 -b3", "-b1 -b2 -b3"], id="with its group"),
        pytest.param("b1", ["b1 -b2 -b3", "-b1 -b2 -b3", "-b1 -b2 -b3"], id="with its group, the first of it"),
        pytest.param("b3", ["b1 b2 b3", "-b1 -b2 -b3", "-b1 -b2 -b3"], id="with its group, the last of it"),
        pytest.param("b1", ["b1 -b2 -b3 -b1 -b2 -b3"], id="with its group in one batch"),
        pytest.param("b1", ["b2", "b3", "b1", "-b1 -b2 -b3"], id="with its group, which came one by one"),
        pytest.param("b3", ["b2 b3", "-b1", "test_c.py", "-b1 -b2 -b3"], id="with its group after a later collection"),
        pytest.param("b2", ["b1 b2 -b3", "b2", "b2", "-b1 -b2 -b3", "b2"], id="by itself"),
        pytest.param("b1", ["b1 -b2 -b3", "b1", "-b1 -b2 -b3", "b1"], id="by itself, the first of its group"),
        pytest.param("b3", ["b1 b2 b3", "b3", "-b1 -b2 -b3", "b3"], id="by itself, the last of its group"),
        pytest.param("b1", ["b1 -b2 -b3", "b1 b1"], id="by itself twice in a batch"),
        pytest.param("b3", ["b1 b2 b3", "-b1 -b2", "b3"], id="by itself right after the others"),
        pytest.param("b3", ["b1 b2 b3", "-b1 b3", "-b2 b3"], id="with one of the two before it"),
        pytest.param("b3", ["b1 b2 b3", "a1 -b2 b3"], id="with one of the two before it, after one of another group"),
        pytest.param("b1", ["b1 -b2 -b3", "b1 -b3"], id="with one after it, but not the next one"),
        pytest.param("b2", ["b1 b2 -b3", "-b1 b2", "b2 -b3"], id="with the one before it or the one after it"),
        pytest.param("b2", ["b1 b2 -b3", "-b1 b2 a1"], id="with the one before it, before one of another group"),
        pytest.param("b2", ["b2 -b3", "-b1 b2 -b3", "-b1 -b2 -b3"], id="after one that is new"),
        pytest.param("b3", ["b3", "-b1 -b2 b3", "-b1 -b2 -b3"], id="after others that are new"),
        pytest.param("b1", ["b1 -b2", "b1 -b2 -b3", "-b1 -b2 -b3"], id="before others of which the last one is new"),
    ],
)
def test_failed_test_of_a_group_that_stops_is_skipped_only_when_its_whole_group_comes_once_more(pytester, run, fails, batches):
    test_b = module("test_b1", "test_b2", "test_b3", fails=f"test_{fails}", stops=True)
    project(pytester, in_batches("a1 a2", *(batch.replace("-", "") for batch in batches)), stops=True, test_b=test_b)

    # A batch names its tests in the order in which they come, with a "-" before each one that the stop has to skip.
    result = run("test_a.py", "test_b.py")
    group = {"kind": "module", "key": "test_b.py"}
    stopped = {"kind": "stopped", "cause": {"wave": "main", "group": group, "test": f"test_b.py::test_{fails}"}}
    names = [name for batch in batches for name in batch.split() if "b" in name]
    assert [report for report in result.reports if report[1] == "setup" and report[0].startswith("test_b.py")] == [
        (f"test_b.py::test_{name[-2:]}", "setup", *(("skipped", waves(B1, stopped)) if name[0] == "-" else ("passed", waves(B1))))
        for name in names
    ]


@pytest.mark.parametrize(
    "fails, again, setup",
    [("c2", "b1 b2 c1 c2", "skipped"), ("c2", "c1 c2", "passed"), ("b2", "b1 b2", "passed")],
    ids=["both files", "the second file", "the first file, whose last test failed"],
)
def test_stop_reaches_a_failed_test_only_with_all_files_of_its_group_where_each_was_collected_by_itself(
    pytester, run, fails, again, setup
):
    b, c = (module(*names, fails=f"test_{fails}", stops=True).replace('by="module"', '"x"') for names in (
        ("test_b1", "test_b2"), ("test_c1", "test_c2")
    ))
    project(pytester, in_batches("test_b.py", "test_c.py", again), test_b=b, test_c=c)

    result = run("test_a.py")
    nodeid = f"test_{fails[0]}.py::test_{fails}"
    assert result.attributes[nodeid, "setup"]["group"] == {"kind": "name", "key": "x"}
    assert [report[2] for report in result.reports if report[:2] == (nodeid, "setup")] == ["passed", setup]


def test_stop_reaches_a_failed_test_with_its_whole_group_in_the_order_that_a_hook_has_given_it(pytester, run):
    reverse = hook("pytest_collection_modifyitems(items)", "items.reverse()")
    project(pytester, reverse + in_batches("b2 b1", "b2 b1"), fails="test_b2", stops=True)

    # Neither the names of the tests nor their places in the file say which one is the first of the group.
    result = run("test_b.py")
    assert [report[2] for report in result.reports if report[:2] == (B2, "setup")] == ["passed", "skipped"]


def test_stop_reaches_a_failed_test_with_its_whole_group_where_a_test_before_that_has_named_the_same_next_one(pytester, run):
    last = 'known["test_b2"] if batch == "c1" else session'
    project(pytester, in_batches("b1 b2", "c1", "b1 b2", last=last), fails="test_b2", stops=True)

    # test_c1 names test_b2, and then test_b1 comes, which names it too.  That is another test, not test_c1 once more.
    result = run("test_b.py", "test_c.py")
    assert [report[2] for report in result.reports if report[:2] == (B2, "setup")] == ["passed", "skipped"]


def test_stop_reaches_a_failed_test_with_its_whole_group_where_two_tests_before_it_have_one_node_id(pytester, run):
    loop = hook("pytest_runtestloop(session)", """
    for item, nextitem in [*zip(session.items, [*session.items[1:], None])] * 2:
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=nextitem)
    return True
    """)
    project(pytester, loop, test_a=module("test_a1", "test_a2", "test_a3", wave="setup", fails="test_a3", stops=True))

    # The file is given after one of its tests, so a second test_a2 stands right before the test that fails.
    result = run("--keep-duplicates", A2, "test_a.py")
    setups = [(report[0].split("::")[1], report[2]) for report in result.reports if report[1] == "setup"]
    assert setups == [(f"test_{name}", outcome) for outcome in ("passed", "skipped") for name in ("a2", "a1", "a2", "a3")]


def test_stop_reaches_a_failed_test_with_its_whole_group_where_the_next_one_is_a_doctest(pytester, run):
    test_a = module("test_a1", wave="setup", stops=True).replace("():\n", '():\n    """\n    >>> 1\n    1\n    """\n')
    project(pytester, in_batches(*["a a.test_a1 a1"] * 2), test_a=f'"""\n>>> 1\n2\n"""\n{test_a}')

    # pytest puts the doctests of the module before its function.  The first one fails, and the next one is a test but no function.
    result = run("--doctest-modules", "test_a.py")
    setups = [(report[0], report[2]) for report in result.reports if report[1] == "setup"]
    names = [f"test_a.py::{name}" for name in ("test_a", "test_a.test_a1", "test_a1")]
    assert setups == [(names[0], "passed"), *((name, "skipped") for name in [*names[1:], *names])]


@pytest.mark.parametrize("wave, kind", [("setup", "name"), ("main", "module")], ids=["of another wave", "of another kind"])
def test_stop_reaches_a_failed_test_with_its_whole_group_where_there_is_another_one_with_the_same_key(pytester, run, wave, kind):
    by_name = '"test_b.py"'
    a = module("test_a1", "test_a2", wave=wave, stops=True).replace('by="module"', by_name)
    b = module("test_b1", "test_b2", fails="test_b2", stops=True).replace('by="module"', by_name if kind == "name" else 'by="module"')
    project(pytester, in_batches("a1 a2", "b1 b2", "b1 b2"), test_a=a, test_b=b)

    result = run("test_a.py", "test_b.py")
    assert result.attributes[A1, "setup"] == {"wave": wave, "group": {"kind": "name", "key": "test_b.py"}, "skip": None}
    assert result.attributes[B2, "teardown"] == {"wave": "main", "group": {"kind": kind, "key": "test_b.py"}, "skip": None}
    assert [report[2] for report in result.reports if report[:2] == (B2, "setup")] == ["passed", "skipped"]


@pytest.mark.parametrize(
    "later, shown, more",
    [([], False, []), (["test_c.py"], False, []), ([], True, []), (["b3"], False, ["test_b3"])],
    ids=["in one collection", "after a later one", "where each test gets another node id", "without a third one, which has none"],
)
def test_stop_does_not_reach_a_failed_test_that_comes_with_tests_that_all_have_a_failed_report(pytester, run, later, shown, more):
    conftest = in_batches("a1 a2", "b1 b2", *later, "b1 b2")
    if shown:
        conftest += hook("pytest_runtest_protocol(item)", f"{SHOW}\nreturn (yield)", "wrapper=True")
    test_b = module("test_b1", "test_b2", *more, fails="test_b1", stops=True).replace("def test_b1", f"{TORN}def test_b1")
    project(pytester, conftest, stops=True, test_b=test_b)

    # The fixture fails when the module is torn down after test_b2, which the stop has skipped.  So a plugin that runs all tests
    # with a failed report once more comes to this one as well.
    result = run("test_a.py", "test_b.py")
    assert [report[2] for report in result.reports if report[0].startswith(B1) and report[1] == "setup"] == ["passed", "passed"]


@pytest.mark.parametrize(
    "names, flaky, when, fails, times",
    [
        pytest.param("a1 a2", "a1", "call", "a2", 2, id="these two alone"),
        pytest.param("a1 a2", "a1", "setup", "a2", 2, id="these two alone, where the setup of the first one failed"),
        pytest.param("a1 a2 a3", "a1", "call", "a2", 1, id="with one after them"),
        pytest.param("a1 a2 a3", "a1", "call", "a3", 1, id="with one between them"),
        pytest.param("a1 a2 a3", "a2", "call", "a3", 1, id="with one before them"),
    ],
)
def test_stop_reaches_a_failed_test_after_one_that_passed_when_it_was_run_again_only_with_another_of_its_group(
    pytester, run, names, flaky, when, fails, times
):
    source = module(*(f"test_{name}" for name in names.split()), wave="setup", fails=f"test_{fails}", stops=True)
    fixture = f"@pytest.fixture\ndef attempt():\n    SEEN.append(1)\n    assert {when == 'call'} or len(SEEN) > 1\n\n\n"
    source = source.replace("import pytest\n", "import pytest\n\nSEEN = []\n")
    source = source.replace(f"def test_{flaky}()", f"{fixture}def test_{flaky}(attempt)")
    source = source.replace(f'{flaky}.ran").touch()\n    assert True', f'{flaky}.ran").touch()\n    assert len(SEEN) > 1')
    project(pytester, RERUNS + in_batches(names, names), test_a=source)

    # A plugin that goes by the failed attempts runs these two tests once more.  With a third one it can only be the whole group.
    result = run("test_a.py")
    phases = (f"test_a.py::test_{flaky}", when), (f"test_a.py::test_{fails}", "call")
    outcomes = [[report[2] for report in result.reports if report[:2] == phase and report[2] != "skipped"] for phase in phases]
    assert outcomes == [["rerun", "passed"], ["rerun", "failed"] * times]


@pytest.mark.parametrize("fails", ["a1", "a2"], ids=["the first test", "the last test"])
@pytest.mark.parametrize("protocols", [1, 2], ids=["in one protocol", "in two"])
def test_test_that_fails_when_its_group_comes_once_more_is_skipped_only_when_the_group_comes_again(pytester, run, protocols, fails):
    source = module("test_a1", "test_a2", wave="setup", fails=f"test_{fails}", stops=True)
    source = source.replace("import pytest\n", "import pytest\n\nSEEN = []\n")
    source = source.replace("    assert False", f"    SEEN.append(1)\n    assert len(SEEN) <= {3 - protocols}")
    loop = hook("pytest_runtestloop(session)", """
    for item, nextitem in [*zip(session.items, [*session.items[1:], None])] * 3:
        failed = session.testsfailed
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=nextitem)
        if session.testsfailed > failed:
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=nextitem)
    return True
    """)
    project(pytester, TWICE["at once"] + in_batches(*["a1 a2"] * 3) if protocols == 1 else loop, test_a=source)

    # All tests come three times, and the test fails from the second time on.  One plugin runs each test twice at once, the other
    # one that has failed.
    result = run()
    assert result.outcomes[f"test_a.py::test_{fails}"] == (
        "passed, passed, failed, failed, skipped, skipped" if protocols == 1 else "passed, failed, failed, skipped"
    )


def test_stop_reaches_a_failed_test_that_comes_once_more_with_its_group_where_each_test_gets_another_node_id(pytester, run):
    conftest = in_batches("a1 a2", "a1 a2") + hook("pytest_runtest_protocol(item)", f"{SHOW}\nreturn (yield)", "wrapper=True")
    project(pytester, conftest, fails="test_a1", stops=True)

    # pytest-loop 1.0.13 gives each test another node id right before it starts it, so the next test still has that of its last turn.
    result = run()
    setups = [report[2] for report in result.reports if report[0].startswith(A1) and report[1] == "setup"]
    assert setups == ["passed", "skipped"]


@pytest.mark.parametrize("calls", [1, 2], ids=["once each", "twice each at once"])
def test_stop_reaches_a_failed_test_when_a_run_of_one_group_comes_again_and_its_last_test_names_the_first(pytester, run, calls):
    project(pytester, in_batches("a1 a2", "a1 a2", last="tests[0]", calls=calls), fails="test_a2", stops=True)

    # pytest-run-parallel and pytest-loop 2.0.4 repeat the list so.  A row ends when test_a1 comes again, not when it is named, and
    # not when a test comes again at once.
    result = run("test_a.py")
    assert [report[2] for report in result.reports if report[:2] == (A2, "setup")] == ["passed"] * calls + ["skipped"] * calls


@pytest.mark.parametrize("last", ["False", 'type("End", (), {"listchain": lambda end: [session]})()'], ids=["False", "with a chain alone"])
def test_what_a_plugin_names_in_place_of_a_next_test_counts_for_none(pytester, run, last):
    project(pytester, in_batches("a1 a2", "a1", last=last), fails="test_a1", stops=True)

    # pytest takes both: it asks the next one only for listchain(), and only if it counts as true.
    result = run("test_a.py")
    assert [report[2] for report in result.reports if report[:2] == (A1, "call")] == ["failed", "failed"]


@BOTH
@pytest.mark.parametrize("fails", ["assert False", "yield\n    assert False"], ids=["in its setup", "in its teardown"])
def test_stop_does_not_reach_a_test_that_failed_in_its_setup_or_teardown_when_a_plugin_runs_it_once_more(pytester, run, fails):
    source = module("test_a1", "test_a2", wave="setup", stops=True)
    source = source.replace("def test_a1()", f"@pytest.fixture\ndef broken():\n    {fails}\n\n\ndef test_a1(broken)")
    project(pytester, TWICE["at once"], test_a=source)

    result = run()
    assert result.outcomes[A1] == ", ".join(["error"] * 2 if fails == "assert False" else ["passed", "error"] * 2)
    assert result.outcomes[A2] == "skipped, skipped"


@BOTH
def test_stop_reaches_a_test_that_it_has_skipped_and_that_failed_then_in_the_teardown_of_its_module(pytester, run):
    source = module("test_a1", "test_a2", wave="setup", fails="test_a1", stops=True)
    project(pytester, TWICE["at once"], test_a=source.replace("def test_a1", f"{TORN}def test_a1"))

    # The module is torn down after its last test, which the stop has skipped: a failure of a test that did not run.
    result = run()
    assert [report[1:3] for report in result.reports if report[0] == A2] == [
        ("setup", "skipped"), ("teardown", "failed"), ("setup", "skipped"), ("teardown", "passed")
    ]
    assert ran(pytester) == ["test_a1"]


def test_setup_report_has_a_skip_only_where_the_test_is_skipped(pytester, run):
    project(pytester, TWICE["after all others"], fails="test_a1", stops=True)

    # The file is given twice, so two tests have the node id of test_a1.  The stop skips the second one and not the first.
    result = run("--keep-duplicates", "test_a.py", "test_a.py")
    stopped = {"kind": "stopped", "cause": {"wave": "setup", "group": {"kind": "module", "key": "test_a.py"}, "test": A1}}
    assert [report[1:] for report in result.reports if report[:2] == (A1, "setup")] == [
        ("setup", "passed", waves(A1)), ("setup", "skipped", waves(A1, stopped))
    ] * 2


def test_stop_reaches_a_test_that_failed_only_in_an_attempt_that_was_run_again(pytester, run):
    test_a = with_subtests("assert len(SEEN) > 1", last="assert len(SEEN) > 1").replace("assert True", "assert False")
    project(pytester, SHOWN_FOR_A_WHILE + RERUNS + TWICE["after all others"], test_a=test_a)

    # test_a1 passes when it is run again, and test_a2 fails in both of its attempts.  Then the loop runs both once more: only
    # test_a2 has failed itself, and that is so when the first of its attempts is taken back this time.
    result = run()
    assert [report[2] for report in result.reports if report[:2] == (A1, "call")] == ["rerun", "passed"]
    assert result.skip_reasons[A1] == f"group 'test_a.py' is stopped: {A2} failed"
    assert [report[2] for report in result.reports if report[:2] == (A2, "call")] == ["rerun", "failed", "rerun", "failed"]


def test_stop_does_not_reach_a_failed_test_whose_report_has_another_node_id_when_a_plugin_runs_it_once_more(pytester, run):
    body = 'report = yield\nreport.nodeid += " - shown"\nreturn report'
    conftest = TWICE["at once"] + hook("pytest_runtest_makereport(item, call)", body, "wrapper=True")
    project(pytester, conftest, fails="test_a1", stops=True)

    result = run()
    assert (result.ret, result.outcomes[f"{A1} - shown"]) == (pytest.ExitCode.TESTS_FAILED, "failed, failed")


@BOTH
def test_stop_reaches_a_test_of_its_group_that_has_the_node_id_of_a_test_of_another(pytester, run):
    body = f"if item.name == 'test_a2':\n    put(item, '{B1}')\nreturn (yield)"
    project(pytester, hook("pytest_runtest_protocol(item)", body, "wrapper=True"), fails="test_a1", stops=True)

    result = run()
    setups = [report for report in result.reports if report[:2] == (B1, "setup")]
    kinds = [(outcome, attribute["skip"] and attribute["skip"]["kind"]) for _, _, outcome, attribute in setups]
    assert kinds == [("skipped", "stopped"), ("skipped", "blocked")]  # test_a2, and then test_b1 itself
    assert (result.ret, ran(pytester)) == (pytest.ExitCode.TESTS_FAILED, ["test_a1"])


@pytest.mark.parametrize("raises", [False, True], ids=["ends", "raises"])
def test_test_goes_on_after_one_that_a_plugin_runs_inside_it(pytester, run, raises):
    body = f"""
    if item.name == "test_b1":
        item.session.inside = {raises}
        with contextlib.suppress(LookupError):
            item.ihook.pytest_runtest_protocol(item=item.session.items[0], nextitem=item)
        item.session.inside = False
    return (yield)
    """
    conftest = hook("pytest_runtest_protocol(item)", body, "wrapper=True")
    conftest += hook("pytest_runtest_setup(item)", f"if item.name == 'test_b1':\n    {SHOW}")
    body = "result = yield\nif getattr(item.session, 'inside', False):\n    raise LookupError\nreturn result"
    conftest += hook("pytest_runtest_protocol_inside(item)", body, 'wrapper=True, specname="pytest_runtest_protocol"')
    project(pytester, conftest, fails="test_b1", stops=True)

    # test_a1 runs once more before test_b1 is set up, inside its protocol.  The failure after that is one of test_b1.
    result = run()
    assert (result.outcomes[A1], result.outcomes[f"{B1} - shown"]) == ("passed, passed", "failed")
    assert result.skip_reasons == {
        B2: f"group 'test_b.py' is stopped: {B1} failed", D: "wave 'late' is blocked: wave 'main' failed"
    }


def test_report_of_a_test_that_a_plugin_runs_inside_another_counts_for_the_inner_one(pytester, run):
    body = """
    if item.name == "test_b1":
        inner = named(item.session, "test_c1")
        put(inner, inner.nodeid + " - shown")
        item.ihook.pytest_runtest_protocol(item=inner, nextitem=item)
    return (yield)
    """
    project(pytester, hook("pytest_runtest_protocol(item)", body, "wrapper=True"), fails="test_c1", stops=True)

    # The failure stops the group of test_c1, and not that of test_b1, inside which it runs.
    result = run()
    assert (result.ret, result.outcomes[f"{C1} - shown"]) == (pytest.ExitCode.TESTS_FAILED, "failed, failed")
    assert {nodeid: result.outcomes[nodeid] for nodeid in (B1, B2, C2)} == {B1: "passed", B2: "passed", C2: "skipped"}
    assert result.skip_reasons[C2] == f"group 'test_c.py' is stopped: {C1} failed"


#: Has the session collect the four modules in two batches and runs the tests of each before it collects the next, as the runner of
#: buildkite-test-collector does.
RUNS_BATCHES = """
for paths in ["test_a.py", "test_b.py"], ["test_c.py", "test_d.py"]:
    session.perform_collect(paths)
    for item in session.items:
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
return True
"""
BATCHES = COLLECTS_NOTHING + hook("pytest_runtestloop(session)", RUNS_BATCHES)


@pytest.mark.parametrize("failed, stopped", [(A1, A2), (C1, C2)], ids=["in the first batch", "in the last batch"])
def test_session_that_collects_its_tests_in_batches_runs_those_of_each_in_their_waves(pytester, run, failed, stopped):
    project(pytester, BATCHES, fails=failed.split("::")[1], stops=True)

    result = run()
    before = list(TESTS)[:list(TESTS).index(failed)]
    assert (result.ret, result.errors) == (pytest.ExitCode.TESTS_FAILED, [])
    assert result.outcomes == {**dict.fromkeys(TESTS, "skipped"), **dict.fromkeys(before, "passed"), failed: "failed"}
    assert result.attributes[stopped, "setup"]["skip"]["kind"] == "stopped"


@pytest.mark.parametrize("batch", [1, 2], ids=["the first", "the second"])
def test_tests_of_each_batch_are_compared_when_its_first_test_starts(pytester, run, batch):
    change = f"session.batch = getattr(session, 'batch', 0) + 1\nif session.batch == {batch}:\n    items.reverse()"
    project(pytester, BATCHES + at_the_end(change))

    result = run()
    assert_error(pytester, result, moved({1: A2, 2: C2}[batch]), *{1: (), 2: (A1, A2, B1, B2)}[batch])


def test_node_id_that_a_hook_changes_in_a_later_collection_is_an_error_when_its_run_loop_begins(pytester, run):
    loop = RUNS_BATCHES.replace("""
    for item in session.items:
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
""", """
    session.config.hook.pytest_runtestloop(session=session)
""")
    loop = f'if hasattr(session, "again"):\n    return None\nsession.again = True\n{loop}'
    conftest = COLLECTS_NOTHING + hook("pytest_runtestloop(session)", loop, "tryfirst=True")
    what, nodeid = NEW["another node id for a test"]
    project(pytester, conftest + at_the_end(f"if items[-1].name == 'test_d':\n    {what}"))

    # The run loop runs the tests of the first two modules, and begins once more for those of the other two.
    assert_error(pytester, run(), unknown(nodeid), A1, A2, B1, B2)


def test_node_id_that_changed_while_the_tests_ran_is_no_error_in_a_second_run_loop(pytester, run):
    loop = """
    if hasattr(session, "again"):
        return None
    session.again = True
    session.config.hook.pytest_runtestloop(session=session)
    session.config.hook.pytest_runtestloop(session=session)
    return True
    """
    shows = hook("pytest_runtest_teardown(item)", f"if item.name == 'test_a1' and 'shown' not in item.nodeid:\n    {SHOW}", "trylast=True")
    project(pytester, hook("pytest_runtestloop(session)", loop, "tryfirst=True") + shows)

    # test_a1 has another node id from the end of its first run on.
    result = run()
    assert (result.ret, result.errors) == (pytest.ExitCode.OK, [])
    assert result.outcomes == {**dict.fromkeys(TESTS, "passed, passed"), A1: "passed", f"{A1} - shown": "passed"}


#: What a hook puts in front of the tests of the last collection: the tests of an earlier one.
EARLIER = {"the tests": "first", "copies of them": "[copy.copy(item) for item in first]", "new tests": "[another(item) for item in first]"}


@pytest.mark.parametrize("name, end", [("pytest_collection", "return True"), ("pytest_runtestloop", "")], ids=["collects", "begins"])
@pytest.mark.parametrize("put", list(EARLIER))
def test_tests_of_an_earlier_collection_put_before_those_of_the_last_one_are_an_error(pytester, run, name, end, put):
    body = f"""
    first = session.perform_collect(["test_c.py", "test_d.py"])
    session.items = {EARLIER[put]} + session.perform_collect(["test_a.py", "test_b.py"])
    {end}
    """
    project(pytester, hook(f"{name}(session)", body, "tryfirst=True"))

    # The wave late would run before the wave setup.
    assert_error(pytester, run(), moved(C1))


@pytest.mark.parametrize("name, end", [("pytest_collection", "return True"), ("pytest_runtestloop", "")], ids=["collects", "begins"])
def test_tests_of_an_earlier_collection_that_a_hook_puts_back_alone_run(pytester, run, name, end):
    body = f"""
    first = session.perform_collect(["test_a.py", "test_c.py"])
    for path in "test_b.py", "test_d.py":
        session.perform_collect([path])
    session.items = first
    {end}
    """
    project(pytester, hook(f"{name}(session)", body, "tryfirst=True"))

    # They come in the order of their own collection.
    result = run()
    assert (result.ret, result.errors) == (pytest.ExitCode.OK, [])
    assert result.outcomes == dict.fromkeys([A1, A2, C1, C2], "passed")


@pytest.mark.parametrize("path, nodeid", [("test_a.py", A1), ("test_d.py", D)], ids=["of an earlier one", "of the last one"])
def test_plan_of_the_tests_of_one_of_two_collections_has_the_marks_of_its_groups(pytester, run, path, nodeid):
    body = f"""
    tests = {{path: session.perform_collect([path]) for path in ("test_a.py", "test_d.py")}}
    session.items = tests[{path!r}]
    return True
    """
    name, wave = nodeid.split("::")[1], TESTS[nodeid]
    source = module(name, wave=wave, stops=True).replace("stop_on_failure", "no_partial_selection=True, stop_on_failure")
    project(pytester, hook("pytest_collection(session)", body, "tryfirst=True"), **{path.removesuffix(".py"): source})

    groups = [(f"{path} (stop on failure, no partial selection)", [nodeid])]
    result = run("--waves-plan")
    assert (result.ret, result.plan) == (pytest.ExitCode.OK, {"setup": [], "main": [], "late": [], wave: groups})


def test_tests_of_a_session_that_collects_twice_have_to_come_in_the_order_of_one_collection(pytester, run):
    body = """
    first = session.perform_collect()
    session.perform_collect()
    session.items = first[:2] + first[4:6] + first[2:4] + first[6:]
    return True
    """
    project(pytester, hook("pytest_collection(session)", body, "tryfirst=True"))

    # Two groups are in each other's place.  In the order of both collections, one after the other, there is a place for each.
    assert_error(pytester, run(), moved(B1))


@pytest.mark.parametrize(
    "runs", ["first", "[copy.copy(item) for item in second]"], ids=["those of the first", "copies of those of the last"]
)
def test_tests_of_a_session_that_collects_twice_can_be_those_of_either_collection(pytester, run, runs):
    body = f"""
    first = session.perform_collect()
    second = session.perform_collect()
    session.items = {runs}
    return True
    """
    project(pytester, hook("pytest_collection(session)", body, "tryfirst=True"))

    assert_passed(pytester, run(), *TESTS)


#: What a hook makes of the tests of three collections of the session, of which the first and the last have the modules in one order,
#: and the test that the error names.
OF_THREE = {
    "those of the second": ("second", None),
    "copies of those of the second": ("[copy.copy(item) for item in second]", None),
    "new tests in the order of the second": ("[another(item) for item in second]", None),
    "those of the last in the order of the second": ("[last[2], last[3], last[0], last[1]]", None),
    "one copy too many": ("last + [copy.copy(last[-1])]", C2),
}


@pytest.mark.parametrize("which", list(OF_THREE))
def test_tests_of_a_session_that_collects_three_times_come_in_the_order_of_one_collection(pytester, run, which):
    what, error = OF_THREE[which]
    body = f"""
    first = session.perform_collect(["test_b.py", "test_c.py"])
    second = session.perform_collect(["test_c.py", "test_b.py"])
    last = session.perform_collect(["test_b.py", "test_c.py"])
    session.items = {what}
    return True
    """
    project(pytester, hook("pytest_collection(session)", body, "tryfirst=True"))

    result = run()
    if error is not None:
        assert_error(pytester, result, moved(error))
    else:
        assert (result.ret, result.errors) == (pytest.ExitCode.OK, [])
        assert list(result.outcomes) == [C1, C2, B1, B2] and set(result.outcomes.values()) == {"passed"}


def test_later_collection_of_a_session_says_the_group_of_a_test_that_is_in_both(pytester, run):
    conftest = hook("pytest_collection(session)", "session.perform_collect()\nsession.perform_collect()\nreturn True", "tryfirst=True")
    body = """
    session.count = getattr(session, "count", 0) + 1
    if session.count == 2:
        named(session, "test_c2").add_marker(pytest.mark.wave_group("other"))
    """
    project(pytester, conftest + hook("pytest_collection_modifyitems(session)", body))

    result = run()
    assert_passed(pytester, result, *TESTS)
    assert result.attributes[C2, "call"]["group"] == {"kind": "name", "key": "other"}


def one_after_the_other(*what: str) -> str:
    """A run loop that has the session collect each of these files once the tests of the one before it have run.

    For a node id it runs that test once more.  The runner of
    buildkite-test-collector does both.
    """
    return hook("pytest_runtestloop(session)", f"""
    known = []
    for name in {list(what)}:
        session.items = [item for item in known if item.nodeid == name] or session.perform_collect([name])
        known += session.items
        for item in session.items:
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
    return True
    """, "tryfirst=True")


def test_test_of_an_earlier_collection_that_has_another_node_id_since_its_run_can_run_once_more(pytester, run):
    shows = hook("pytest_runtest_setup(item)", f"if item.name == 'test_a1' and 'shown' not in item.nodeid:\n    {SHOW}")
    project(pytester, one_after_the_other("test_a.py", "test_b.py", f"{A1} - shown") + shows)

    result = run()
    assert (result.ret, result.errors) == (pytest.ExitCode.OK, [])
    assert result.outcomes == {f"{A1} - shown": "passed, passed", **dict.fromkeys([A2, B1, B2], "passed")}


def test_stop_reaches_the_tests_of_an_earlier_collection(pytester, run):
    project(pytester, one_after_the_other("test_a.py", "test_b.py", A2), fails="test_a1", stops=True)

    result = run()
    assert (result.ret, result.outcomes[A1], result.outcomes[A2]) == (pytest.ExitCode.TESTS_FAILED, "failed", "skipped, skipped")
    assert result.skip_reasons[A2] == f"group 'test_a.py' is stopped: {A1} failed"


def test_failure_blocks_the_tests_of_a_later_collection(pytester, run):
    project(pytester, one_after_the_other("test_a.py", "test_b.py"), fails="test_a1", stops=True)

    result = run()
    assert result.outcomes == {A1: "failed", A2: "skipped", B1: "skipped", B2: "skipped"}
    assert result.skip_reasons[B1] == "wave 'main' is blocked: wave 'setup' failed"


def test_failed_test_is_skipped_when_it_is_run_once_more_after_an_earlier_wave_has_failed(pytester, run):
    # The loop collects the module of the later wave first.  When its failed test is run again, the wave setup has failed.
    test_a, test_b = module("test_a1", wave="setup", fails="test_a1"), module("test_b1", fails="test_b1", stops=True)
    project(pytester, one_after_the_other("test_b.py", "test_a.py", B1), test_a=test_a, test_b=test_b)

    result = run()
    assert result.outcomes == {A1: "failed", B1: "failed, skipped"}
    assert result.skip_reasons == {B1: "wave 'main' is blocked: wave 'setup' failed"}


def test_session_that_collects_twice(pytester, run):
    body = "session.perform_collect()\nsession.perform_collect()\nreturn True"
    project(pytester, hook("pytest_collection(session)", body, "tryfirst=True"), fails="test_a1")

    result = run()
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {**dict.fromkeys(TESTS, "skipped"), A1: "failed", A2: "passed"}
