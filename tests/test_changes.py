"""Changes of the tests after the collection (architecture section 6, "Changes after the collection"; open item 28).

pytest-waves reads the tests and puts them in order at the very end of the
collection.  A hook can still change them after that: put one more test in,
put one in the place of another, move one, or give one another node id.

Before the first test runs, such a change ends the run with a configuration
error when the wave of a test is not known or a test is not in a place of its
group.  The tests are compared when the run loop begins, and once more when
the first test after each collection starts, since a run loop of a plugin's
own can come before or after that of pytest-waves.  A new test that comes
later is an error when it starts.

From the run loop on, a test is known by its object, whatever its node id is.
So a hook or a fixture that gives a test another node id while it runs, as
schemathesis does, changes nothing: a failure of the test counts for its own
wave and group, and each of its reports carries report.waves.

In a parallel run each worker compares its own tests and hands the error to
the controller.  Once a worker has ended with it, no report of the worker
reaches the controller any more, so what ran is also read from the files that
the tests leave.

The projects here change a node id before pytest sets a test up, and give it
back once pytest has torn it down: pytest 9.0 finds a test by the hash of its
node id in between.
"""
from __future__ import annotations

import re
import textwrap

import pytest

BOTH = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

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
import gc
import os
import pathlib

import pytest
from _pytest.runner import runtestprotocol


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
        "put its marker in the test file or set anyio_mode = auto"
    )


def moved(nodeid: str) -> str:
    """The error for a test that is not in a place of its group."""
    return (
        f"ERROR: {nodeid}: this test is not in a place of its group: after pytest-waves had put the tests in order at the end "
        "of the collection, a hook moved a test, put one in once more, or gave one the node id of a test of another group. So "
        "the waves and the groups would not run in their order. Do it in pytest_collection_modifyitems instead"
    )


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


def test_run_loop_that_gives_each_test_another_node_id_before_it_starts_it_is_no_error(pytester, run):
    loop = '''

    def pytest_runtestloop(session):
        """Runs the tests twice, with the number of the pass in the node ids, as pytest-loop does with --seconds."""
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
    change = """
gone, parent, function = id(items[-1]), items[-1].parent, items[-1].obj
del items[-1]
gc.collect()
new = []
while len(new) < 1000 and (not new or id(new[-1]) != gone):
    new.append(pytest.Function.from_parent(parent, name="test_new", callobj=function))
items.append(new[-1])
"""
    project(pytester, at_the_end("items[-1] = another(items[-1])") + at_the_first_teardown(change))

    assert_error(pytester, run(), unknown("test_d.py::test_new"), *list(TESTS)[:-1])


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
    project(pytester, hook("pytest_runtest_logreport(report)", body, "tryfirst=True"), fails="test_a1")

    assert run().outcomes == {nodeid: "skipped" if nodeid == A1 else "passed" for nodeid in TESTS}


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


@pytest.mark.parametrize("workers", ["1", "2"])
def test_report_that_the_controller_gets_before_the_tests_counts_for_none(pytester, run, workers):
    project(pytester, "")

    result = run("-n", workers, plugins=[Outside("before the workers have sent their tests", "passed")])
    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes == {**dict.fromkeys(TESTS, "passed"), "services::check": ", ".join(["passed"] * int(workers))}


# ------------------------------------------------------------------------------------------------ attempts and copies


@pytest.mark.parametrize(
    "run, shown", [("sequential", False), ("sequential", True), ("parallel", False)], indirect=["run"],
    ids=["sequential", "sequential, with another node id", "parallel"],
)
def test_attempt_that_no_plugin_says_is_run_again_counts(pytester, run, shown):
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
    if shown:
        conftest += hook("pytest_runtest_setup(item)", f"if item.name == 'test_a1' and 'shown' not in item.nodeid:\n    {SHOW}")
    project(pytester, conftest, test_a=test_a)

    # In a parallel run the controller would know the starts of the later attempts by the new node id alone (a limit, open item 28).
    result = run()
    nodeid = f"{A1} - shown" if shown else A1
    assert [report[2] for report in result.reports if report[:2] == (nodeid, "call")] == ["failed", "rerun", "passed"]
    assert {result.outcomes[nodeid] for nodeid in (B1, B2, C1, C2, D)} == {"skipped"}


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


#: Runs each test twice.  No report says of a failed attempt that its test is run again.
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
    """),
}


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
    fixture = '@pytest.fixture(scope="module", autouse=True)\ndef browser():\n    yield\n    assert False\n\n\n'
    source = module("test_a1", "test_a2", wave="setup", fails="test_a1", stops=True)
    project(pytester, TWICE["at once"], test_a=source.replace("def test_a1", f"{fixture}def test_a1"))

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


#: Has the session collect the first two modules and then the other two, and puts the tests of both collections together.
BATCHES = """
first = session.perform_collect(["test_a.py", "test_b.py"])
second = session.perform_collect(["test_c.py", "test_d.py"])
session.items = first + second
return True
"""


def test_session_that_collects_its_tests_in_batches_runs_those_of_each_in_their_waves(pytester, run):
    # As the runner of buildkite-test-collector does, which gets the files one after the other.
    project(pytester, hook("pytest_collection(session)", BATCHES, "tryfirst=True"), fails="test_a1", stops=True)

    result = run()
    assert (result.ret, result.errors) == (pytest.ExitCode.TESTS_FAILED, [])
    assert result.outcomes == {nodeid: "failed" if nodeid == A1 else "skipped" for nodeid in TESTS}
    assert result.attributes[A2, "setup"]["skip"]["kind"] == "stopped"


#: Has the session collect the four modules in two batches and runs the tests of each before it collects the next.
RUNS_BATCHES = """
for paths in ["test_a.py", "test_b.py"], ["test_c.py", "test_d.py"]:
    session.perform_collect(paths)
    for item in session.items:
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
return True
"""


@pytest.mark.parametrize("batch", [1, 2], ids=["the first", "the second"])
def test_tests_of_each_batch_are_compared_when_its_first_test_starts(pytester, run, batch):
    conftest = hook("pytest_collection(session)", "return True", "tryfirst=True") + hook("pytest_runtestloop(session)", RUNS_BATCHES)
    change = f"session.batch = getattr(session, 'batch', 0) + 1\nif session.batch == {batch}:\n    items.reverse()"
    project(pytester, conftest + at_the_end(change))

    # As the runner of buildkite-test-collector does.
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
    conftest = hook("pytest_collection(session)", "return True", "tryfirst=True")
    conftest += hook("pytest_runtestloop(session)", loop, "tryfirst=True")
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


@pytest.mark.parametrize("other", ["copy.copy(item)", "another(item)"], ids=["a copy", "another object"])
def test_test_in_the_place_of_another_of_an_earlier_batch_counts_for_that_one(pytester, run, other):
    body = BATCHES.replace("first + second", f"[{other} for item in first + second]")
    project(pytester, hook("pytest_collection(session)", body, "tryfirst=True"))

    assert_passed(pytester, run(), *TESTS)


def test_plan_of_a_session_that_collects_its_tests_in_batches_has_the_marks_of_each_group(pytester, run):
    source = module("test_a1", wave="setup", stops=True).replace("stop_on_failure", "no_partial_selection=True, stop_on_failure")
    project(pytester, hook("pytest_collection(session)", BATCHES, "tryfirst=True"), test_a=source)

    assert run("--waves-plan").plan == {
        "setup": [("test_a.py (stop on failure, no partial selection)", [A1])],
        "main": [("test_b.py", [B1, B2]), ("test_c.py", [C1, C2])],
        "late": [("test_d.py", [D])],
    }


def test_tests_of_a_session_that_collects_twice_have_to_come_in_the_order_of_their_own_collection(pytester, run):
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
    "runs", ["first", "[copy.copy(item) for item in second]"], ids=["those of the first", "copies of those of the second"]
)
def test_tests_of_a_session_that_collects_twice_go_by_the_order_of_their_own_collection(pytester, run, runs):
    body = f"""
    first = session.perform_collect(["test_a.py", "test_b.py", "test_c.py", "test_d.py"])
    second = session.perform_collect(["test_a.py", "test_c.py", "test_b.py", "test_d.py"])
    session.items = {runs}
    return True
    """
    project(pytester, hook("pytest_collection(session)", body, "tryfirst=True"))

    assert_passed(pytester, run(), *TESTS)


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
    # pytest-xdist does so with --looponfail.
    body = "session.perform_collect()\nsession.perform_collect()\nreturn True"
    project(pytester, hook("pytest_collection(session)", body, "tryfirst=True"), fails="test_a1")

    result = run()
    assert result.outcomes == {**dict.fromkeys(TESTS, "skipped"), A1: "failed", A2: "passed"}
