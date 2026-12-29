"""Whole-group selection (architecture section 6, "Whole-group selection"; open item 21, stage 8).

A group by module or by class whose tests have no_partial_selection=True may
be selected only whole: a run that selects some but not all of its tests
ends with a configuration error during collection, whatever selected them.
The tests of such a group come from the reports of the collection, not from
what was deselected, which tells only whether some of these reports count (open
item 28).  Where a group of a selected test's kind asks for the keyword, the
tests that are not selected in its module or its class are classified as well,
and their errors count.  The check is made only on a whole collection.

The tests run in both ways of running (BOTH), with these exceptions: one with
another configuration error in a collection that is not whole, since
pytest-xdist ends such a run where the collection errors reach the limit of -x
or --maxfail (test_parallel.py has the parallel run); those that call
pytest.main() from a script; and those with a plugin that ends a collection
more than once, by collecting again or by calling pytest_collection_finish
again: a worker would send its test list again, which the scheduler does not
expect (open item 26). One test, of --dist loadgroup, runs in parallel only.
The case that one worker alone finds is in test_parallel.py. No test depends on
how pytest orders the markers of a class and of its base classes, which differs
between the supported versions of pytest (open item 24), and none asserts an
accepted limit: decisions 12 and 17 and the filters of
a report; the limits of how a whole collection is told, those recorded after
the review of the implementation (open item 21, the user's decision of
2026-12-10: a wrapper that raises before its yield and is caught, while
pytest.main() runs in an except clause, in a finally clause or in __exit__
during an exception, or while a plugin collects inside an except clause; a
wrapper that re-raises the caller's exception after its yield) and those of
decision 24 (a plugin that calls the hooks of a collection itself, or nests a
collection, while an exception is handled; and one that ends the collection
again after it caught the error that a wrapper of pytest_collection_modifyitems
raised after its yield); the limits of the copy of the collection, which is
kept for the session and counts the reports of an earlier collection (decision
25: a module whose children differ between two collections of a session, so
that a whole selection can be taken for a partial one and a partial one can
pass; and a class that failed to collect for the check in an earlier collection
only, which stays failed where a later collection collects it); the limits of
the path in the error (another drive, a path that the shell would split, a
chdir worker of pytest-xdist; decision 22); and those of open item 28: the
command of the error, which can find another configuration than the run, can
run a test of another group with the last of its names as well and does not run
the whole group for some collectors that a plugin makes, nor where addopts or a
hook of a conftest leaves a test of it out of every run; the error of a
collector that fails for the check, which has only the last line of the message
of an exception with several lines; a run by the name of one of two collectors
with one node id, where the other is in a collector that has no report and
neither that node id nor that of what is around the first; two files with one
node id and one type, or two classes with one node id and one name, that no
report lists, and two files that the reports of two directories of one path
list, which count as one; two copies of a file in one other file, as in a
module and in a class of it, which count as one, so that a run of the whole of
one can be an error; a run by the path of one of two directories that collect
one module; a class or a module that has no report, as one of the tests that a
hook adds, or a class beside which a hook gives the selected test, where only a
test asks that is left out and that no report lists; a test directly in a
module or a class that alone asks and is left out, where another collector in
that one lists it (for a module, one that is no pytest.Module with its node
id); a file in a collector that a plugin makes for a directory and that is no
pytest.Directory, or in no package and whose own collector is no pytest.File,
of which --pyargs makes two objects; a test that a hook gives in the report of
a collector outside of its module or class that is not collected; the module of
a project with a module class of its own, or a class in it, where a hook takes
pytest.Module for a test of the module and that one lists other tests; a
selected test of another collector of the file, as a doctest, which counts for
one that is left out and has its node id; a run of two files where a hook adds
a test of the one in the module of the other, which can be an error by the
order of the two; a test that a hook gives beside a module whose file pytest
collects with no directory around it (--pyargs), and a run there of a module in
whose place a hook gives only some of its tests, or of which it gives a class
while another argument has the directory of the file collected, which is an
error; a test that a hook puts in place of another with another node id, which
counts for none; where a hook gives a module or a class another node id after
its report, what else is in its group, as the doctests of the module or a test
that a hook gives beside the class; and the other ways, which that item lists,
in which a hook or a collector of a project gives or leaves out tests of a
group, or a test answers getparent itself, so that the check reads them
wrongly.
"""
from __future__ import annotations

import os
import pathlib
import posixpath
import sys
import textwrap

import pytest

BOTH = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

INI = "[pytest]\nwaves = main\nwaves_default = main\n"

#: The marker of a module whose group allows no partial selection.
ASKS = 'pytest.mark.wave_group(by="module", no_partial_selection=True)'

#: The class that cannot be collected without a warning: it has __init__.
INIT = """
class TestInit:
    def __init__(self):
        pass

    def test_i(self):
        pass
"""

#: Turns the warning about a class that cannot be collected into an error of its collection.
STRICT = ("-W", "error::pytest.PytestCollectionWarning")


def left_out(key: str, tests: list[str], hint: str | None = None, *, wave: str = "main") -> str:
    """The error of a partial selection of a group: up to five of the tests left out, and the number of the others.

    Without a hint it is only what comes before the command, for a test in which the command of the error does not run the
    whole group or says of it what is not so (limits), or in which several would run it.
    """
    names = ", ".join(tests[:5])
    if len(tests) > 5:
        others = len(tests) - 5
        names += f" and {others} other{'s' if others > 1 else ''}"
    error = (
        f"group {key!r} of wave {wave!r} allows no partial selection (no_partial_selection=True), "
        f"but the run leaves out {names}: select the whole group"
    )
    return error if hint is None else f"ERROR: {error}, as with: pytest {hint}"


def disagree(first: str, second: str, key: str, *, wave: str = "main") -> str:
    """The error for two tests of one group of which only the first has no_partial_selection=True."""
    return (
        f"ERROR: {first} and {second} are in one group, {key!r} of wave {wave!r}, "
        "but only the first has no_partial_selection=True: the tests of a group must agree on it"
    )


def assert_error(result, *parts: str) -> None:
    """The run ended during collection with one configuration error that has these parts, and no test ran.

    A part that is a whole line, as left_out with a hint and disagree give it, is the error itself: a longer
    path at its end would be another error.
    """
    assert result.ret == pytest.ExitCode.USAGE_ERROR, (result.ret, result.errors)
    assert len(result.errors) == 1, result.errors
    for part in parts:
        assert result.errors[0] == part if part.startswith("ERROR: ") else part in result.errors[0], result.errors[0]
    assert result.outcomes == {}


def assert_passed(result, count: int) -> None:
    """The run passed with this many tests, and no others ran."""
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert list(result.outcomes.values()) == ["passed"] * count, result.outcomes


def assert_all_passed(result, count: int) -> None:
    """As assert_passed, also where several of the tests have one node id."""
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert ", ".join(result.outcomes.values()) == ", ".join(["passed"] * count), result.outcomes


def no_partial_selection_reported(result) -> bool:
    return not any("allows no partial selection" in line for line in [*result.stdout.lines, *result.stderr.lines])


def module(*parts: str, asks: str = ASKS) -> str:
    """A test module whose pytestmark is ``asks`` (none if empty), with these parts after it."""
    head = "import pytest\n\n" + (f"pytestmark = {asks}\n" if asks else "")
    return head + "".join("\n\n" + textwrap.dedent(part).strip("\n") + "\n" for part in parts)


def functions(*names: str) -> str:
    return "\n\n".join(f"def {name}():\n    pass\n" for name in names)


#: Logs the collectors whose collection starts, also one whose start pytest stops (Session.pytest_collectstart,
#: which is tryfirst, raises before a plain implementation would run), and in a log of their own the tests that
#: pytest_itemcollected and pytest_collection_modifyitems tell of.  Each process writes files of its own: two
#: workers that append to one file may lose lines on Windows.
COLLECTSTART = """
import pathlib

import pytest


def write(log, node):
    # A worker of the inner run has its input; the environment may name a worker of the run of this test suite.
    process = getattr(node.config, "workerinput", {}).get("workerid", "sequential")
    with pathlib.Path(__file__).with_name(f"{log}-{process}").open("a") as file:
        file.write(f"{node.nodeid}\\n")


@pytest.hookimpl(wrapper=True)
def pytest_collectstart(collector):
    write("collected", collector)
    return (yield)


def pytest_itemcollected(item):
    write("items", item)


def pytest_collection_modifyitems(items):
    for item in items:
        write("items", item)
"""


def collected(pytester, run, log: str = "collected") -> dict[str, list[str]]:
    """The node ids of the collectors whose collection started, for each process that collected.

    With the log "items", those of the tests that pytest_itemcollected and pytest_collection_modifyitems told of.
    """
    logs = sorted(pytester.path.glob(f"{log}-*"))
    assert [path.name for path in logs] == ([f"{log}-gw0", f"{log}-gw1"] if run.parallel else [f"{log}-sequential"])
    return {path.name.removeprefix(f"{log}-"): path.read_text().splitlines() for path in logs}


# ------------------------------------------------------------------------------------------------ selections


@BOTH
def test_whole_selections_run_as_before(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(functions("test_a", "test_b"), "class TestC:\n    def test_c(self):\n        pass\n"),
        test_k=module(
            functions("test_x"),
            """
            @pytest.mark.wave_group(by="class", no_partial_selection=True)
            class TestK:
                def test_1(self):
                    pass

                def test_2(self):
                    pass
            """,
            asks="",
        ),
    )
    package = pytester.mkpydir("pkg")
    (package / "test_p.py").write_text(module(functions("test_a", "test_b")))
    (package / "test_q.py").write_text(
        module(
            f"""
            @{ASKS}
            def test_a():
                pass


            @{ASKS}
            class TestC:
                def test_c(self):
                    pass
            """,
            asks="",
        )
    )

    # The whole of a group by module and of a group by class, selected as such or by node ids that
    # together select all of its tests.  test_x is in the group of its module, which does not ask.  In the
    # modules of a package the keyword has the same places: the package above them is a directory, not a module.
    assert_passed(run(), 10)
    assert_passed(run("test_m.py"), 3)
    assert_passed(run("test_m.py::test_a", "test_m.py::test_b", "test_m.py::TestC"), 3)
    assert_passed(run("test_k.py::TestK"), 2)
    assert_passed(run("test_k.py::TestK::test_1", "test_k.py::TestK::test_2"), 2)


@BOTH
def test_partial_selection_is_a_configuration_error_whatever_selects_it(pytester, run):
    pytester.makeini(INI + "markers = slow\n")
    pytester.makepyfile(
        test_m=module(
            functions("test_a"),
            """
            @pytest.mark.slow
            def test_b():
                pass
            """,
            """
            @pytest.mark.parametrize("x", [1, 2])
            def test_p(x):
                pass
            """,
            "class TestC:\n    def test_c(self):\n        pass\n",
        )
    )
    a, b, p1, p2, c = (
        "test_m.py::test_a",
        "test_m.py::test_b",
        "test_m.py::test_p[1]",
        "test_m.py::test_p[2]",
        "test_m.py::TestC::test_c",
    )

    # -k, -m and --deselect deselect, a node id leaves the rest of the module uncollected: each leaves
    # out tests of the group, and the error names them in the order of the collection.
    assert_error(run("-k", "not test_b"), left_out("test_m.py", [b], "test_m.py"))
    assert_error(run("-m", "not slow"), left_out("test_m.py", [b], "test_m.py"))
    assert_error(run("--deselect", a), left_out("test_m.py", [a], "test_m.py"))
    assert_error(run(a), left_out("test_m.py", [b, p1, p2, c], "test_m.py"))
    assert_error(run("test_m.py::TestC"), left_out("test_m.py", [a, b, p1, p2], "test_m.py"))
    assert_error(run(p1), left_out("test_m.py", [a, b, p2, c], "test_m.py"))


@BOTH
def test_stepwise_that_leaves_out_tests_of_the_group_is_a_partial_selection(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            """
            import pathlib


            def test_a():
                pass


            def test_b():
                assert not pathlib.Path(__file__).with_name("fail").exists()


            def test_c():
                pass
            """
        )
    )
    (pytester.path / "fail").touch()

    # The first run stops at the failure of test_b.  The next one goes on from there: --sw deselects
    # test_a, which passed, and that leaves it out of the group.
    assert run("--sw").outcomes["test_m.py::test_b"] == "failed"
    assert_error(run("--sw"), left_out("test_m.py", ["test_m.py::test_a"], "test_m.py"))


@BOTH
def test_last_failed_that_leaves_out_tests_of_the_group_is_a_partial_selection(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            """
            import pathlib


            def test_a():
                assert not pathlib.Path(__file__).with_name("fail_a").exists()


            def test_b():
                pass


            class TestC:
                def test_c(self):
                    assert not pathlib.Path(__file__).with_name("fail_c").exists()
            """
        )
    )
    a, b, c = "test_m.py::test_a", "test_m.py::test_b", "test_m.py::TestC::test_c"

    # test_a, at module level, failed and test_b passed.  --lf drops test_b from the report of the
    # module before a plain wrapper of pytest_make_collect_report sees it, and keeps the class, whose
    # test it deselects later: so the error names test_b only if the tests of the group come from what
    # a trylast wrapper saw, copied.  Given the path of the module, --lf deselects them both instead.
    (pytester.path / "fail_a").touch()
    assert run().ret == pytest.ExitCode.TESTS_FAILED
    assert_error(run("--lf"), left_out("test_m.py", [b, c], "test_m.py"))
    assert_error(run("--lf", "."), left_out("test_m.py", [b, c], "test_m.py"))
    assert_error(run("--lf", "test_m.py"), left_out("test_m.py", [b, c], "test_m.py"))

    # After a failure only in the class, --lf keeps the report of the module whole and deselects the rest.
    (pytester.path / "fail_a").unlink()
    (pytester.path / "fail_c").touch()
    assert run().ret == pytest.ExitCode.TESTS_FAILED
    assert_error(run("--lf"), left_out("test_m.py", [a, b], "test_m.py"))


@BOTH
def test_new_first_that_keeps_one_of_two_tests_with_one_node_id_is_a_partial_selection(pytester, run):
    pytester.makeini(INI)
    parametrized = """
    @pytest.mark.parametrize("second", ["z", "y-z"])
    @pytest.mark.parametrize("first", ["x-y", "x"])
    def test_p(first, second):
        pass
    """
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")), test_p=module(parametrized))

    # --nf puts the tests in an order of its own, and it knows them by their node ids: of x-y with z and x with y-z it drops one.
    assert_passed(run("--nf", "test_m.py"), 2)
    assert_error(run("--nf", "test_p.py"), left_out("test_p.py", ["test_p.py::test_p[x-y-z]"], "test_p.py"))


@BOTH
def test_selection_that_leaves_out_the_whole_group_is_no_error(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            functions("test_a", "test_b"),
            """
            @pytest.mark.wave_group(by="class")
            class TestX:
                def test_x(self):
                    pass
            """,
        ),
        test_o="def test_o():\n    pass\n",
    )

    # A run that selects none of the group, and one that selects all of it.  The class that the node ids
    # leave out holds no test of the group: it is collected for the check, and its test is neither run
    # nor counted.
    assert_passed(run("test_o.py"), 1)
    assert_passed(run("-k", "test_o"), 1)
    result = run("test_m.py::test_a", "test_m.py::test_b")
    assert_passed(result, 2)
    assert " 2 passed in " in result.stdout.lines[-1], result.stdout.lines[-1]


@BOTH
def test_tests_of_nested_classes_are_tests_of_the_group(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            functions("test_a"),
            """
            class TestC:
                def test_c(self):
                    pass

                class TestInner:
                    def test_i(self):
                        pass
            """,
            """
            class TestOuter:
                class TestDeep:
                    def test_d(self):
                        pass
            """,
        ),
        test_n=module(
            *(
                f"class {a}:\n    class {b}:\n        def test_1(self):\n            pass\n"
                for a, b in (("TestA", "TestB"), ("TestB", "TestA"))
            )
        ),
    )

    # A nested class in a class that a node id expands, and one in a class that node ids leave out and
    # that has no test of its own: their tests are tests of the module's group.
    result = run("test_m.py::test_a", "test_m.py::TestC::test_c", "test_m.py::TestOuter")
    assert_error(result, left_out("test_m.py", ["test_m.py::TestC::TestInner::test_i"], "test_m.py"))
    result = run("test_m.py::test_a", "test_m.py::TestC")
    assert_error(result, left_out("test_m.py", ["test_m.py::TestOuter::TestDeep::test_d"], "test_m.py"))
    # Two classes, each with one of the other's name in it.
    assert_error(run("test_n.py::TestA"), left_out("test_n.py", ["test_n.py::TestB::TestA::test_1"], "test_n.py"))


@BOTH
def test_doctests_of_the_module_are_tests_of_its_group(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            '''
            def one():
                """
                >>> one()
                1
                """
                return 1
            ''',
            functions("test_a", "test_b"),
        )
    )
    doctest, a, b = "test_m.py::test_m.one", "test_m.py::test_a", "test_m.py::test_b"

    # The module and its doctests have one node id, so what decides is the collector of each report.
    result = run("--doctest-modules", a)
    assert_error(result, "allows no partial selection", doctest, b)
    result = run("--doctest-modules", a, b)
    assert_error(result, left_out("test_m.py", [doctest], "test_m.py"))
    assert_passed(run("--doctest-modules", "test_m.py"), 3)


@BOTH
def test_group_is_its_wave_its_kind_and_its_key(pytester, run):
    pytester.makeini("[pytest]\nwaves = main other\nwaves_default = main\n")
    pytester.makepyfile(
        test_m=module(
            functions("test_a", "test_b"),
            """
            @pytest.mark.wave("other")
            def test_x():
                pass


            @pytest.mark.wave("other")
            def test_y():
                pass
            """,
            """
            @pytest.mark.wave_group("test_m.py")
            def test_n():
                pass
            """,
        )
    )

    # The module has a group in each wave, and test_n is in the group named like the module, another
    # group.  Selecting all of one wave's group and none of the other's leaves no group in part.
    assert_passed(run("-k", "test_a or test_b"), 2)
    assert_passed(run("-k", "test_x or test_y"), 2)


@BOTH
@pytest.mark.parametrize("part", ["test_b.py", "test_l.py::TestK"], ids=["a module", "a class"])
def test_partial_selection_of_a_group_is_an_error_beside_groups_selected_whole(pytester, run, part):
    asks = 'pytest.mark.wave_group(by="class", no_partial_selection=True)'
    methods = "class TestK:\n    def test_1(self):\n        pass\n\n    def test_2(self):\n        pass\n"
    both_kinds, class_only = module(functions("test_1", "test_2"), methods, asks=asks), module(methods, asks=asks)
    pytester.makeini(INI)
    pytester.makepyfile(
        test_a=both_kinds, test_b=both_kinds, test_c=both_kinds, test_k=class_only, test_l=class_only, test_m=class_only
    )

    # Three modules hold a group keyed by the module and one by class, and three others only one by class, each with
    # test_1 and test_2.  The run leaves out test_2 of one group, which stands between others of its kind that are
    # selected whole.  They do not hide it: the tests of every module and of every class that is checked count.
    assert_error(run("--deselect", f"{part}::test_2"), left_out(part, [f"{part}::test_2"], part))


@BOTH
def test_partial_selection_of_a_group_is_an_error_beside_one_of_the_same_names_in_another_directory(pytester, run):
    pytester.makeini(INI)
    for name in "one", "two":
        directory = pytester.mkpydir(name)
        (directory / "test_m.py").write_text(module(functions("test_1", "test_2"), class_k(method("test_1"), method("test_2"))))

    # Each of the two files is the only one of its directory, and their tests have the same names.
    for key in "two/test_m.py", "two/test_m.py::TestK":
        assert_error(run("--deselect", f"{key}::test_2"), left_out(key, [f"{key}::test_2"], key))


#: Stands in for pytest-ruff: a check of each test module, collected by a pytest.File of its own, in a file
#: group with the key of the module (open item 23).  MARKERS stands for the markers that the check gets.
CHECK_FILE = """
import pytest


class CheckFile(pytest.File):
    def collect(self):
        item = CheckItem.from_parent(self, name="check")
        for marker in [MARKERS]:
            item.add_marker(marker)
        yield item


class CheckItem(pytest.Item):
    def runtest(self):
        pass

    def reportinfo(self):
        return self.path, None, "check"


def pytest_collect_file(file_path, parent):
    if file_path.name.startswith("test_") and file_path.suffix == ".py":
        return CheckFile.from_parent(parent, path=file_path)
"""


@BOTH
def test_check_that_another_plugin_collects_from_the_module_is_no_test_of_its_group(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(CHECK_FILE.replace("MARKERS", ""))
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    assert_passed(run("test_m.py::test_a", "test_m.py::test_b"), 2)
    assert_passed(run("-k", "check"), 1)
    # The selected check is in a file group, not in a group keyed by the module, so it does not have the module
    # checked: the undeclared wave of a test of the module that is not selected is no error.
    pytester.makepyfile(test_n=module(functions("test_c"), '@pytest.mark.wave("mian")\ndef test_typo():\n    pass\n'))
    assert_passed(run("test_n.py::check"), 1)
    # The module is checked, but the check is in no module collector of the file, so it is not classified:
    # an error of its own markers does not count unless it is selected.
    pytester.makeconftest(CHECK_FILE.replace("MARKERS", 'pytest.mark.wave("mian")'))
    assert_passed(run("test_m.py::test_a", "test_m.py::test_b"), 2)
    assert_error(run("-k", "check"), "test_m.py::check: wave 'mian' is not declared in the waves setting")
    # Nor does the keyword on that collector have the module checked, though the collector has the node id of the module.
    keyword = f"file = CheckFile.from_parent(parent, path=file_path)\n        file.add_marker({ASKS})\n        return file"
    pytester.makeconftest(CHECK_FILE.replace("MARKERS", "").replace("return CheckFile.from_parent(parent, path=file_path)", keyword))
    pytester.makepyfile(test_n=module(functions("test_c"), '@pytest.mark.wave("mian")\ndef test_typo():\n    pass\n', asks=""))
    assert_passed(run("test_n.py", "-k", "test_c"), 1)


#: Stands in for pytest-doctestplus: a module collector of its own for each test module, beside pytest's, whose
#: test carries none of the module's markers.
PLUS_MODULE = """
import pytest


class PlusItem(pytest.Item):
    def runtest(self):
        pass


class PlusModule(pytest.Module):
    def collect(self):
        yield PlusItem.from_parent(self, name="plus")


def pytest_collect_file(file_path, parent):
    if file_path.name.startswith("test_") and file_path.suffix == ".py":
        return PlusModule.from_parent(parent, path=file_path)
"""


@BOTH
def test_test_of_another_plugins_module_collector_is_a_test_of_the_modules_group(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_a")))

    # The other collector is a module collector of the file as well, and its test is in the module's group of
    # the default wave, without the keyword (open item 23, decision 8): it disagrees with the module's test,
    # also when the node id selects only that one, and whichever of the two collectors reports last.
    hook = "def pytest_collect_file("
    for conftest in PLUS_MODULE, PLUS_MODULE.replace(hook, f"@pytest.hookimpl(trylast=True)\n{hook}"):
        pytester.makeconftest(conftest)
        assert_error(run("test_m.py::test_a"), disagree("test_m.py::test_a", "test_m.py::plus", "test_m.py"))


# ------------------------------------------------------------------------------------------------ groups by class


@BOTH
def test_groups_by_class(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            """
            class TestK:
                @pytest.mark.wave_group(by="class", no_partial_selection=True)
                def test_1(self):
                    pass

                @pytest.mark.wave_group(by="class", no_partial_selection=True)
                def test_2(self):
                    pass
            """,
            """
            @pytest.mark.wave_group(by="class", no_partial_selection=True)
            class TestL:
                def test_1(self):
                    pass

                @pytest.mark.wave_group(by="class")
                def test_2(self):
                    pass
            """,
            """
            @pytest.mark.wave_group(by="class", no_partial_selection=True)
            class TestN:
                def test_1(self):
                    pass

                def test_2(self):
                    pass

                class TestInner:
                    @pytest.mark.wave("mian")
                    def test_i(self):
                        pass
            """,
            asks="",
        ),
        test_s=module(
            functions("test_1"),
            """
            @pytest.mark.wave_group(by="module")
            def test_2():
                pass
            """,
        ),
    )

    # A group by class whose keyword is only on its methods.
    result = run("test_m.py::TestK::test_1")
    assert_error(result, left_out("test_m.py::TestK", ["test_m.py::TestK::test_2"], "test_m.py::TestK"))
    assert_passed(run("test_m.py::TestK"), 2)
    # A method, and a step at module level, whose marker overrides without the keyword: selected alone,
    # they disagree with the tests that are not selected (decision 2).
    result = run("test_m.py::TestL::test_2")
    assert_error(result, disagree("test_m.py::TestL::test_1", "test_m.py::TestL::test_2", "test_m.py::TestL"))
    assert_error(run("test_s.py::test_2"), disagree("test_s.py::test_1", "test_s.py::test_2", "test_s.py"))
    # The tests of a nested class are not classified with the class around it: it is a group of its own.
    assert_passed(run("test_m.py::TestN::test_1", "test_m.py::TestN::test_2"), 2)


@BOTH
def test_keyword_false_written_out_is_the_default(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_d=module(
            functions("test_a"),
            """
            @pytest.mark.wave_group(by="module", no_partial_selection=False)
            def test_step():
                pass
            """,
        ),
        test_f=module(functions("test_a", "test_b"), asks='pytest.mark.wave_group(by="module", no_partial_selection=False)'),
    )

    # A step whose marker says False under a pytestmark with True disagrees with the other tests, also when
    # the whole module is selected.
    assert_error(run("test_d.py"), disagree("test_d.py::test_a", "test_d.py::test_step", "test_d.py"))
    # A group whose tests all say False allows a partial selection, and the plan says nothing of it.
    assert_passed(run("test_f.py::test_a"), 1)
    assert run("--waves-plan", "test_f.py").plan == {"main": [("test_f.py", ["test_f.py::test_a", "test_f.py::test_b"])]}


#: A plugin that makes a test of its own, no pytest.Function, of each function and each method whose name starts with
#: "check_", with its markers.
CHECK_ITEM = """
import pytest


class Check(pytest.Item):
    def runtest(self):
        pass


def pytest_pycollect_makeitem(collector, name, obj):
    if name.startswith("check_"):
        item = Check.from_parent(collector, name=name)
        item.own_markers.extend(getattr(obj, "pytestmark", []))
        return item
"""


@BOTH
def test_test_that_another_plugin_makes_directly_in_a_class_or_a_module_is_a_test_of_its_group(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(CHECK_ITEM)
    pytester.makepyfile(
        test_m=module(
            """
            @pytest.mark.wave_group(by="class", no_partial_selection=True)
            class TestK:
                def test_1(self):
                    pass

                def check_2(self):
                    pass
            """,
            """
            @pytest.mark.wave_group(by="class")
            class TestL:
                def test_1(self):
                    pass

                @pytest.mark.wave_group(by="class", no_partial_selection=True)
                def check_2(self):
                    pass
            """,
            asks="",
        ),
        test_n=module(functions("test_1"), f"@{ASKS}\ndef check_2():\n    pass\n", asks=""),
    )

    # Directly in the class it counts as a method does: a selection that leaves it out is a partial one, and where only
    # its marker has the keyword, the class is checked, and it disagrees with the method.
    result = run("test_m.py::TestK::test_1")
    assert_error(result, left_out("test_m.py::TestK", ["test_m.py::TestK::check_2"], "test_m.py::TestK"))
    result = run("test_m.py::TestL::test_1")
    assert_error(result, disagree("test_m.py::TestL::check_2", "test_m.py::TestL::test_1", "test_m.py::TestL"))
    # Directly in the module it counts as a function does.
    assert_error(run("test_n.py::test_1"), disagree("test_n.py::check_2", "test_n.py::test_1", "test_n.py"))


# ------------------------------------------------------------------------------------------------ the error


@BOTH
def test_error_names_the_group_up_to_five_tests_and_how_to_run_it(pytester, run, monkeypatch):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions(*(f"test_{number}" for number in range(1, 9)))))
    sub = pytester.mkpydir("sub")
    (sub / "test_s.py").write_text(module(functions("test_a", "test_b")))

    # Seven tests left out: five named, and the number of the others.
    tests = [f"test_m.py::test_{number}" for number in range(2, 9)]
    assert_error(run("test_m.py::test_1"), left_out("test_m.py", tests, "test_m.py"))
    # The path is that of the module from the directory of the run, as the user would type it, also in a package.
    assert_error(run("sub/test_s.py::test_a"), left_out("sub/test_s.py", ["sub/test_s.py::test_b"], "sub/test_s.py"))
    monkeypatch.chdir(sub)
    assert_error(run("test_s.py::test_a"), left_out("sub/test_s.py", ["sub/test_s.py::test_b"], "test_s.py"))


@BOTH
def test_error_with_exactly_five_and_with_six_tests_left_out(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions(*(f"test_{number}" for number in range(1, 8)))))

    # The strings are written out, not made with left_out, which repeats the formula of the code.
    result = run("test_m.py::test_1", "test_m.py::test_2")
    assert_error(result)
    assert result.errors == [
        "ERROR: group 'test_m.py' of wave 'main' allows no partial selection (no_partial_selection=True), "
        "but the run leaves out test_m.py::test_3, test_m.py::test_4, test_m.py::test_5, test_m.py::test_6, "
        "test_m.py::test_7: select the whole group, as with: pytest test_m.py"
    ]
    result = run("test_m.py::test_1")
    assert_error(result)
    assert result.errors == [
        "ERROR: group 'test_m.py' of wave 'main' allows no partial selection (no_partial_selection=True), "
        "but the run leaves out test_m.py::test_2, test_m.py::test_3, test_m.py::test_4, test_m.py::test_5, "
        "test_m.py::test_6 and 1 other: select the whole group, as with: pytest test_m.py"
    ]


@BOTH
def test_error_names_the_tests_left_out_in_the_order_of_the_collection(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            '''
            def one():
                """
                >>> one()
                1
                """
                return 1
            ''',
            functions("test_x"),
            "class TestC:\n    def test_c(self):\n        pass\n",
            functions("test_b"),
        )
    )

    # The collector of the doctests reports first, and the test of a class comes where its class is, before
    # the function after it: not the order of the node ids, in which test_b comes before test_m.one.
    tests = ["test_m.py::test_m.one", "test_m.py::TestC::test_c", "test_m.py::test_b"]
    assert_error(run("--doctest-modules", "test_m.py::test_x"), left_out("test_m.py", tests, "test_m.py"))


@BOTH
def test_path_in_the_error_is_from_the_directory_of_the_run_whatever_the_current_directory(pytester, run):
    pytester.makeini(INI)
    pytester.mkdir("sub")
    pytester.makeconftest(
        """
        import os
        import pathlib


        def pytest_collection_modifyitems():
            os.chdir(pathlib.Path(__file__).with_name("sub"))
        """
    )
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # The hook changes the current directory before the end of the collection; pytest changes back when the
    # session ends.  The path is still the one to type in the directory of the run.
    assert_error(run("test_m.py::test_a"), left_out("test_m.py", ["test_m.py::test_b"], "test_m.py"))


@BOTH
def test_error_says_how_to_run_a_nested_class_from_the_directory_of_the_run(pytester, run, monkeypatch):
    pytester.makeini(INI)
    sub = pytester.mkdir("sub")
    (sub / "test_s.py").write_text(
        module(
            """
            class TestOuter:
                @pytest.mark.wave_group(by="class", no_partial_selection=True)
                class TestInner:
                    def test_1(self):
                        pass

                    def test_2(self):
                        pass
            """,
            asks="",
        )
    )
    key = "sub/test_s.py::TestOuter::TestInner"

    # The path of the module from the directory of the run, and the names of the two classes.
    assert_error(run(f"{key}::test_1"), left_out(key, [f"{key}::test_2"], key))
    monkeypatch.chdir(sub)
    result = run("test_s.py::TestOuter::TestInner::test_1")
    assert_error(result, left_out(key, [f"{key}::test_2"], "test_s.py::TestOuter::TestInner"))


@BOTH
def test_error_says_how_to_run_a_class_whose_test_has_colons_in_its_id(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            """
            @pytest.mark.wave_group(by="class", no_partial_selection=True)
            class TestK:
                def test_1(self):
                    pass

                @pytest.mark.parametrize("x", ["a::b"])
                def test_p(self, x):
                    pass
            """,
            asks="",
        )
    )

    # The name is that of the class, not a part of the node id of the test left out.
    key = "test_m.py::TestK"
    assert_error(run(f"{key}::test_1"), left_out(key, [f"{key}::test_p[a::b]"], key))


@BOTH
def test_path_in_the_error_is_that_of_the_file_also_outside_the_root_directory(pytester, run, monkeypatch):
    project = pytester.mkdir("project")
    (project / "pytest.ini").write_text(INI)
    (pytester.mkdir("other") / "test_m.py").write_text(module(functions("test_a", "test_b")))
    monkeypatch.chdir(project)

    # The node id of a file outside the root directory is relative to the argument of the run, so the key of
    # the group is no path from the root directory: the path is that of the file of the test.
    result = run("--rootdir=.", "-c", "pytest.ini", "-k", "test_a", "../other")
    assert_error(result, left_out("test_m.py", ["test_m.py::test_b"], "../other/test_m.py"))


#: Files whose path pytest takes as no argument, and the command that the error gives: the directory that it is for, and the
#: argument.  In the directory of the file, its name is enough; where the name itself has "[" or "::", the directory is what
#: pytest takes.  Windows allows no ":" in a name, so the cases with "::" are not defined there.
NO_ARGUMENT = {
    "a directory with a bracket": ("a[1]/test_p.py", "a[1]", "test_p.py"),
    "a directory with a bracket above another one": ("a[1]/sub/test_p.py", "a[1]/sub", "test_p.py"),
    "a file with a bracket": ("sub/test_x[1].py", "sub", "."),
    "a file with a bracket in the directory of the run": ("test_x[1].py", ".", "."),
    "a directory with a bracket and a file with a hyphen first": ("a[1]/-p_test.py", "a[1]", "./-p_test.py"),
    "a directory with a bracket and a file with an @ first": ("a[1]/@p_test.py", "a[1]", "./@p_test.py"),
}
if os.name != "nt":
    NO_ARGUMENT |= {
        "a directory with colons": ("api::v1/test_p.py", "api::v1", "test_p.py"),
        "a file with colons": ("sub/test_x::y.py", "sub", "."),
    }


#: What the error says after a command for another directory.
NOTE = '(pytest takes no path with "[" or "::" as an argument)'


def two_tests(by: str) -> tuple[str, str]:
    """A test module with one group of two tests that allows no partial selection, and what the argument for the group has
    after the path of the module: nothing, or the names of a class and of the one nested in it that is the group."""
    if by == "module":
        return module(functions("test_1", "test_2")), ""
    inner = '@pytest.mark.wave_group(by="class", no_partial_selection=True)\nclass TestInner:\n' + textwrap.indent(
        "def test_1(self):\n    pass\n\ndef test_2(self):\n    pass\n", "    "
    )
    return module("class TestOuter:\n" + textwrap.indent(inner, "    "), asks=""), "::TestOuter::TestInner"


@BOTH
@pytest.mark.parametrize("by", ["module", "class"])
@pytest.mark.parametrize("case", list(NO_ARGUMENT))
def test_error_gives_a_command_for_another_directory_where_pytest_takes_no_path_to_the_file(
    pytester, run, monkeypatch, case, by
):
    path, directory, argument = NO_ARGUMENT[case]
    pytester.makeini(INI)
    source, below = two_tests(by)
    key = path + below
    argument += below if argument != "." else ""
    file = pytester.path / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(source)
    (file.parent / "test_other.py").write_text(functions("test_o"))
    others = ", which runs the other tests there as well" if argument == "." else ""

    command = f"{argument} in the directory '{directory}'{others} {NOTE}"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], command))
    # The directory is given from the directory of the run, not from the root directory.
    monkeypatch.chdir(pytester.mkdir("elsewhere"))
    command = f"{argument} in the directory '{posixpath.normpath(f'../{directory}')}'{others} {NOTE}"
    assert_error(run("-k", "test_1", ".."), left_out(key, [f"{key}::test_2"], command))
    # In that directory, the command runs the whole group, and with the directory as its argument the other tests there.
    monkeypatch.chdir(file.parent)
    result = run(argument)
    assert_passed(result, 3 if argument == "." else 2)
    assert {f"{key}::test_1", f"{key}::test_2"} <= set(result.outcomes)


#: Files whose path pytest takes from the directory of the run, that directory, and the path in the argument.
ARGUMENT = {
    # From there, the path has no "[".
    "below a directory with a bracket": ("a[1]/test_p.py", "a[1]/sub", "../test_p.py"),
    # pytest reads an argument that begins with "-" as options, and one that begins with "@" as a file of arguments.
    "a directory with a hyphen first": ("-x/test_p.py", ".", "./-x/test_p.py"),
    "a file with a hyphen first": ("-p_test.py", ".", "./-p_test.py"),
    "a directory with an @ first": ("@scope/test_p.py", ".", "./@scope/test_p.py"),
    # Only a "[" and two colons together make a path no argument.
    "a directory with a closing bracket": ("a]/test_p.py", ".", "a]/test_p.py"),
}
if os.name != "nt":
    ARGUMENT["a directory with one colon"] = ("a:1/test_p.py", ".", "a:1/test_p.py")


@BOTH
@pytest.mark.parametrize("by", ["module", "class"])
@pytest.mark.parametrize("case", list(ARGUMENT))
def test_path_in_the_error_is_one_that_pytest_takes_in_the_directory_of_the_run(pytester, run, monkeypatch, case, by):
    path, directory, argument = ARGUMENT[case]
    pytester.makeini(INI)
    source, below = two_tests(by)
    (pytester.path / path).parent.mkdir(exist_ok=True)
    (pytester.path / path).write_text(source)
    (pytester.path / directory).mkdir(exist_ok=True)
    monkeypatch.chdir(pytester.path / directory)

    result = run("-k", "test_1", *([] if directory == "." else [".."]))
    assert_error(result, left_out(path + below, [f"{path}{below}::test_2"], argument + below))
    assert_passed(run(argument + below), 2)


#: A plugin that collects the classes in the dict that a function returns whose name begins with "around_".
AROUND = """
import types

import pytest


class Around(pytest.Collector):
    def collect(self):
        for name in vars(self.obj):
            yield pytest.Class.from_parent(self, name=name)


def pytest_pycollect_makeitem(collector, name, obj):
    if name.startswith("around_"):
        around = Around.from_parent(collector, name=name)
        around.obj = types.SimpleNamespace(**obj())
        return around
"""

#: The names of a class, last, and of what is around it in the module, and whether pytest finds the class by them: it cuts an
#: argument at each "::" up to its first "[".  A name that begins with "around_" is that of a collector of the plugin, the
#: others are names of classes.
NAMES = {
    "a bracket in the outer class": (["TestK[1]", "TestInner"], False),
    "a bracket alone two classes above": (["Test[K", "TestMiddle", "TestInner"], False),
    "a bracket in a collector of a plugin": (["around_[1]", "TestInner"], False),
    "colons in the outer class": (["Test::K", "TestInner"], False),
    "colons two classes above": (["Test::K", "TestMiddle", "TestInner"], False),
    "colons in a collector of a plugin": (["around_::x", "TestInner"], False),
    "colons in the class": (["TestK", "Test::Inner"], False),
    "a bracket in the class": (["TestK", "TestInner[1]"], True),
    "a bracket and then colons in the class": (["TestK", "TestInner[a::b]"], True),
    # Only what follows the first "[" of the argument is kept whole.
    "a bracket in the outer class and one in the class": (["TestK[1]", "TestInner[2]"], False),
    "one colon in the outer class": (["Test:K", "TestInner"], True),
    # pytest cuts ":::" after its first two colons.
    "one colon at the end of the outer class": (["TestK:", "TestInner"], False),
    "one name for both classes": (["TestK", "TestK"], True),
}


@BOTH
@pytest.mark.parametrize(
    "case, directory",
    [(case, "sub") for case in NAMES] + [("a bracket in the outer class", "a[1]"), ("a bracket in the class", "a[1]")],
)
def test_error_names_the_class_only_where_pytest_finds_it_by_its_names(pytester, run, monkeypatch, case, directory):
    names, found = NAMES[case]
    pytester.makeini(INI)
    pytester.makeconftest(AROUND)
    (pytester.mkdir(directory) / "test_p.py").write_text(
        module(
            f"""
            class Methods:
                def test_1(self):
                    pass

                def test_2(self):
                    pass


            # pytest takes the name of a class from what is around it, not from the class.
            *around, name = {names!r}
            made = pytest.mark.wave_group(by="class", no_partial_selection=True)(type("Made", (Methods,), {{}}))
            for outer in reversed(around):
                inside = {{name: made}}
                made = (lambda inside=inside: inside) if outer.startswith("around_") else type("Made", (), inside)
                name = outer
            globals()[name] = made


            def test_other():
                pass
            """,
            asks="",
        )
    )
    key = "::".join([f"{directory}/test_p.py", *names])
    argument = "::".join(["test_p.py", *names]) if found else "test_p.py"
    others = "" if found else ", which runs the other tests there as well"
    if directory == "sub":
        command = f"sub/{argument}{others}"
    else:
        command = f"{argument} in the directory '{directory}'{others} {NOTE}"

    # The key of the group has the names as they are.
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], command))
    monkeypatch.chdir(pytester.path / directory)
    result = run(argument)
    assert_passed(result, 2 if found else 3)
    assert {f"{key}::test_1", f"{key}::test_2"} <= set(result.outcomes)


@BOTH
def test_error_names_the_class_where_a_collector_in_it_gives_a_test_of_it(pytester, run):
    hook = """
    class Slow(pytest.Collector):
        def collect(self):
            self.config.rootpath.joinpath("given").touch()
            return [pytest.Function.from_parent(self.parent, name="test_2")]


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        return Slow.from_parent(collector, name="slow") if name == "test_2" else made
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), functions("test_3"), asks=""))

    # The parent of test_2 is the class, but the report that lists it is that of a collector in the class.
    assert_error(run("-k", "not test_1"), left_out(KEY, [f"{KEY}::test_1"], KEY))
    assert (pytester.path / "given").exists()
    assert_passed(run(KEY), 2)


@BOTH
def test_error_names_a_class_by_its_name_in_the_report_where_a_plugin_gives_it_another(pytester, run):
    pytester.makeini(INI)
    # pytest-pyspec does so with --pyspec: it shows the tests and their classes by these names.
    pytester.makeconftest(
        """
        import pytest


        def pytest_collection_modifyitems(items):
            for item in items:
                item.name = item.name.removeprefix("test_")
                if isinstance(item.parent, pytest.Class):
                    item.parent.name = "an Account"
        """
    )
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), functions("test_other"), asks=""))

    assert_error(run(f"{KEY}::test_1"), left_out(KEY, [f"{KEY}::test_2"], KEY))
    assert_passed(run(KEY), 2)


@BOTH
def test_error_names_the_class_of_a_module_that_pytest_collects_twice(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_a"), class_k(TEST_1, method("test_2")), asks=""))

    # pytest collects the one Module object twice, with a class object of its own each time, and a test is selected in each.  The
    # first that is left out is in the first class object, which the last report of the module does not list.
    result = run("--keep-duplicates", "-k", "test_1", "test_m.py", f"{KEY}::test_1")
    assert_error(result, left_out(KEY, [f"{KEY}::test_2"], KEY))


@BOTH
@pytest.mark.parametrize("directory", ["sub", "a[1]"])
def test_path_in_the_error_is_that_of_the_file_also_where_a_test_has_a_path_of_its_own(pytester, run, monkeypatch, directory):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        import pytest


        class Check(pytest.Item):
            def runtest(self):
                pass

            def reportinfo(self):
                return self.path, None, self.name


        def pytest_pycollect_makeitem(collector, name, obj):
            if name.startswith("check_"):
                return Check.from_parent(collector, name=name, path=collector.path.parent / "data" / "check.yaml")
        """
    )
    (pytester.mkdir(directory) / "test_m.py").write_text(module(functions("test_a", "check_data")))
    key = f"{directory}/test_m.py"
    command = key if directory == "sub" else f"test_m.py in the directory '{directory}' {NOTE}"

    assert_error(run("-k", "test_a"), left_out(key, [f"{key}::check_data"], command))
    monkeypatch.chdir(pytester.path / directory)
    assert_passed(run("test_m.py"), 2)


#: A class of a plugin, with two tests, that allows no partial selection.  Its path is that of a file of data.
SUITE = """
class Passes(pytest.Item):
    def runtest(self):
        pass


class Suite(pytest.Class):
    @classmethod
    def from_parent(cls, parent, **arguments):
        suite = super().from_parent(parent, name="Suite", path=parent.path / "suite.yaml", **arguments)
        suite.add_marker(pytest.mark.wave_group(by="class", no_partial_selection=True))
        return suite

    def collect(self):
        return [Passes.from_parent(self, name=name) for name in ("test_1", "test_2")]
"""


#: The same with the path of its directory: then it is in no file, while one with a path of its own counts as a file.
SUITE_IN_NO_FILE = SUITE.replace('parent.path / "suite.yaml"', "parent.path")


def in_a_directory(name: str, kind: str = "pytest.Dir") -> str:
    """A plugin that makes such a class in the directory of this name, with no file above it."""
    return f"""
        class Folder({kind}):
            def collect(self):
                return [Suite.from_parent(self)]


        @pytest.hookimpl(tryfirst=True)
        def pytest_collect_directory(path, parent):
            return Folder.from_parent(parent, path=path) if path.name == {name!r} else None
    """


#: Where a plugin puts such a class with no file above it: the hook that does, the node id of the class, the directory of the
#: run, the argument, and what the error says after it.
WITHOUT_A_FILE = {
    "in a directory": (in_a_directory("inner"), "inner::Suite", ".", "inner", ""),
    "in a directory beside that of the run": (in_a_directory("inner"), "inner::Suite", "elsewhere", "../inner", ""),
    "in a directory with a hyphen first": (in_a_directory("-x"), "-x::Suite", ".", "./-x", ""),
    # pytest takes no path to the directory, and in the one above it, the directory is not told from the others there.
    "in a directory with a bracket": (in_a_directory("a[1]"), "a[1]::Suite", ".", ".", " in the directory '.'"),
    "in a package": (in_a_directory("pkg", "pytest.Package"), "pkg::Suite", ".", "pkg", ""),
    "in a package, where a hook adds its tests": (
        """
        def pytest_collection_modifyitems(session, items):
            package = pytest.Package.from_parent(session, path=session.path / "pkg")
            items.extend(Suite.from_parent(package).collect())
        """,
        "pkg::Suite",
        ".",
        "pkg",
        "",
    ),
    "directly under the session": (
        """
        def pytest_collection_modifyitems(session, items):
            items.extend(Suite.from_parent(session).collect())
        """,
        "::Suite",
        ".",
        ".",
        "",
    ),
}


@BOTH
@pytest.mark.parametrize("case", list(WITHOUT_A_FILE))
def test_error_gives_the_directory_for_a_class_that_a_plugin_makes_with_no_file_above_it(pytester, run, monkeypatch, case):
    # pytest takes no names after a directory: "directory argument cannot contain :: selection parts".
    hook, key, start, argument, directory = WITHOUT_A_FILE[case]
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE, hook, asks=""))
    for name in "inner", "elsewhere", "-x", "a[1]":
        pytester.mkdir(name)
    pytester.mkpydir("pkg")
    monkeypatch.chdir(pytester.path / start)

    command = f"{argument}{directory}, which runs the other tests there as well{f' {NOTE}' if directory else ''}"
    assert_error(run("-k", "test_1", argument), left_out(key, [f"{key}::test_2"], command))
    result = run(argument)
    assert_passed(result, 2)
    assert set(result.outcomes) == {f"{key}::test_1", f"{key}::test_2"}


@BOTH
def test_classes_that_a_plugin_makes_with_no_file_above_them_in_two_directories_are_two_groups(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE, in_a_directory("suites"), asks=""))
    for name in "inner", "outer":
        (pytester.mkdir(name) / "suites").mkdir()

    # The two directories have one name, and tests of the same names, and one of each is selected.
    result = run("-k", "(inner and test_1) or (outer and test_2)")
    command = "inner/suites, which runs the other tests there as well"
    assert_error(result, left_out("inner/suites::Suite", ["inner/suites::Suite::test_2"], command))


@BOTH
def test_classes_of_one_node_id_with_no_file_above_them_in_two_directories_are_one_group(pytester, run):
    hook = in_a_directory("suites").replace("Suite.from_parent(self)", 'Suite.from_parent(self, nodeid="suite")')
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE, hook, asks=""))
    for name in "inner", "outer":
        (pytester.mkdir(name) / "suites").mkdir()

    # Each test of the group counts, also beside one with its node id.
    assert run().outcomes == {"suite::test_1": "passed, passed", "suite::test_2": "passed, passed"}
    assert_error(run("-k", "inner"), "but the run leaves out suite::test_1, suite::test_2: ")


@BOTH
@pytest.mark.parametrize("given", ["", ".collect()"], ids=["the class", "its tests"])
def test_classes_of_one_node_id_and_one_path_in_two_files_are_one_group(pytester, run, given):
    hook = f"""
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "Suite":
            return Suite.from_parent(collector, nodeid="suite"){given}
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE.replace("parent.path /", "parent.config.rootpath /"), hook, asks=""))
    for name in "inner", "outer":
        (pytester.mkpydir(name) / "test_m.py").write_text(functions("Suite"))

    # The path is that of the file of data, which the plugin gives both.  The two files have one name, and are no copies of one file.
    assert_all_passed(run(), 4)
    error = "group 'suite' of wave 'main' allows no partial selection", "leaves out suite::test_1, suite::test_2:"
    for name in "inner", "outer":
        assert_error(run("-k", name), *error)


@BOTH
def test_classes_of_one_node_id_in_two_files_are_one_group_without_a_copy_of_either_file(pytester, run):
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "included":
            return pytest.Module.from_parent(collector, path=collector.path.with_name(obj))
        if name == "Suite":
            return Suite.from_parent(collector, nodeid="suite")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE, hook, asks=""))
    pytester.makepyfile(test_m=functions("Suite"), test_n=functions("Suite"))

    # test_a.py includes one of the two files, and no test in that copy is selected.
    for name in "test_m.py", "test_n.py":
        pytester.makepyfile(test_a=functions("test_own") + f"\n\nincluded = {name!r}\n")
        assert_all_passed(run("-k", "test_own or not test_a"), 5)


@BOTH
@pytest.mark.parametrize("base", ["pytest.File", "pytest.Collector"])
def test_classes_of_one_node_id_in_two_files_of_a_plugin_are_one_group(pytester, run, base):
    hook = f"""
    class Suites({base}):
        def collect(self):
            return [Suite.from_parent(self, nodeid="suite")]


    def pytest_collect_file(file_path, parent):
        if file_path.suffix == ".suite":
            return Suites.from_parent(parent, name=file_path.name, path=file_path)
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE, hook, asks=""))
    for name in "a.suite", "b.suite":
        (pytester.path / name).touch()

    # pytest_collect_file may give a collector that is no pytest.File.
    assert_all_passed(run(), 4)
    error = "group 'suite' of wave 'main' allows no partial selection", "leaves out suite::test_1, suite::test_2:"
    for name in "a.suite", "b.suite":
        assert_error(run("-k", name), *error)


@BOTH
@pytest.mark.parametrize("around", ["session", "directory"])
def test_classes_of_one_name_that_a_hook_adds_in_one_collector_are_two_groups(pytester, run, around):
    hook = """
    def pytest_collection_modifyitems(session, items):
        directory = items[0].getparent(pytest.Directory)
        for name in ("a", "b"):
            items.extend(Suite.from_parent(AROUND, nodeid=f"{name}.yaml::Suite").collect())
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE, hook.replace("AROUND", around), asks=""))
    pytester.makepyfile(test_m=functions("test_other"))

    # No report lists the two classes, which have one name.  Their node ids tell them apart.
    assert_passed(run(), 5)
    for name in "ab":
        key = f"{name}.yaml::Suite"
        error = left_out(key, [f"{key}::test_2"], "., which runs the other tests there as well")
        assert_error(run("--deselect", f"{key}::test_2"), error)


#: Runs the tests of each class with a second backend as well, for which it makes another class of the module.
SECOND_BACKEND = """
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(session, items):
    cls = items[0].parent
    again = pytest.Class.from_parent(cls.parent, name=NAME, nodeid=NODEID)
    again.obj = cls.obj
    again.own_markers.extend(cls.own_markers)
    items.extend(session.genitems(again))
"""


@BOTH
def test_class_that_a_hook_makes_with_the_name_of_another_is_a_group_of_its_own(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(SECOND_BACKEND.replace("NAME", "cls.name").replace("NODEID", 'f"{cls.nodeid}@sqlite"'))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), asks=""))

    # No report lists the class that the hook makes.
    assert_passed(run(), 4)
    for key, command in (KEY, KEY), (f"{KEY}@sqlite", "test_m.py, which runs the other tests there as well"):
        assert_error(run("--deselect", f"{key}::test_2"), left_out(key, [f"{key}::test_2"], command))


#: The same with the node id of the class, and the session collects the other class while it collects the module.
BACKEND_BEFORE_THE_END = """
import pytest

AGAIN = []


@pytest.hookimpl(wrapper=True)
def pytest_pycollect_makeitem(collector, name):
    made = yield
    if name == "TestK":
        again = pytest.Class.from_parent(collector, name="TestK@sqlite", nodeid=made.nodeid)
        again.obj = made.obj
        again.own_markers.extend(made.own_markers)
        AGAIN.extend(collector.session.genitems(again))
    return made


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    items.extend(AGAIN)
"""


@BOTH
@pytest.mark.parametrize(
    "hook",
    [SECOND_BACKEND.replace("NAME", 'f"{cls.name}@sqlite"').replace("NODEID", "cls.nodeid"), BACKEND_BEFORE_THE_END],
    ids=["collected at the end", "collected before"],
)
def test_class_that_a_hook_makes_with_the_node_id_of_another_is_of_its_group(pytester, run, hook):
    pytester.makeini(INI)
    pytester.makeconftest(hook)
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), asks=""))

    # The names of the two classes alone tell them apart.
    assert_all_passed(run(), 4)
    error = left_out(KEY, [f"{KEY}::test_1", f"{KEY}::test_2"], "test_m.py, which runs the other tests there as well")
    for expression in "sqlite", "not sqlite":
        assert_error(run("-k", expression), error)


@BOTH
def test_class_that_a_hook_makes_with_the_node_id_of_another_is_not_collected_for_the_check(pytester, run):
    hook = """
    def pytest_collection_modifyitems(items):
        cls = items[0].parent
        again = pytest.Class.from_parent(cls.parent, name=f"{cls.name}@sqlite", nodeid=cls.nodeid)
        again.own_markers.extend(cls.own_markers)
        items += [Check.from_parent(again, name=item.name) for item in items]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), asks=""))

    # A report lists the other class with this node id.  The module has none with this name, so its collection would fail.
    assert_all_passed(run(), 4)


@BOTH
@pytest.mark.parametrize("kind", ["pytest.Dir", "pytest.Package", "Folder"])
def test_directory_around_a_class_with_no_file_above_it_is_not_collected_for_the_check(pytester, run, kind):
    folder = """
    class Folder(pytest.Collector):  # pytest_collect_directory need not give a pytest.Directory
        def __init__(self, **kwargs):
            super().__init__(name="inner", nodeid="inner", **kwargs)

        def collect(self):
            raise ValueError("the directory is collected")


    @pytest.hookimpl(tryfirst=True)
    def pytest_collect_directory(path, parent):
        return Folder.from_parent(parent, path=path) if path.name == "inner" else None
    """
    hook = f"""
    def pytest_collection_modifyitems(items):
        top = items[0].getparent(pytest.Directory)
        inner = {kind}.from_parent(top, path=top.path / "inner")
        items.extend(Suite.from_parent(inner, nodeid=inner.nodeid).collect())
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE_IN_NO_FILE, *([folder] if kind == "Folder" else []), hook, asks=""))
    pytester.makepyfile(test_m=functions("test_m"))
    inner = pytester.mkpydir("inner") if kind == "pytest.Package" else pytester.mkdir("inner")
    (inner / "conftest.py").write_text('raise ValueError("the conftest is loaded")\n')

    # The report of the directory of the run lists the other one, which pytest does not collect for this argument.
    assert_passed(run("test_m.py"), 3)


@BOTH
def test_collector_with_the_node_id_of_the_directory_of_a_selected_test_is_not_collected_for_the_check(pytester, run):
    hook = """
    class Suites(pytest.Collector):
        def collect(self):
            raise ValueError("the suites are collected")


    def pytest_collect_file(file_path, parent):
        if file_path.name == "suites.yaml":
            return Suites.from_parent(parent, name=file_path.name, path=parent.path, nodeid=parent.nodeid)


    def pytest_collection_modifyitems(items):
        items.extend(Suite.from_parent(items[0].getparent(pytest.Directory)).collect())
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE_IN_NO_FILE, hook, asks=""))
    pytester.makepyfile(test_m=functions("test_1"))
    (pytester.path / "suites.yaml").touch()

    # The class is in no file.  The report of the directory lists the collector, which pytest does not collect for this argument.
    assert_passed(run("test_m.py"), 3)
    # Without the argument pytest collects it, and that fails.
    assert run().ret == pytest.ExitCode.INTERRUPTED


@BOTH
@pytest.mark.parametrize("kind", ["class", "module"])
def test_groups_of_one_node_id_in_a_collector_of_a_file_that_is_no_pytest_file_are_one(pytester, run, kind):
    hook = f"""
    class Part(pytest.Module):
        collect = Suite.collect

        @classmethod
        def from_parent(cls, parent):
            part = super().from_parent(parent, name="Suite", path=parent.path, nodeid="suites.yaml::Suite")
            part.add_marker({ASKS})
            return part


    class Block(pytest.Collector):
        def collect(self):
            yield {"Suite" if kind == "class" else "Part"}.from_parent(self)


    class Outer(pytest.Collector):
        def collect(self):
            for name in "block_1", "block_2":
                yield Block.from_parent(self, name=name, nodeid=self.nodeid)


    def pytest_collect_file(file_path, parent):
        if file_path.name == "suites.yaml":
            return Outer.from_parent(parent, name=file_path.name, path=file_path, nodeid=file_path.name)
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE, hook, asks=""))
    (pytester.path / "suites.yaml").touch()

    # pytest_collect_file may give such a collector.  pytest collects the block that the argument names, and the check the other.
    assert_all_passed(run("suites.yaml"), 4)
    key, command = "suites.yaml::Suite", "suites.yaml" if kind == "module" else "., which runs the other tests there as well"
    error = left_out(key, [f"{key}::test_1", f"{key}::test_2"], command)
    for name in "block_1", "block_2":
        assert_error(run(f"suites.yaml::{name}"), error)


@BOTH
@pytest.mark.parametrize("name", ["checks_a", "checks_b"])
def test_classes_that_a_plugin_makes_of_two_files_in_no_package_are_two_groups(pytester, run, name):
    hook = """
    def pytest_collect_file(file_path, parent):
        if file_path.name.startswith("checks_"):
            return Suite.from_parent(parent, path=file_path, nodeid=f"{file_path.name}::Suite")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE.replace('path=parent.path / "suite.yaml", ', ""), hook, asks=""))
    pytester.makepyfile(checks_a="", checks_b="")

    # With --pyargs pytest puts no directory around them: only the report of the session lists them, from which nothing is read.
    arguments = "-o", "pythonpath=.", "--pyargs", "checks_a", "checks_b"
    assert_passed(run(*arguments), 4)
    key = f"{name}.py::Suite"
    error = left_out(key, [f"{key}::test_2"], "., which runs the other tests there as well")
    assert_error(run(*arguments, "--deselect", f"{key}::test_2"), error)


@BOTH
def test_class_that_a_plugin_makes_with_no_file_above_it_in_two_objects_of_its_directory_is_one_class(pytester, run):
    hook = """
    def pytest_collect_file(file_path, parent):
        return Suite.from_parent(parent) if file_path.name == "suite.yaml" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE, hook, asks=""))
    package = pytester.mkpydir("pkg")
    (package / "suite.yaml").touch()
    (package / "test_n.py").write_text(functions("test_n"))

    # With --pyargs, the name of a module and a path make two objects of the package, one of them with a directory above it.
    arguments = "--pyargs", "pkg.test_n", "pkg/suite.yaml"
    assert_passed(run(*arguments), 3)
    error = left_out("pkg::Suite", ["pkg::Suite::test_2"], "pkg, which runs the other tests there as well")
    assert_error(run("-k", "test_n or test_1", *arguments), error)


#: A hook that adds what such a class in the directory inner collects at the end, so that no report lists the class.
ADDS_WHAT_IS_IN_THE_CLASS = """
def pytest_collection_modifyitems(session, items):
    folder = pytest.Dir.from_parent(session, path=session.path / "inner")
    items.extend(session.genitems(Suite.from_parent(folder)))
"""


@BOTH
@pytest.mark.parametrize("hook", [in_a_directory("inner"), ADDS_WHAT_IS_IN_THE_CLASS], ids=["in its report", "added"])
def test_error_gives_the_directory_for_a_class_that_a_plugin_makes_around_files(pytester, run, hook):
    tests = 'return [Passes.from_parent(self, name=name) for name in ("test_1", "test_2")]'
    files = """yield Rows.from_parent(self, path=self.parent.path / "one.csv")
        yield Deep.from_parent(self, path=self.parent.path / "deep")


class Deep(pytest.Dir):
    def collect(self):
        yield Rows.from_parent(self, path=self.path / "two.csv")


class Rows(pytest.File):
    def collect(self):
        yield Passes.from_parent(self, name="row")"""
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE.replace(tests, files), hook, asks=""))
    deep = pytester.mkdir("inner") / "deep"
    deep.mkdir()
    for path in deep.parent / "one.csv", deep / "two.csv":
        path.touch()

    # The class has no file above it, and pytest finds neither the files nor the directory in it by their paths.
    error = left_out("inner::Suite", ["inner/deep/two.csv::row"], "inner, which runs the other tests there as well")
    assert_error(run("-k", "one", "inner"), error)
    result = run("inner")
    assert_passed(result, 2)
    assert set(result.outcomes) == {"inner/one.csv::row", "inner/deep/two.csv::row"}


@BOTH
def test_collector_with_no_file_above_it_is_collected_for_the_check_of_a_module_in_it(pytester, run):
    # A plugin collects test_m.py once more, and a hook gives a test from there in the report of test_n.py.
    hooks = """
    class Again(pytest.Collector):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.path / "test_m.py")]


    def pytest_collect_file(file_path, parent):
        return Again.from_parent(parent, name="again") if file_path.name == "again.txt" else None


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name != "test_n":
            return made
        (module,) = Again.from_parent(collector.parent, name="again").collect()
        return [*made, pytest.Function.from_parent(module, name="test_1")]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hooks, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1", "test_2")), test_n=functions("test_n"))
    (pytester.path / "again.txt").touch()

    # The report of the directory lists the collector.
    error = "group 'test_m.py' of wave 'main' allows no partial selection", "leaves out test_m.py::test_1, test_m.py::test_2: "
    assert_error(run("test_m.py", "test_n.py"), *error)
    # It has the path of the directory, so test_m.py in it is the file itself, and what pytest collects of the file is of one group.
    assert_error(run("-k", "again"), *error)
    assert_all_passed(run(), 6)


@BOTH
def test_file_that_two_classes_with_no_file_above_them_collect_is_one_in_each(pytester, run):
    rows = """
    class Rows(pytest.File):
        def collect(self):
            return [Passes.from_parent(self, name=name) for name in ("test_1", "test_2")]


    class Folder(pytest.Dir):
        def collect(self):
            for name in "first", "second":
                suite = Suite.from_parent(self, nodeid=f"{self.nodeid}::{name}")
                suite.name = name
                yield suite


    @pytest.hookimpl(tryfirst=True)
    def pytest_collect_directory(path, parent):
        return Folder.from_parent(parent, path=path) if path.name == "inner" else None
    """
    tests = 'return [Passes.from_parent(self, name=name) for name in ("test_1", "test_2")]'
    file = 'yield Rows.from_parent(self, path=self.parent.path / "rows.csv")'
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE.replace(tests, file), rows, asks=""))
    (pytester.mkdir("inner") / "rows.csv").touch()

    # The file has one node id in the two classes, and so have its tests, of which each class leaves out another one.
    error = left_out("inner::first", ["inner/rows.csv::test_2"], "inner, which runs the other tests there as well")
    assert_error(run("-k", "(first and test_1) or (second and test_2)", "inner"), error)
    result = run("-k", "second", "inner")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert result.outcomes == dict.fromkeys(["inner/rows.csv::test_1", "inner/rows.csv::test_2"], "passed")


#: A plugin that gives the class above the node id of the module around it, for a function called Suite, and one that gives
#: that of the class around them to two collectors, each with such a class, for two methods.
SHARES_A_NODE_ID = SUITE + """

class Block(pytest.Collector):
    def collect(self):
        yield Suite.from_parent(self)


def pytest_pycollect_makeitem(collector, name, obj):
    if name == "Suite":
        return Suite.from_parent(collector, nodeid=collector.nodeid)
    if name.startswith("block_"):
        return Block.from_parent(collector, name=name, nodeid=collector.nodeid)
"""

#: Which of them a module has, the tests to select, the key of the group, the tests left out, that of the other class with the
#: name of the selected one among them, and the command: the names of one of the two classes would not run the tests of the other.
SHARED = {
    "a class with the node id of its module": (functions("Suite"), "test_1", "test_m.py", ["test_2"], "test_m.py::Suite"),
    "a class in each of two collectors with the node id of the class around them": (
        "class TestOuter:\n    def block_1(self):\n        pass\n\n    def block_2(self):\n        pass\n",
        "block_1 and test_1",
        "test_m.py::TestOuter::Suite",
        ["test_2", "test_1"],
        "test_m.py, which runs the other tests there as well",
    ),
}


@BOTH
@pytest.mark.parametrize("case", list(SHARED))
def test_error_says_how_to_run_a_class_with_the_node_id_of_a_collector_around_it(pytester, run, case):
    source, selected, key, others, command = SHARED[case]
    pytester.makeini(INI)
    pytester.makeconftest(module(SHARES_A_NODE_ID, asks=""))
    pytester.makepyfile(test_m=module(source, functions("test_other"), asks=""))

    assert_error(run("-k", selected), left_out(key, [f"{key}::{test}" for test in others], command))
    result = run(command.partition(",")[0])
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    # The tests of the two classes have one node id each, and their outcomes stand together.
    outcome = ", ".join(["passed"] * len(others))
    beside = {} if "::" in command else {"test_m.py::test_other": "passed"}
    assert result.outcomes == {f"{key}::test_1": outcome, f"{key}::test_2": outcome, **beside}


#: A plugin whose file, one whose name begins with "test_x.doc", holds two modules in a collector called chapter.  Each has the
#: tests of cells.py.  NAMES stands for the names of the two, and NODEID for the node id of the one called name.
MODULES_IN_A_FILE = """
import importlib

import pytest


class Document(pytest.File):
    def collect(self):
        yield Chapter.from_parent(self, name="chapter")


class Chapter(pytest.Collector):
    def collect(self):
        for name in NAMES:
            yield Part.from_parent(self, path=self.path, name=name, nodeid=NODEID)


class Part(pytest.Module):
    def _getobj(self):
        return importlib.import_module("cells")


def pytest_collect_file(file_path, parent):
    if file_path.name.startswith("test_x.doc"):
        return Document.from_parent(parent, path=file_path)
"""

#: The name of the first module, the node ids of the two, the key of the group of the first, and the argument of the command.
#: Where pytest finds the module, it finds it by its name in the chapter, not by its node id.
MODULES = {
    "node ids that begin with that of the file": (
        "first",
        'f"{self.nodeid}::{name}"',
        "test_x.doc::chapter::first",
        "test_x.doc::chapter::first",
    ),
    "node ids of their own": ("first", 'f"document:{name}"', "document:first", "test_x.doc::chapter::first"),
    "colons in the name": ("a::first", 'f"document:{name}"', "document:a::first", "test_x.doc"),
    # pytest gives a module without a node id that of its path.  The two are one group then.
    "the node id of the file": ("first", "None", "test_x.doc", "test_x.doc"),
}
if os.name != "nt":
    # pytest cuts ":::" after its first two colons.
    MODULES["a colon at the end of the name of the file"] = ("first", 'f"document:{name}"', "document:first", "test_x.doc:")


@BOTH
@pytest.mark.parametrize("case", list(MODULES))
def test_error_says_how_to_run_a_module_that_a_plugin_makes_in_a_file_of_its_own(pytester, run, case):
    name, nodeid, key, argument = MODULES[case]
    pytester.makeini(INI)
    names = repr([name, "second"])
    pytester.makeconftest(MODULES_IN_A_FILE.replace("NAMES", names).replace("NODEID", nodeid))
    pytester.makepyfile(cells=module(functions("test_1", "test_2")))
    (pytester.path / argument.partition("::")[0]).touch()
    alone = "::" in argument or key == "test_x.doc"
    others = {} if alone else {"document:second::test_1": "passed", "document:second::test_2": "passed"}

    # Where the two are one group, the test_1 of the second is left out too, which has the node id of the selected one.
    tests = [f"{key}::test_2", f"{key}::test_1"] if key == "test_x.doc" else [f"{key}::test_2"]
    error = left_out(key, tests, argument + (", which runs the other tests there as well" if others else ""))
    assert_error(run("-k", "first and test_1"), error)
    result = run(argument)
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    # The tests of two modules with one node id have one node id each, and their outcomes stand together.
    outcome = "passed, passed" if key == "test_x.doc" else "passed"
    assert result.outcomes == {f"{key}::test_1": outcome, f"{key}::test_2": outcome, **others}


@BOTH
def test_error_says_how_to_run_a_class_of_a_module_that_a_plugin_makes_in_a_file_of_its_own(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(MODULES_IN_A_FILE.replace("NAMES", '["first", "second"]').replace("NODEID", 'f"document:{name}"'))
    pytester.makepyfile(cells=module(functions("test_top"), class_k(TEST_1, TEST_1.replace("test_1", "test_2")), asks=""))
    (pytester.path / "test_x.doc").touch()

    # The names go from the file to the class: the chapter, the module and the class.
    key, argument = "document:first::TestK", "test_x.doc::chapter::first::TestK"
    assert_error(run("-k", "first and test_1"), left_out(key, [f"{key}::test_2"], argument))
    result = run(argument)
    assert_passed(result, 2)
    assert set(result.outcomes) == {f"{key}::test_1", f"{key}::test_2"}


@BOTH
def test_error_names_the_file_around_a_module_to_which_a_plugin_gives_another_path(pytester, run):
    conftest = MODULES_IN_A_FILE.replace("NAMES", '["first"]').replace("NODEID", 'f"{self.nodeid}::{name}"')
    assert conftest.count("path=self.path,") == 1
    pytester.makeini(INI)
    pytester.makeconftest(conftest.replace("path=self.path,", 'path=self.path.with_name("test_x_first.py"),'))
    pytester.makepyfile(cells=module(functions("test_1", "test_2")))
    (pytester.path / "test_x.doc").touch()

    # There is no file at this path.  pytest finds the module by the path of the file around it and the names after that.
    key = "test_x.doc::chapter::first"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], key))
    assert_passed(run(key), 2)
    pytester.makepyfile(cells=module(class_k(TEST_1, method("test_2")), asks=""))
    assert_error(run("-k", "test_1"), left_out(f"{key}::TestK", [f"{key}::TestK::test_2"], f"{key}::TestK"))
    assert_passed(run(f"{key}::TestK"), 2)


@BOTH
def test_error_gives_the_path_alone_for_a_class_of_a_module_with_the_node_id_of_the_file(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(MODULES_IN_A_FILE.replace("NAMES", '["first", "second"]').replace("NODEID", "None"))
    pytester.makepyfile(cells=module(functions("test_top"), class_k(TEST_1, TEST_1.replace("test_1", "test_2")), asks=""))
    (pytester.path / "test_x.doc").touch()

    # The classes of the two modules have one node id, so they are one group, and the whole of one is a part of it.
    key = "test_x.doc::TestK"
    for selected, others in ("first and test_1", ["test_2", "test_1"]), ("first", ["test_1", "test_2"]):
        error = left_out(key, [f"{key}::{test}" for test in others], "test_x.doc, which runs the other tests there as well")
        assert_error(run("-k", selected), error)
    # pytest collects only the class that a run names.  The other is in a module with the node id of the file, which is around the first.
    error = left_out(key, [f"{key}::test_1", f"{key}::test_2"], "test_x.doc, which runs the other tests there as well")
    for name in "first", "second":
        assert_error(run(f"test_x.doc::chapter::{name}::TestK"), error)
    result = run("test_x.doc")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    tests = f"{key}::test_1", f"{key}::test_2", "test_x.doc::test_top"
    assert result.outcomes == dict.fromkeys(tests, "passed, passed")


@BOTH
def test_error_gives_the_path_alone_for_a_module_whose_node_id_another_has(pytester, run):
    # Two chapters with the node id of the file, so that the modules of one name in them are one group.
    two = 'yield from (Chapter.from_parent(self, name=name, nodeid=self.nodeid) for name in ("one", "two"))'
    chapters = MODULES_IN_A_FILE.replace('yield Chapter.from_parent(self, name="chapter")', two)
    pytester.makeini(INI)
    conftest = chapters.replace("NAMES", '["first", "second"]').replace("NODEID", 'f"{self.nodeid}::{name}"')
    pytester.makeconftest(conftest)
    pytester.makepyfile(cells=module(functions("test_1", "test_2")))
    (pytester.path / "test_x.doc").touch()

    key, command = "test_x.doc::first", "test_x.doc, which runs the other tests there as well"
    assert_error(run("-k", "one and first and test_1"), left_out(key, [f"{key}::test_2", f"{key}::test_1"], command))
    # pytest collects the chapter that a run names.  The other one has the node id of the file, which is around the module.
    for name in "one", "two":
        assert_error(run(f"test_x.doc::{name}::first"), left_out(key, [f"{key}::test_1", f"{key}::test_2"], command))
    result = run("test_x.doc")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    tests = f"{key}::test_1", f"{key}::test_2", "test_x.doc::second::test_1", "test_x.doc::second::test_2"
    assert result.outcomes == dict.fromkeys(tests, "passed, passed")
    # With one chapter alone the names run the group, since no other module has its node id.
    pytester.makeconftest(conftest.replace('("one", "two")', '["one"]'))
    argument = "test_x.doc::one::first"
    assert_error(run("-k", "first and test_1"), left_out(key, [f"{key}::test_2"], argument))
    assert_passed(run(argument), 2)


@BOTH
def test_modules_with_one_node_id_in_a_file_are_one_group_where_a_run_names_one_of_them(pytester, run):
    conftest = MODULES_IN_A_FILE.replace("NAMES", '["first", "second"]').replace("NODEID", '"document"')
    pytester.makeini(INI)
    pytester.makeconftest(conftest)
    pytester.makepyfile(cells=module(functions("test_1")), first=module(functions("test_1"), asks=""))
    (pytester.path / "test_x.doc").touch()

    # The path alone runs both.  Their tests have one node id, and their outcomes stand together.
    error = left_out("document", ["document::test_1"], "test_x.doc, which runs the other tests there as well")
    for name in "first", "second":
        assert_error(run(f"test_x.doc::chapter::{name}"), error)
    result = run("test_x.doc")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert result.outcomes == {"document::test_1": "passed, passed"}
    # The one that a run does not name is not collected to find out whether it asks: there is no module of the name second.
    pytester.makeconftest(conftest.replace('"cells"', "self.name"))
    assert_passed(run("test_x.doc::chapter::first"), 1)


@BOTH
def test_keyword_on_the_collector_of_a_module_counts_where_the_run_does_not_collect_it(pytester, run):
    makes = "            yield Part.from_parent(self, path=self.path, name=name, nodeid=NODEID)\n"
    marks = f"""            part = Part.from_parent(self, path=self.path, name=name, nodeid="document")
            if name == "second":
                part.add_marker({ASKS})
            yield part
"""
    assert makes in MODULES_IN_A_FILE
    pytester.makeini(INI)
    pytester.makeconftest(MODULES_IN_A_FILE.replace(makes, marks).replace("NAMES", '["first", "second"]'))
    pytester.makepyfile(cells=functions("test_1"))
    (pytester.path / "test_x.doc").touch()

    # The marker that a plugin gives the collector of the second module is read without collecting the module.
    test = "document::test_1"
    assert_error(run("test_x.doc::chapter::first"), disagree(test, test, "document"))


@BOTH
@pytest.mark.parametrize("around", ["chapter", "chapter::inner"])
def test_module_in_a_collector_with_the_node_id_of_the_module_that_a_run_names(pytester, run, around):
    beside = "yield Part.from_parent(self, path=self.path, name='alone', nodeid='document')\n        "
    chapter = 'yield Chapter.from_parent(self, name="chapter"'
    conftest = MODULES_IN_A_FILE.replace(f"{chapter})", f'{beside}{chapter}, nodeid="document")')
    pytester.makeini(INI)
    if around == "chapter::inner":
        inner = """if self.name == "chapter":
            yield Chapter.from_parent(self, name="inner", nodeid=self.nodeid)
            return
"""
        conftest = conftest.replace("for name in NAMES:", f"{inner}        for name in NAMES:")
    pytester.makeconftest(conftest.replace("NAMES", '["first"]').replace("NODEID", "self.nodeid"))
    pytester.makepyfile(cells=module(functions("test_1")))
    (pytester.path / "test_x.doc").touch()

    # pytest does not collect the chapter for the module beside it, though it has the node id of that as well.
    error = left_out("document", ["document::test_1"], "test_x.doc, which runs the other tests there as well")
    for name in "alone", f"{around}::first":
        assert_error(run(f"test_x.doc::{name}"), error)


@BOTH
@pytest.mark.parametrize("nodeid", ["::describe_block", ""], ids=["a node id of its own", "the node id of the module"])
def test_error_names_the_module_that_a_plugin_makes_in_a_file_of_its_own_not_a_block_in_it(pytester, run, nodeid):
    # The block that another plugin makes in the module is a pytest.Module too, and holds the first test left out.
    pytester.makeini(INI)
    chapters = MODULES_IN_A_FILE.replace("NAMES", '["first", "second"]').replace("NODEID", 'f"document:{name}"')
    describe = DESCRIBE.replace("{parent.nodeid}::{function.__name__}", f"{{parent.nodeid}}{nodeid}")
    pytester.makeconftest(describe + chapters)
    block = "def describe_block():\n    def it_works():\n        pass\n\n    return locals()\n"
    pytester.makepyfile(cells=module(functions("test_top"), block))
    (pytester.path / "test_x.doc").touch()

    key, test, argument = "document:first", f"document:first{nodeid}::it_works", "test_x.doc::chapter::first"
    assert_error(run("-k", "first and test_top"), left_out(key, [test], argument))
    result = run(argument)
    assert_passed(result, 2)
    assert set(result.outcomes) == {f"{key}::test_top", test}


# ------------------------------------------------------------------------------------------------ the keyword's own errors

#: Markers that put the keyword where it is a configuration error, whatever its value: the source of the
#: module and the parts of the error, both with VALUE for the value.
WRONG = {
    "on a method of a group keyed by the module": (
        """
        class TestC:
            @pytest.mark.wave_group(by="module", no_partial_selection=VALUE)
            def test_c(self):
                pass
        """,
        [
            "test_m.py::TestC::test_c: no_partial_selection of a group keyed by the module goes in the module's "
            "pytestmark or on a test or a class directly in the module, not on test_m.py::TestC::test_c: "
            "wave_group(by='module', no_partial_selection=VALUE)"
        ],
    ),
    "on a nested class of a group keyed by the module": (
        """
        class TestC:
            @pytest.mark.wave_group(by="module", no_partial_selection=VALUE)
            class TestInner:
                def test_i(self):
                    pass
        """,
        [
            "test_m.py::TestC::TestInner::test_i: no_partial_selection of a group keyed by the module",
            "not on test_m.py::TestC::TestInner (the marker may come from a base class of it): "
            "wave_group(by='module', no_partial_selection=VALUE)",
        ],
    ),
    "with a name": (
        """
        @pytest.mark.wave_group("database", no_partial_selection=VALUE)
        def test_c():
            pass
        """,
        [
            "test_m.py::test_c: no_partial_selection goes with a group by module or by class, not with a named group: "
            "wave_group('database', no_partial_selection=VALUE)"
        ],
    ),
    'with by="function"': (
        """
        @pytest.mark.wave_group(by="function", no_partial_selection=VALUE)
        def test_c():
            pass
        """,
        [
            'test_m.py::test_c: no_partial_selection goes with a group by module or by class, not with a group by="function": '
            "wave_group(by='function', no_partial_selection=VALUE)"
        ],
    ),
    "on its own": (
        """
        @pytest.mark.wave_group(no_partial_selection=VALUE)
        def test_c():
            pass
        """,
        ["test_m.py::test_c: wave_group marker must have the form", "not wave_group(no_partial_selection=VALUE)"],
    ),
}


@BOTH
@pytest.mark.parametrize("value", ["True", "False"])
@pytest.mark.parametrize("case", list(WRONG))
def test_keyword_in_a_place_or_a_form_not_allowed_whatever_its_value(pytester, run, case, value):
    pytester.makeini(INI)
    source, parts = WRONG[case]
    pytester.makepyfile(test_m=module(functions("test_a"), source.replace("VALUE", value), asks=""))

    assert_error(run(), *(part.replace("VALUE", value) for part in parts))


@BOTH
@pytest.mark.parametrize("value", ["True", "False"])
def test_keyword_on_a_file_group_whatever_its_value(pytester, run, value):
    pytester.makeini(INI)
    # Stands in for pytest-ruff, and a hook gives its check the keyword: by="module" gives it its file group.
    pytester.makeconftest(
        f"""
        import pytest


        class CheckFile(pytest.File):
            def collect(self):
                yield CheckItem.from_parent(self, name="check")


        class CheckItem(pytest.Item):
            def runtest(self):
                pass

            def reportinfo(self):
                return self.path, None, "check"


        def pytest_collect_file(file_path, parent):
            if file_path.name.startswith("test_") and file_path.suffix == ".py":
                return CheckFile.from_parent(parent, path=file_path)


        def pytest_collection_modifyitems(items):
            for item in items:
                if isinstance(item, CheckItem):
                    item.add_marker(pytest.mark.wave_group(by="module", no_partial_selection={value}))
        """
    )
    pytester.makepyfile(test_m=functions("test_a"))

    error = "test_m.py::check: no_partial_selection goes with a group by module or by class, not with a file group"
    assert_error(run(), f"{error}: wave_group(by='module', no_partial_selection={value})")


@BOTH
def test_keyword_on_a_directory_or_a_package_above_the_module(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        import pytest


        def pytest_collectstart(collector):
            if isinstance(collector, pytest.Directory):
                collector.add_marker(pytest.mark.wave_group(by="module", no_partial_selection=True))
        """
    )
    pytester.makepyfile(test_m=functions("test_a"))
    (pytester.mkpydir("pkg") / "test_p.py").write_text(functions("test_a"))

    # A hook can give a directory a marker, and the tests below it have it.  The keyword's places are the module and a
    # test or a class directly in it, so nothing above the module is one.
    place = "goes in the module's pytestmark or on a test or a class directly in the module"
    assert_error(run("test_m.py"), "test_m.py::test_a: no_partial_selection", f"{place}, not on .:")
    assert_error(run("pkg"), "pkg/test_p.py::test_a: no_partial_selection", f"{place}, not on pkg:")
    # So it asks for nothing there: a run that selects only a test with a marker of its own does not have the module checked.
    pytester.makepyfile(test_m=module('@pytest.mark.wave_group(by="module")\n' + functions("test_a"), functions("test_b"), asks=""))
    assert_passed(run("test_m.py", "-k", "test_a"), 1)


@BOTH
def test_marker_of_a_directory_without_the_keyword_does_not_take_it_from_the_closest_one_of_a_test(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        import pytest


        def pytest_collectstart(collector):
            if isinstance(collector, pytest.Directory):
                collector.config.rootpath.joinpath("marked").touch()
                collector.add_marker(pytest.mark.wave_group(by="module"))
        """
    )
    pytester.makepyfile(test_m=module(functions("test_a"), f"@{ASKS}\n" + functions("test_b"), asks=""))

    # test_a has the marker of the directory, and test_b has one of its own as well: that one asks, and its place is the test.
    assert_error(run("test_m.py::test_a"), "test_m.py::test_b and test_m.py::test_a are in one group", "must agree on it")
    assert (pytester.path / "marked").exists()


@BOTH
@pytest.mark.parametrize("value", ["1", '"yes"', "None"])
def test_keyword_with_a_value_other_than_true_or_false(pytester, run, value):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_a"), asks=f'pytest.mark.wave_group(by="module", no_partial_selection={value})'))

    # None is a value as well: it does not mean that the keyword is not given.
    assert_error(run(), "test_m.py::test_a: wave_group marker must have the form")


@BOTH
def test_keyword_on_a_method_or_a_nested_class_of_a_group_by_class(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            """
            class TestC:
                @pytest.mark.wave_group(by="class", no_partial_selection=True)
                def test_c(self):
                    pass

                @pytest.mark.wave_group(by="class", no_partial_selection=True)
                class TestInner:
                    def test_i(self):
                        pass
            """,
            asks="",
        )
    )

    # A group by class takes the keyword from a method and from a nested class as well.  Its only limit is
    # for what a plugin collects inside the class (open item 28).
    assert_passed(run(), 2)


# ------------------------------------------------------------------------------------------------ what is read and classified


@BOTH
def test_keyword_at_module_level_on_a_test_that_is_left_out(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_f=module(
            functions("test_top"),
            "class TestOther:\n    def test_o(self):\n        pass\n",
            f"""
            @{ASKS}
            def test_k():
                pass
            """,
            asks="",
        ),
        test_c=module(
            functions("test_top"),
            """
            @pytest.mark.parametrize("n", [1])
            @pytest.mark.wave_group(by="class", no_partial_selection=True)
            class TestOther:
                def test_o(self, n):
                    pass
            """,
            f"""
            @{ASKS}
            class TestK:
                def test_k(self):
                    pass
            """,
            "class TestLast:\n    def test_l(self):\n        pass\n",
            asks="",
        ),
        test_b=module(
            functions("test_top"),
            f"""
            class Base:
                pytestmark = {ASKS}


            class TestK(Base):
                def test_k(self):
                    pass
            """,
            asks="",
        ),
        test_u=module(
            "import unittest",
            functions("test_top"),
            f"""
            @{ASKS}
            class TestK(unittest.TestCase):
                def test_k(self):
                    pass
            """,
            asks="",
        ),
        test_y=module(
            functions("test_top"),
            """
            @pytest.mark.wave_group(by="class", no_partial_selection=True)
            def test_k():
                pass
            """,
            asks="",
        ),
    )

    # The keyword is only on a function, or on a class, at module level, which the node id leaves out:
    # the module is checked, and the test that is not selected disagrees with the one that is.  The class
    # may inherit the marker from its base class.  A class before or after them that does not ask for the
    # module's group, without a marker or with the keyword by="class", does not decide for the module.
    # A unittest.TestCase is a class like any other.  pytest reads the object of a class once: read again, TestOther would have
    # its parametrization twice.
    assert_error(run("test_f.py::test_top"), disagree("test_f.py::test_k", "test_f.py::test_top", "test_f.py"))
    assert_error(run("test_c.py::test_top"), disagree("test_c.py::TestK::test_k", "test_c.py::test_top", "test_c.py"))
    assert_error(run("test_b.py::test_top"), disagree("test_b.py::TestK::test_k", "test_b.py::test_top", "test_b.py"))
    assert_error(run("test_u.py::test_top"), disagree("test_u.py::TestK::test_k", "test_u.py::test_top", "test_u.py"))
    # by="class" on a function at module level gives it the group of the module, so it asks as well.
    assert_error(run("test_y.py::test_top"), disagree("test_y.py::test_k", "test_y.py::test_top", "test_y.py"))


@BOTH
def test_by_class_in_the_module_checks_its_functions_and_its_classes_apart(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            functions("test_x", "test_y"),
            """
            class TestFlow:
                def test_1(self):
                    pass

                def test_2(self):
                    pass
            """,
            INIT,
            asks='pytest.mark.wave_group(by="class", no_partial_selection=True)',
        ),
        test_o=module(
            """
            @pytest.mark.wave_group(by="module")
            def test_a():
                pass
            """,
            """
            class TestT:
                @pytest.mark.wave("mian")
                def test_typo(self):
                    pass
            """,
            asks='pytest.mark.wave_group(by="class", no_partial_selection=True)',
        ),
    )

    # The functions outside a class form the group of the module, and each class a group of its own.
    assert_error(run("test_m.py::test_x"), left_out("test_m.py", ["test_m.py::test_y"], "test_m.py"))
    result = run("test_m.py::TestFlow::test_1")
    assert_error(result, left_out("test_m.py::TestFlow", ["test_m.py::TestFlow::test_2"], "test_m.py::TestFlow"))
    # The node ids of a class check only that class: the module is not checked, so the class with
    # __init__ that they leave out is not collected, and no warning turns into an error.
    assert_passed(run(*STRICT, "test_m.py::TestFlow::test_1", "test_m.py::TestFlow::test_2"), 2)
    # Checked through a function and through a method, the module and the class: each test is named once.
    result = run("test_m.py::test_x", "test_m.py::test_y", "test_m.py::TestFlow::test_1")
    assert_error(result, left_out("test_m.py::TestFlow", ["test_m.py::TestFlow::test_2"], "test_m.py::TestFlow"))
    # The pytestmark asks for the group of the module also where the function at module level has a marker of
    # its own: the module is checked, and the undeclared wave of a test that the node id leaves out counts.
    assert_error(run("test_o.py::test_a"), "test_o.py::TestT::test_typo: wave 'mian' is not declared in the waves setting")


#: Errors of a test's own markers: the decorator of test_bad (SCOPE stands for the by= of its scope; None for
#: no wave, which needs waves_default unset) and the error that it gives.
OWN_ERRORS = {
    "the keyword on a method": (
        '@pytest.mark.wave_group(by="module", no_partial_selection=True)',
        "no_partial_selection of a group keyed by the module",
    ),
    "the keyword with a name": (
        '@pytest.mark.wave_group("database", no_partial_selection=True)',
        "no_partial_selection goes with a group by module or by class, not with a named group",
    ),
    "the keyword on its own": ("@pytest.mark.wave_group(no_partial_selection=True)", "wave_group marker must have the form"),
    "a value of 1": ('@pytest.mark.wave_group(by="SCOPE", no_partial_selection=1)', "wave_group marker must have the form"),
    "a wave_group marker in a form not shown": ('@pytest.mark.wave_group(by="nowhere")', "wave_group marker must have the form"),
    "an undeclared wave": ('@pytest.mark.wave("mian")', "wave 'mian' is not declared in the waves setting"),
    "no wave without waves_default": (None, "the test has no wave marker and waves_default is not set"),
    "stop_on_failure with a value of 1": ('@pytest.mark.wave_group(by="SCOPE", stop_on_failure=1)', "wave_group marker must have the form"),
    'stop_on_failure with by="function"': (
        '@pytest.mark.wave_group(by="function", stop_on_failure=True)',
        'a group by="function" does not stop at its first failure',
    ),
}


def own_error_project(pytester, case: str, scope: str, *, asks: bool) -> tuple[str, str]:
    """Write a project in which test_bad has the error of ``case``; give the node ids of the selected test and of it.

    ``scope`` is "module", a module whose group asks for the keyword if ``asks``, or "class", a class whose
    group by class does.  test_bad is a function at module level, a method of the class, or for the keyword
    on a method in a module, a method of a class of its own.  A third test, test_plain, is in the group of
    the selected test and is left out with test_bad: where the group asks, the selection is partial as well.
    """
    decorator = OWN_ERRORS[case][0]
    pytester.makeini("[pytest]\nwaves = main\n" if decorator is None else INI)
    # Without waves_default, the selected test has a wave marker of its own, and test_bad has none.
    wave = '@pytest.mark.wave("main")\n' if decorator is None else ""
    bad = "" if decorator is None else decorator.replace("SCOPE", scope) + "\n"
    keyword = ", no_partial_selection=True" if asks else ""
    if scope == "class":
        tests = f"{wave}def test_1(self):\n    pass\n\n{bad}def test_bad(self):\n    pass\n\n"
        tests = textwrap.indent(tests + f"{wave}def test_plain(self):\n    pass\n", "    ")
        source = f'@pytest.mark.wave_group(by="class"{keyword})\nclass TestK:\n{tests}'
        pytester.makepyfile(test_m=module(source, asks=""))
        return "test_m.py::TestK::test_1", "test_m.py::TestK::test_bad"
    if case == "the keyword on a method":
        bad_test = "class TestBad:\n" + textwrap.indent(f"{bad}def test_bad(self):\n    pass\n", "    ")
        bad_id = "test_m.py::TestBad::test_bad"
    else:
        bad_test, bad_id = f"{bad}def test_bad():\n    pass\n", "test_m.py::test_bad"
    selected, plain = f"{wave}def test_a():\n    pass\n", f"{wave}def test_plain():\n    pass\n"
    pytester.makepyfile(test_m=module(selected, bad_test, plain, asks=ASKS if asks else ""))
    return "test_m.py::test_a", bad_id


@BOTH
@pytest.mark.parametrize("scope", ["module", "class"])
@pytest.mark.parametrize("case", list(OWN_ERRORS))
def test_test_that_is_not_selected_counts_with_its_own_errors_where_it_is_classified(pytester, run, case, scope):
    selected, bad = own_error_project(pytester, case, scope, asks=True)

    # The selected test is in a group that asks for the keyword, so its module, or its class, is checked:
    # test_bad is classified although it is not selected, and its error ends the run (decision 18).  It
    # comes before the partial selection that leaves out test_plain (decision 23).
    assert_error(run(selected), f"{bad}: {OWN_ERRORS[case][1]}")


@BOTH
@pytest.mark.parametrize("scope", ["module", "class"])
@pytest.mark.parametrize("case", list(OWN_ERRORS))
def test_test_that_is_not_selected_does_not_count_in_a_module_or_a_class_that_is_not_checked(pytester, run, case, scope):
    selected, _ = own_error_project(pytester, case, scope, asks=False)

    # Nothing in the module, or in the class, asks for the keyword for the group of the selected test, so
    # test_bad is not classified.
    assert_passed(run(selected), 1)


@BOTH
def test_disagreement_on_stop_on_failure_of_a_test_that_is_not_selected_is_no_error(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            functions("test_a", "test_b"),
            """
            @pytest.mark.wave_group(by="class")
            class TestC:
                def test_c1(self):
                    pass

                @pytest.mark.wave_group(by="class", stop_on_failure=True)
                def test_c2(self):
                    pass
            """,
        )
    )

    # The module is checked, so test_c2 is classified, but the agreement on stop_on_failure counts only
    # the selected tests (open item 17, decision 3).
    assert_passed(run("test_m.py::test_a", "test_m.py::test_b", "test_m.py::TestC::test_c1"), 3)


@BOTH
def test_disagreement_on_the_keyword_in_a_group_without_a_selected_test_is_an_error(pytester, run):
    pytester.makeini("[pytest]\nwaves = main cleanup\nwaves_default = main\n")
    pytester.makepyfile(
        test_w=module(
            functions("test_a"),
            """
            @pytest.mark.wave("cleanup")
            def test_y():
                pass


            @pytest.mark.wave("cleanup")
            @pytest.mark.wave_group(by="module")
            def test_z():
                pass
            """,
        ),
        test_c=module(
            functions("test_a"),
            """
            class TestK:
                @pytest.mark.wave_group(by="class", no_partial_selection=True)
                def test_y(self):
                    pass

                @pytest.mark.wave_group(by="class")
                def test_z(self):
                    pass
            """,
        ),
        test_k=module(
            """
            @pytest.mark.wave_group(by="class", no_partial_selection=True)
            class TestK:
                def test_a(self):
                    pass

                @pytest.mark.wave("cleanup")
                def test_y(self):
                    pass

                @pytest.mark.wave("cleanup")
                @pytest.mark.wave_group(by="class")
                def test_z(self):
                    pass
            """,
            asks="",
        ),
    )

    # test_a is the whole of its group, which asks, so its module or its class is checked.  There the tests of
    # every group must agree on the keyword, also those of a group that the run leaves out whole: the module's
    # group in another wave, a group by class in the module, and the class's group in another wave.
    result = run("test_w.py::test_a")
    assert_error(result, disagree("test_w.py::test_y", "test_w.py::test_z", "test_w.py", wave="cleanup"))
    result = run("test_c.py::test_a")
    assert_error(result, disagree("test_c.py::TestK::test_y", "test_c.py::TestK::test_z", "test_c.py::TestK"))
    result = run("test_k.py::TestK::test_a")
    tests = ("test_k.py::TestK::test_y", "test_k.py::TestK::test_z")
    assert_error(result, disagree(*tests, "test_k.py::TestK", wave="cleanup"))


@BOTH
def test_module_whose_selected_tests_are_only_in_a_group_by_class_without_the_keyword_is_not_checked(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            functions("test_a"),
            """
            @pytest.mark.wave("mian")
            def test_typo():
                pass
            """,
            """
            @pytest.mark.wave_group(by="class")
            class TestC:
                def test_c(self):
                    pass
            """,
            INIT,
        )
    )

    assert_passed(run(*STRICT, "test_m.py::TestC"), 1)
    assert_passed(run("-k", "TestC"), 1)


@BOTH
def test_group_by_class_that_takes_the_keyword_from_the_module_is_checked(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            "class TestC:\n    def test_1(self):\n        pass\n\n    def test_2(self):\n        pass\n",
            asks='pytest.mark.wave_group(by="class", no_partial_selection=True)',
        )
    )

    result = run("test_m.py::TestC::test_1")
    assert_error(result, left_out("test_m.py::TestC", ["test_m.py::TestC::test_2"], "test_m.py::TestC"))


@BOTH
def test_trigger_does_not_look_at_the_wave(pytester, run):
    pytester.makeini("[pytest]\nwaves = main cleanup\nwaves_default = main\n")
    pytester.makepyfile(
        test_m=module(
            functions("test_a"),
            f"""
            @pytest.mark.wave("cleanup")
            @{ASKS}
            def test_z():
                pass
            """,
            """
            @pytest.mark.wave("cleanpu")
            def test_y():
                pass
            """,
            asks="",
        ),
        test_k=module(
            """
            class TestK:
                @pytest.mark.wave_group(by="class")
                def test_1(self):
                    pass

                @pytest.mark.wave("cleanup")
                @pytest.mark.wave_group(by="class", no_partial_selection=True)
                def test_2(self):
                    pass

                @pytest.mark.wave("cleanpu")
                def test_3(self):
                    pass
            """,
            asks="",
        ),
    )

    # Only test_a, in main, is selected, and only test_z, in cleanup, asks: the module is checked all
    # the same, and the undeclared wave of test_y, which is not selected, ends the run.
    assert_error(run("-k", "test_a"), "test_m.py::test_y: wave 'cleanpu' is not declared in the waves setting")
    # So is a class: test_1, in main, is selected, only test_2, in cleanup, asks, and test_3 has the undeclared wave.
    assert_error(run("-k", "test_1"), "test_k.py::TestK::test_3: wave 'cleanpu' is not declared in the waves setting")


#: Modules where nothing asks for a group keyed by the module: what is written there instead.
ASKS_NOTHING = {
    "the keyword False in the pytestmark": (
        'pytest.mark.wave_group(by="module", no_partial_selection=False)',
        functions("test_a"),
    ),
    "a group by class that asks, on its class": (
        "",
        functions("test_a")
        + "\n\n@pytest.mark.wave_group(by=\"class\", no_partial_selection=True)\nclass TestFlow:\n"
        "    def test_1(self):\n        pass\n",
    ),
    "a value of 1 on a test that is not selected": (
        "",
        functions("test_a") + '\n\n@pytest.mark.wave_group(by="module", no_partial_selection=1)\ndef test_v():\n    pass\n',
    ),
}


@BOTH
@pytest.mark.parametrize("case", list(ASKS_NOTHING))
def test_module_where_nothing_asks_is_not_checked(pytester, run, case):
    asks, body = ASKS_NOTHING[case]
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(body, '@pytest.mark.wave("mian")\ndef test_typo():\n    pass\n', INIT, asks=asks))

    # Under a node id, the class with __init__ that it leaves out is not collected, so there is no
    # warning to turn into an error; under -k, the undeclared wave of a test that is not selected is
    # no error.
    assert_passed(run(*STRICT, "test_m.py::test_a"), 1)
    assert_passed(run("-k", "test_a"), 1)
    if case == "a value of 1 on a test that is not selected":
        # Selected, the value is an error.
        assert_error(run("test_m.py::test_v"), "test_m.py::test_v: wave_group marker must have the form")


#: wave_group markers in a form not shown that have a by= (SCOPE stands for it) and no_partial_selection=True.
NOT_SHOWN = {
    "a name beside by=": 'wave_group("database", by="SCOPE", no_partial_selection=True)',
    "the name as a keyword": 'wave_group(name="database", by="SCOPE", no_partial_selection=True)',
    "a keyword that is not shown": 'wave_group(by="SCOPE", no_partial_selection=True, stop_on_failre=True)',
    "stop_on_failure with a value of 1": 'wave_group(by="SCOPE", stop_on_failure=1, no_partial_selection=True)',
}


@BOTH
@pytest.mark.parametrize("scope", ["module", "class"])
@pytest.mark.parametrize("case", list(NOT_SHOWN))
def test_marker_in_a_form_not_shown_asks_for_nothing(pytester, run, case, scope):
    pytester.makeini(INI)
    marker = NOT_SHOWN[case].replace("SCOPE", scope)
    if scope == "module":
        tests = functions("test_1") + f"\n\n@pytest.mark.{marker}\ndef test_x():\n    pass\n"
        source = module(tests, '@pytest.mark.wave("mian")\ndef test_typo():\n    pass\n', asks="")
        selected, marked = "test_m.py::test_1", "test_m.py::test_x"
    else:
        tests = f"def test_1(self):\n    pass\n\n@pytest.mark.{marker}\ndef test_x(self):\n    pass\n"
        tests += '\n@pytest.mark.wave("mian")\ndef test_typo(self):\n    pass\n'
        source = module('@pytest.mark.wave_group(by="class")\nclass TestK:\n' + textwrap.indent(tests, "    "), asks="")
        selected, marked = "test_m.py::TestK::test_1", "test_m.py::TestK::test_x"
    pytester.makepyfile(test_m=source)

    # Nothing else asks in the module, or in the class: nothing is checked, so neither the marker of test_x
    # nor the undeclared wave of test_typo, which are not selected, is an error (decision 21).
    assert_passed(run(selected), 1)
    # Selected, the marker is the error of its form.
    assert_error(run(marked), f"{marked}: wave_group marker must have the form")


@BOTH
@pytest.mark.parametrize("scope", ["module", "class"])
def test_marker_with_stop_on_failure_false_written_out_asks(pytester, run, scope):
    pytester.makeini(INI)
    marker = f'pytest.mark.wave_group(by="{scope}", stop_on_failure=False, no_partial_selection=True)'
    if scope == "module":
        pytester.makepyfile(test_m=module(functions("test_1", "test_2"), asks=marker))
        key = prefix = "test_m.py"
    else:
        tests = "    def test_1(self):\n        pass\n\n    def test_2(self):\n        pass\n"
        pytester.makepyfile(test_m=module(f"@{marker}\nclass TestK:\n{tests}", asks=""))
        key = prefix = "test_m.py::TestK"

    # stop_on_failure=False written out is a form shown (open item 17), so the marker asks (decision 21):
    # the module, or the class, is checked, and test_2, which the node id leaves out, is found.
    assert_error(run(f"{prefix}::test_1"), left_out(key, [f"{prefix}::test_2"], key))
    # So it is where the test that is left out has it alone.
    source = f"def test_1():\n    pass\n\n@{marker}\ndef test_2():\n    pass\n"
    if scope == "class":
        by_class = marker.replace(", no_partial_selection=True", "")
        source = f"@{by_class}\nclass TestK:\n" + textwrap.indent(source.replace("()", "(self)"), "    ")
    pytester.makepyfile(test_m=module(source, asks=""))
    assert_error(run(f"{prefix}::test_1"), disagree(f"{prefix}::test_2", f"{prefix}::test_1", key))


@BOTH
def test_class_whose_own_marker_asks_is_not_checked_when_each_of_its_tests_overrides_it(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            """
            @pytest.mark.wave_group(by="class", no_partial_selection=True)
            class TestK:
                @pytest.mark.wave_group(by="class")
                def test_1(self):
                    pass

                @pytest.mark.wave("mian")
                @pytest.mark.wave_group(by="class")
                def test_2(self):
                    pass

                class TestInner:
                    def test_3(self):
                        pass
            """,
            asks="",
        )
    )

    # What asks is the closest marker of a test directly in the class, not the marker of the class: each
    # test has a marker of its own without the keyword, so the class is not checked, and the undeclared
    # wave of test_2, which is not selected, is no error.  Only what a plugin collects inside the class
    # makes the marker of the class count (open item 28), and a nested class is a group of its own.
    assert_passed(run("test_m.py::TestK::test_1"), 1)


@BOTH
def test_error_of_the_keyword_of_a_selected_test_comes_before_a_partial_selection(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(functions("test_a", "test_b")),
        test_n=module(
            """
            class TestC:
                @pytest.mark.wave_group(by="module", no_partial_selection=True)
                def test_c(self):
                    pass
            """,
            asks="",
        ),
    )

    # The selection leaves out test_b of the group of test_m.py, and a selected test of another module has
    # the keyword on a method: the error of its own marker comes first (decision 23).
    result = run("test_m.py::test_a", "test_n.py::TestC::test_c")
    assert_error(result, "test_n.py::TestC::test_c: no_partial_selection of a group keyed by the module")


@BOTH
def test_doctests_are_classified_where_only_the_functions_of_the_module_ask(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_k=module(
            '''
            def one():
                """
                >>> one()
                1
                """
                return 1
            ''',
            f"@{ASKS}\ndef test_a():\n    pass\n",
            f"@{ASKS}\ndef test_b():\n    pass\n",
            asks="",
        )
    )

    # Only the module's own collector asks, through its functions; the collector of its doctests, which has
    # no pytestmark to read here, does not.  Both are module collectors of the file, so the doctest is
    # classified as well, and it disagrees with the functions (decision 2).
    error = disagree("test_k.py::test_a", "test_k.py::test_k.one", "test_k.py")
    assert_error(run("--doctest-modules", "test_k.py::test_a", "test_k.py::test_b"), error)
    # So it is where only the doctest is selected: the module's own collector reported, so it asks.
    assert_error(run("--doctest-modules", "test_k.py::test_k.one"), error)


@BOTH
def test_class_is_checked_only_through_a_selected_test_in_its_group_by_class(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            """
            class TestK:
                @pytest.mark.wave_group(by="class", no_partial_selection=True)
                def test_1(self):
                    pass

                @pytest.mark.wave("mian")
                @pytest.mark.wave_group(by="class", no_partial_selection=True)
                def test_2(self):
                    pass

                @pytest.mark.wave_group("named")
                def test_n(self):
                    pass

                @pytest.mark.wave_group(by="function")
                def test_f(self):
                    pass

                @pytest.mark.wave_group(by="module")
                def test_m(self):
                    pass
            """,
            asks="",
        )
    )

    # The selected test is in a named group, in a group by function or in the group of the module: the
    # class is not checked, so the undeclared wave of test_2, which is not selected, is no error.
    assert_passed(run("test_m.py::TestK::test_n"), 1)
    assert_passed(run("test_m.py::TestK::test_f"), 1)
    assert_passed(run("test_m.py::TestK::test_m"), 1)
    # Through a test in its group by class, it is checked.
    result = run("test_m.py::TestK::test_1")
    assert_error(result, "test_m.py::TestK::test_2: wave 'mian' is not declared in the waves setting")


@BOTH
def test_class_is_checked_only_when_a_test_directly_in_it_asks(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            """
            @pytest.mark.wave_group(by="class")
            class TestO:
                def test_1(self):
                    pass

                @pytest.mark.wave("mian")
                def test_2(self):
                    pass

                @pytest.mark.wave_group(by="class", no_partial_selection=True)
                class TestInner:
                    def test_i(self):
                        pass
            """,
            asks="",
        )
    )

    # Only the test of the nested class asks, for a group of its own: TestO is not checked, so the undeclared
    # wave of test_2, which is not selected, is no error.
    assert_passed(run("test_m.py::TestO::test_1"), 1)


#: What a hook gives as the result of a report in place of a list.  An iterator can be read only once, and so can a progress bar over
#: one: it has a __len__, also where nobody knows the length, as that of tqdm.
RESULTS = {
    "an iterator": "iter(collector.collect())",
    "a bar over an iterator": "Bar(iter(collector.collect()))",
    "a tuple": "tuple(collector.collect())",
    "a set": "set(collector.collect())",
    "a dict": "dict.fromkeys(collector.collect())",
    "the values of a dict": "{test.name: test for test in collector.collect()}.values()",
}


def with_result(what: str, of: str = "pytest.Module") -> str:
    """A conftest that makes the report of each collector of this class with such a result.

    It leaves the file "given" with whether the report still had the same one once pytest had read it.
    """
    return module(
        f"""
        import pathlib


        class Bar:
            def __init__(self, tests):
                self.tests = tests

            def __len__(self):
                return None

            def __bool__(self):
                return True

            def __iter__(self):
                yield from self.tests


        GIVEN = {{}}


        @pytest.hookimpl(tryfirst=True)
        def pytest_make_collect_report(collector):
            if isinstance(collector, {of}):
                GIVEN[collector.nodeid] = {RESULTS[what]}
                return pytest.CollectReport(collector.nodeid, "passed", None, GIVEN[collector.nodeid])


        def pytest_collectreport(report):
            if report.nodeid in GIVEN:
                pathlib.Path("given").write_text(str(report.result is GIVEN[report.nodeid]))
        """,
        asks="",
    )


@BOTH
@pytest.mark.parametrize(
    "what, of",
    [("an iterator", "pytest.Module"), ("a bar over an iterator", "pytest.Module"), ("an iterator", "pytest.Directory")],
    ids=["an iterator", "a bar over an iterator", "an iterator of a directory"],
)
def test_tests_of_a_report_that_can_be_read_only_once_run_in_a_project_that_uses_nothing_of_pytest_waves(pytester, run, what, of):
    pytester.makeconftest(with_result(what, of))
    pytester.makepyfile(test_m=functions("test_a", "test_b", "test_c"))

    # There is no setting and no marker.  pytest-waves reads the result of each report all the same, and before pytest does.
    result = run()
    assert_passed(result, 3)
    assert run.parallel or list(result.outcomes) == ["test_m.py::test_a", "test_m.py::test_b", "test_m.py::test_c"]
    assert (pytester.path / "given").exists()


@pytest.mark.parametrize("what", ["a tuple", "a set", "a dict", "the values of a dict"])
def test_result_of_a_report_that_can_be_read_again_stays_as_a_hook_gave_it(pytester, run, what):
    pytester.makeconftest(with_result(what))
    pytester.makepyfile(test_m=functions("test_a", "test_b", "test_c"))

    assert_passed(run(), 3)
    assert (pytester.path / "given").read_text() == "True"


@BOTH
@pytest.mark.parametrize("what", ["an iterator", "a bar over an iterator", "a tuple"])
def test_tests_of_a_report_that_is_no_list_are_tests_of_the_group(pytester, run, what):
    pytester.makeini(INI)
    pytester.makeconftest(with_result(what))
    pytester.makepyfile(test_m=module(functions("test_a", "test_b", "test_c")))

    assert_passed(run(), 3)
    assert (pytester.path / "given").exists()
    assert_error(run("-k", "not test_b"), left_out("test_m.py", ["test_m.py::test_b"], "test_m.py"))


@BOTH
@pytest.mark.parametrize("sequence", ["list", "UserList"])
def test_report_keeps_the_list_that_a_hook_gave_it(pytester, run, sequence):
    hook = f"""
    from collections import UserList

    TESTS = {sequence}()


    @pytest.hookimpl(tryfirst=True)
    def pytest_make_collect_report(collector):
        if isinstance(collector, pytest.Module):
            TESTS[:] = collector.collect()
            return pytest.CollectReport(collector.nodeid, "passed", None, TESTS)


    def pytest_itemcollected(item):
        if item is TESTS[0]:
            TESTS.pop()
    """
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=functions("test_a", "test_b", "test_c"))

    # The hook takes the last test out of its own list once pytest has come to the first one, and pytest goes through that list.
    assert_passed(run(), 2)


@BOTH
def test_collector_that_gives_itself_in_a_report_that_can_be_read_only_once_is_read_once(pytester, run):
    hook = """
    class Notes(pytest.Collector):
        def collect(self):
            return [self]


    @pytest.hookimpl(tryfirst=True)
    def pytest_make_collect_report(collector):
        if isinstance(collector, Notes):
            collector.config.rootpath.joinpath("given").touch()
            return pytest.CollectReport(collector.nodeid, "passed", None, iter(collector.collect()))


    def pytest_pycollect_makeitem(collector, name):
        if name == "notes":
            return Notes.from_parent(collector, name=name)
    """
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m='notes = "what the tests are about"\n\n\n' + functions("test_a", "test_b"))

    # There is no setting and no marker.  pytest comes to the collector once more while it reads the result, and finds nothing left.
    assert_passed(run(), 2)
    assert (pytester.path / "given").exists()


# ------------------------------------------------------------------------------------------------ the collection for the check


@BOTH
def test_collector_that_pytest_collected_is_not_collected_again(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(COLLECTSTART)
    pytester.makepyfile(
        test_m=module(
            functions("test_a"),
            "class TestC:\n    def test_c1(self):\n        pass\n\n    def test_c2(self):\n        pass\n",
            "class TestD:\n    def test_d(self):\n        pass\n",
        )
    )

    # pytest collects TestC for the node id, and the check collects TestD, which the node id leaves out.
    result = run("test_m.py::TestC::test_c1")
    assert_error(result, "allows no partial selection")
    for process, lines in collected(pytester, run).items():
        for cls in ("test_m.py::TestC", "test_m.py::TestD"):
            assert lines.count(cls) == 1, (process, cls, lines)
    # pytest_itemcollected and pytest_collection_modifyitems tell plugins of the selected test only: the test of
    # TestD is collected for the check alone.
    for process, tests in collected(pytester, run, "items").items():
        assert set(tests) == {"test_m.py::TestC::test_c1"}, (process, tests)


@BOTH
def test_collector_that_another_object_of_it_reported_is_not_collected_again(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(COLLECTSTART)
    pytester.makepyfile(test_m=module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n"))

    # With --keep-duplicates, the node id and the path of the module make two Module objects of the file,
    # each with a class object of its own: pytest collects the second for the path, and the check does
    # not collect the first, which is another object of the same class.
    result = run("--keep-duplicates", "test_m.py::test_a", "test_m.py")
    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes == {"test_m.py::test_a": "passed, passed", "test_m.py::TestC::test_c": "passed"}
    for process, lines in collected(pytester, run).items():
        assert lines.count("test_m.py::TestC") == 1, (process, lines)


#: Gives the argument "number" of a test function the number of times that the process has collected the function so far, so that
#: the node id of the test says from which collection it is.
NUMBERED = """
import collections

import pytest

TIMES = collections.Counter()


def pytest_generate_tests(metafunc):
    if "number" in metafunc.fixturenames:
        nodeid = metafunc.definition.nodeid
        TIMES[nodeid] += 1
        metafunc.parametrize("number", [TIMES[nodeid]])
"""


@BOTH
def test_module_collected_twice_counts_with_the_children_of_its_last_report(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(NUMBERED)
    parts = "def test_b(number):\n    pass\n", "class TestC:\n    def test_c(self):\n        pass\n"
    pytester.makepyfile(test_m=module(functions("test_a"), *parts))

    # With --keep-duplicates, the path of the module and then the node id of a function collect one Module
    # object twice, with new children each time: the first report is made while pytest matches the node id,
    # the last when it collects the module for its path.  pytest runs the function that the node id names from
    # the first, and every test of the last.
    result = run("--keep-duplicates", "-k", "test_a", "test_m.py", "test_m.py::test_a")
    assert_error(result, left_out("test_m.py", ["test_m.py::test_b[2]", "test_m.py::TestC::test_c"], "test_m.py"))


@BOTH
def test_two_module_objects_of_a_file_are_both_module_collectors_of_it(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(NUMBERED)
    parts = "def test_b(number):\n    pass\n", "class TestC:\n    def test_c(self):\n        pass\n"
    pytester.makepyfile(test_m=module(functions("test_a"), *parts))

    # With --keep-duplicates, the node id of a function and then the path of the module make two Module
    # objects of the file.  Of the first, pytest has only the function that the node id names, and it
    # collects the class of the second only.  Each report has the function test_b with a number of its own, and
    # the class, so the error names both functions and the test of the class.
    result = run("--keep-duplicates", "-k", "test_a", "test_m.py::test_a", "test_m.py")
    tests = [f"test_m.py::{test}" for test in ("test_b[1]", "TestC::test_c", "test_b[2]")]
    assert_error(result, left_out("test_m.py", tests, "test_m.py"))


@BOTH
@pytest.mark.parametrize("copy, leaves_out", [(1, "1"), (2, "3"), (1, ":2")])
def test_every_object_of_a_module_is_checked(pytester, run, copy, leaves_out):
    pytester.makeini(INI)
    pytester.makeconftest(NUMBERED + f"\n\ndef pytest_collection_modifyitems(items):\n    del items[{leaves_out}]\n")
    pytester.makepyfile(test_m=module(functions("test_1"), "def test_2(number):\n    pass\n"))

    # With --keep-duplicates, the two arguments make two objects of the module.  The hook leaves out a test of the one or the other, or
    # both tests of the first, of which the second has test_1 as well.
    result = run("--keep-duplicates", "test_m.py", "test_m.py")
    assert_error(result, left_out("test_m.py", [f"test_m.py::test_2[{copy}]"]))


@BOTH
def test_tests_selected_in_two_module_objects_of_a_file_are_one_group(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_a", "test_b", "test_c")), test_n=functions("test_d"))

    # The node ids of two tests with the path of another file between them make two Module objects of the file, without an option.
    # In the report of each the test that is selected in the other stands before the one that is left out.
    a, b, c = (f"test_m.py::test_{name}" for name in "abc")
    assert_error(run(a, "test_n.py", b), left_out("test_m.py", [c], "test_m.py"))
    assert_passed(run(a, "test_n.py", b, c), 4)


@BOTH
def test_collector_whose_own_collection_failed_is_not_collected_again(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(COLLECTSTART)
    pytester.makepyfile(
        test_p=module(
            functions("test_a"),
            """
            class TestBad:
                @pytest.mark.parametrize("x", [1])
                def test_b(self):
                    pass
            """,
        )
    )

    # pytest collects TestBad for the path of the module, and it fails: the collection error ends the run as
    # pytest ends it (open item 18).  The check does not collect the class again, so the error of decision 4,
    # which is for a collector that fails when pytest-waves collects it, does not come.
    result = run("test_p.py")
    assert result.ret == pytest.ExitCode.INTERRUPTED, (result.ret, result.errors)
    assert result.errors == []
    assert set(result.collection_errors) == {"test_p.py::TestBad"}
    for process, lines in collected(pytester, run).items():
        assert lines.count("test_p.py::TestBad") == 1, (process, lines)


@BOTH
def test_collector_that_fails_to_collect_for_the_check_is_a_configuration_error(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_p=module(
            functions("test_a"),
            """
            class TestBad:
                @pytest.mark.parametrize("x", [1])
                def test_b(self):
                    pass
            """,
        ),
        test_w=module(functions("test_a"), INIT),
    )

    # A parametrize that names an argument that the method lacks, and a class with __init__ when the
    # warning is an error: the node id leaves the class out, the check collects it, and it fails.
    assert_error(run("test_p.py::test_a"), "test_p.py::TestBad: ", "failed to collect", "function uses no argument 'x'")
    assert_error(run(*STRICT, "test_w.py::test_a"), "test_w.py::TestInit: ", "failed to collect", "__init__ constructor")


#: Conftest files with which the class TestC fails to collect and the failure has no text.
WITHOUT_A_TEXT = {
    "no message": """
        import pytest


        def pytest_generate_tests(metafunc):
            if metafunc.cls is not None:
                pytest.fail(pytrace=False)
    """,
    "a blank message": """
        import pytest


        def pytest_generate_tests(metafunc):
            if metafunc.cls is not None:
                pytest.fail(" ", pytrace=False)
    """,
    "an empty CollectError": """
        import pytest


        class Failing(pytest.Collector):
            def collect(self):
                raise self.CollectError("")


        def pytest_pycollect_makeitem(collector, name, obj):
            if name == "TestC":
                return Failing.from_parent(collector, name=name)
    """,
    "a report of a plugin's own": """
        import pytest


        @pytest.hookimpl(tryfirst=True)
        def pytest_make_collect_report(collector):
            if collector.name == "TestC":
                return pytest.CollectReport(collector.nodeid, "failed", None, [])
    """,
}


@BOTH
@pytest.mark.parametrize("case", list(WITHOUT_A_TEXT))
def test_collector_that_fails_for_the_check_without_a_text_is_a_configuration_error(pytester, run, case):
    pytester.makeini(INI)
    pytester.makeconftest(WITHOUT_A_TEXT[case])
    pytester.makepyfile(test_m=module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n"))

    # The error names the collector and says that it failed.  It has nothing to add where pytest gives no text.
    error = (
        "ERROR: test_m.py::TestC: collected to find the tests of a group that allows no partial selection, "
        "and it failed to collect"
    )
    assert_error(run("test_m.py::test_a"), error)
    assert_error(run("--waves-plan", "test_m.py::test_a"), error)


@BOTH
@pytest.mark.parametrize(
    ("code", "text"),
    [('"no data"', "SystemExit: no data"), ("2", "SystemExit: 2"), ("", "SystemExit")],
    ids=["with a text", "with a number", "without either"],
)
def test_collector_that_exits_when_it_is_collected_for_the_check_is_a_configuration_error(pytester, run, code, text):
    pytester.makeini(INI)
    pytester.makeconftest(f"import sys\n\n\ndef pytest_generate_tests(metafunc):\n    if metafunc.cls:\n        sys.exit({code})\n")
    pytester.makepyfile(test_m=module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n"))

    # pytest makes no report of a collector that raises SystemExit, and by the node id of test_a it does not collect the class.
    assert_error(run("test_m.py::test_a"), f"ERROR: test_m.py::TestC: {FAILED}: {text}")


#: Where a hook raises an exception for which pytest makes no report: outside of its own report, before it or once the class counts as
#: one that reported, or in a result that is read after it.
NO_REPORT = {
    "in a wrapper": """
    @pytest.hookimpl(wrapper=True)
    def pytest_make_collect_report(collector):
        if isinstance(collector, pytest.Class):
            {what}
        return (yield)
    """,
    "in a wrapper after its yield": """
    @pytest.hookimpl(wrapper=True)
    def pytest_make_collect_report(collector):
        report = yield
        if isinstance(collector, pytest.Class):
            {what}
        return report
    """,
    "in the result": """
    def rows(collector):
        yield from collector.collect()
        {what}


    @pytest.hookimpl(tryfirst=True)
    def pytest_make_collect_report(collector):
        if isinstance(collector, pytest.Class):
            return pytest.CollectReport(collector.nodeid, "passed", None, rows(collector))
    """,
}


@BOTH
@pytest.mark.parametrize(
    ("what", "text"),
    [
        ('raise LookupError("no rows")', "LookupError: no rows"),
        ('raise GeneratorExit("no rows")', "GeneratorExit: no rows"),
        ('pytest.fail("no rows")', "Failed: no rows"),
        ('pytest.skip("no rows")', "Skipped: no rows"),
    ],
    ids=["an exception", "one that is no Exception", "pytest.fail", "pytest.skip"],
)
@pytest.mark.parametrize("where", list(NO_REPORT))
def test_collector_that_fails_for_the_check_without_a_report_is_a_configuration_error(pytester, run, where, what, text):
    pytester.makeini(INI)
    pytester.makeconftest(module(NO_REPORT[where].format(what=what), asks=""))
    pytester.makepyfile(test_m=module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n"))

    # By the node id of test_a pytest does not collect the class, and passes.
    assert_error(run("test_m.py::test_a"), f"ERROR: test_m.py::TestC: {FAILED}: {text}")


@pytest.mark.parametrize(
    ("what", "ret", "errors"),
    [
        ('pytest.exit("no rows", 7)', 7, []),
        ('raise pytest.UsageError("no rows")', pytest.ExitCode.USAGE_ERROR, ["ERROR: no rows"]),
        ('raise collector.session.Failed("no rows")', pytest.ExitCode.TESTS_FAILED, []),
        ("raise KeyboardInterrupt", pytest.ExitCode.INTERRUPTED, []),
        ('raise collector.session.Interrupted("no rows")', pytest.ExitCode.INTERRUPTED, []),
    ],
    ids=["pytest.exit", "a usage error", "the end after failures", "Ctrl-C", "an interrupt of pytest's own"],
)
def test_exception_that_ends_a_run_in_its_own_way_does_so_in_the_check(pytester, run, what, ret, errors):
    pytester.makeini(INI)
    pytester.makeconftest(module(NO_REPORT["in a wrapper"].format(what=what), asks=""))
    pytester.makepyfile(test_m=module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n"))

    # By the node id of test_a only the check collects the class.  With the whole module pytest does, and the run ends in the same way.
    for args in ["test_m.py::test_a"], ["test_m.py", "--no-waves"]:
        result = run(*args, no_reraise_ctrlc=True)
        assert (result.ret, result.errors, result.outcomes) == (ret, errors, {})


#: Puts functions of a plugin's own in the place of those of pytest for the whole run, as pytest-robotframework does with pytest.fail
#: and pytest.xfail.  They have no attribute Exception.
REPLACES = """
import functools

import pytest


def pytest_configure(config):
    for name in "exit", "fail", "skip":
        own = getattr(pytest, name)
        config.add_cleanup(functools.partial(setattr, pytest, name, own))
        setattr(pytest, name, functools.partial(own))
"""


def test_pytest_exit_ends_the_run_in_the_check_also_where_a_plugin_replaces_it(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(REPLACES + module(NO_REPORT["in a wrapper"].format(what='pytest.exit("no rows", 7)'), asks=""))
    pytester.makepyfile(test_m=module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n"))

    result = run("test_m.py::test_a")
    assert (result.ret, result.errors, result.outcomes) == (7, [], {})


#: Has done so once it is imported: with -p, before pytest loads pytest-waves.  A test process has loaded pytest-waves already, so a run
#: with it is a process of its own.
REPLACED = """
import functools

import pytest

for name in "exit", "fail", "skip":
    setattr(pytest, name, functools.partial(getattr(pytest, name)))
"""


def test_pytest_exit_ends_the_run_in_the_check_also_where_a_plugin_loaded_first_has_replaced_it(pytester):
    pytester.makeini(INI)
    pytester.makeconftest(module(NO_REPORT["in a wrapper"].format(what='pytest.exit("no rows", 7)'), asks=""))
    test_m = module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n")
    pytester.makepyfile(replaced=REPLACED, test_m=test_m)

    assert pytester.runpytest_subprocess("-p", "replaced", "test_m.py::test_a", timeout=60).ret == 7


@BOTH
def test_group_is_checked_also_where_a_plugin_replaces_the_classes_of_pytest(pytester, run):
    pytester.makeini(INI)
    classes = '"Class", "Collector", "Directory", "File", "Function", "Item", "Module", "Session"'
    pytester.makeconftest(REPLACES.replace('"exit", "fail", "skip"', classes))
    test_n = """
        import pytest


        @pytest.mark.wave_group(by="class", no_partial_selection=True)
        class TestD:
            def test_d(self):
                pass

            def test_e(self):
                pass


        @pytest.mark.wave_group(by="function")
        @pytest.mark.parametrize("n", [1, 2])
        def test_f(n):
            pass
    """
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")), test_n=test_n)

    # What stands in their place is no class.
    assert_passed(run(), 6)
    assert_error(run("test_m.py::test_a"), left_out("test_m.py", ["test_m.py::test_b"], "test_m.py"))
    assert_error(run("test_n.py::TestD::test_d"), left_out("test_n.py::TestD", ["test_n.py::TestD::test_e"], "test_n.py::TestD"))


#: As the pytest_collection of pytest-xdist's --looponfail (xdist/looponfail.py): after a configuration error it
#: collects again, and then it calls the two hooks of the end of the collection itself.  As the two plugins that come after, it
#: leaves the file "again" where it comes to the second collection, or to the last end of the only one.
COLLECTS_AGAIN = """
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    hook = session.ihook
    try:
        items = session.perform_collect()
    except pytest.UsageError:
        (session.config.rootpath / "again").touch()
        items = session.perform_collect(None)
    hook.pytest_collection_modifyitems(session=session, config=session.config, items=items)
    hook.pytest_collection_finish(session=session)
    return True
"""

#: A plugin that ends the collection twice more after a configuration error of the collection.
ENDS_AGAIN = """
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    def finish():
        session.config.hook.pytest_collection_finish(session=session)

    for end in (session.perform_collect, finish):
        try:
            end()
        except pytest.UsageError:
            pass
    (session.config.rootpath / "again").touch()
    finish()
    return True
"""


@pytest.mark.parametrize("conftest", [COLLECTS_AGAIN, ENDS_AGAIN], ids=["collects again", "ends the collection again"])
def test_collector_that_failed_to_collect_for_the_check_stays_failed(pytester, run, conftest):
    pytester.makeini(INI)
    pytester.makeconftest(conftest + COLLECTSTART)
    pytester.makepyfile(
        test_p=module(
            functions("test_a"),
            """
            class TestBad:
                @pytest.mark.parametrize("x", [1])
                def test_b(self):
                    pass
            """,
        )
    )

    # The class fails to collect for the check, and the conftest catches the error.  When the check reaches the
    # class again, in the second collection or at the second and the third end of the first, the error comes again
    # (decision 25): the failed collection left a report of its node id, with no tests, and taken as known
    # by it the class would have none, and test_a would run.  Sequentially: a worker that ends a collection
    # more than once sends its test list again (open item 26).
    assert_error(run("test_p.py::test_a"), "test_p.py::TestBad: ", "failed to collect", "function uses no argument 'x'")
    assert (pytester.path / "again").exists()
    # The error comes again without collecting the class again: its collection hooks would run twice, and
    # its warnings would come twice.
    for process, lines in collected(pytester, run).items():
        assert lines.count("test_p.py::TestBad") == 1, (process, lines)


@pytest.mark.parametrize("conftest", [COLLECTS_AGAIN, ENDS_AGAIN], ids=["collects again", "ends the collection again"])
@pytest.mark.parametrize("where", ["in a wrapper", "in a wrapper after its yield"])
@pytest.mark.parametrize("what", ["LookupError", "pytest.UsageError"], ids=["an exception", "a usage error"])
def test_exception_of_a_hook_in_the_check_comes_again(pytester, run, what, where, conftest):
    pytester.makeini(INI)
    pytester.makeconftest(conftest + COLLECTSTART + textwrap.dedent(NO_REPORT[where].format(what=f'raise {what}("no rows")')))
    pytester.makepyfile(test_m=module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n"))

    # Taken for a class without tests, it would let test_a run alone.  A usage error is the end that pytest gives a run itself: it
    # leaves no report, and the class is collected again, as pytest does it.
    result, own = run("test_m.py::test_a"), what == "LookupError"
    assert_error(result, f"ERROR: test_m.py::TestC: {FAILED}: LookupError: no rows" if own else "ERROR: no rows")
    assert (pytester.path / "again").exists()
    for process, lines in collected(pytester, run).items():
        assert (lines.count("test_m.py::TestC") == 1) == own, (process, lines)


@pytest.mark.parametrize("conftest", [COLLECTS_AGAIN, ENDS_AGAIN], ids=["collects again", "ends the collection again"])
def test_exception_at_the_start_of_the_collection_for_the_check_comes_again(pytester, run, conftest):
    hook = """
    import pathlib


    def pytest_collectstart(collector):
        if isinstance(collector, pytest.Class):
            with pathlib.Path("starts").open("a") as file:
                print(collector.nodeid, file=file)
            raise LookupError("no rows")
    """
    pytester.makeini(INI)
    pytester.makeconftest(conftest)
    pytester.makepyfile(**{
        "sub/__init__": "",
        "sub/conftest": module(hook, asks=""),
        "sub/test_m": module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n"),
    })
    pytester.syspathinsert()

    # No path names the directory, so pytest registers its conftest file only when it collects the directory, and calls its hook
    # before that of pytest-waves.
    error = f"ERROR: sub/test_m.py::TestC: {FAILED}: LookupError: no rows"
    assert_error(run("--pyargs", "sub.test_m::test_a"), error)
    assert (pytester.path / "again").exists()
    assert (pytester.path / "starts").read_text().splitlines() == ["sub/test_m.py::TestC"]


#: A plugin that collects twice: first the whole module, then the arguments of the run.
MODULE_THEN_ARGUMENTS = """
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    session.perform_collect(["test_m.py"])
    (session.config.rootpath / "again").touch()
    session.perform_collect()
    return True
"""


@pytest.mark.parametrize("strict", [False, True], ids=["the warning once", "pytest's collection error"])
def test_class_that_an_earlier_collection_of_the_session_reported_is_not_collected_again(pytester, run, strict):
    pytester.makeini(INI)
    pytester.makeconftest(MODULE_THEN_ARGUMENTS)
    pytester.makepyfile(test_m=module(functions("test_a"), INIT))

    # pytest collects the class with __init__ in the first collection, of the whole module.  In the second,
    # the node id leaves it out, and its object is a new one, but that of the first has a report: the copy of
    # the collection is kept for the session (decision 25), so the check does not collect it again.
    # Sequentially: a worker that ends a collection more than once sends its test list again (open item 26).
    if not strict:
        # The warning of its collection comes once, from pytest's own collection.
        result = run("test_m.py::test_a")
        assert_passed(result, 1)
        assert " 1 passed, 1 warning in " in result.stdout.lines[-1], result.stdout.lines[-1]
    else:
        # pytest's own collection of the class failed, and that collection error ends the run as pytest ends
        # it; collected again for the check, the class would fail again, with the error of decision 4.
        result = run(*STRICT, "test_m.py::test_a")
        assert result.ret == pytest.ExitCode.INTERRUPTED, (result.ret, result.errors)
        assert result.errors == []
        assert result.collection_errors == ["test_m.py::TestInit"]
        assert result.outcomes == {}
    assert (pytester.path / "again").exists()


@BOTH
def test_warning_of_the_collection_for_the_check_stays(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_a", "test_b"), INIT))

    # The node ids select the whole group, and the check collects the class with __init__, which has no
    # test.  The warning is left as it is (decision 11): one for each process that collects.
    result = run("test_m.py::test_a", "test_m.py::test_b")
    assert_passed(result, 2)
    if not run.parallel:
        assert result.stdout.lines[-1].startswith("=") and "2 passed, 1 warning" in result.stdout.lines[-1]


@BOTH
def test_collector_whose_collection_is_skipped_adds_no_tests(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        import pytest


        def pytest_generate_tests(metafunc):
            if metafunc.cls is not None and metafunc.cls.__name__ == "TestSkip":
                pytest.skip("not collected here")
        """
    )
    pytester.makepyfile(test_m=module(functions("test_a", "test_b"), "class TestSkip:\n    def test_s(self):\n        pass\n"))

    # The check collects TestSkip, whose collection is skipped: it is neither a failure nor a test, and
    # pytest hears nothing of it, since the collection for the check does not call pytest_collectreport.
    result = run("test_m.py::test_a", "test_m.py::test_b")
    assert_passed(result, 2)
    if not run.parallel:
        assert " 2 passed in " in result.stdout.lines[-1] and "skipped" not in result.stdout.lines[-1], result.stdout.lines[-1]


def exits(outcome: str, which: str) -> str:
    """The conftest where the collection of the collectors for which this holds raises SystemExit, with an outer wrapper that gives them
    a report with this outcome."""
    hooks = f"""
    class Reports:
        @pytest.hookimpl(wrapper=True, tryfirst=True)
        def pytest_make_collect_report(self, collector):
            try:
                return (yield)
            except SystemExit:
                return pytest.CollectReport(collector.nodeid, "{outcome}", (__file__, 1, "it exits"), [])


    def pytest_configure(config):
        config.pluginmanager.register(Reports())


    @pytest.hookimpl(wrapper=True)
    def pytest_make_collect_report(collector):
        if {which}:
            raise SystemExit(1)
        return (yield)
    """
    return module(COLLECTSTART, hooks, asks="")


@pytest.mark.parametrize("name", ["test_exits", "TestK"], ids=["in a hook", "in a wrapper before its yield"])
@pytest.mark.parametrize("outcome", ["skipped", "failed"])
@BOTH
def test_collector_that_exits_and_of_which_a_wrapper_of_a_conftest_makes_a_report_is_not_collected_again(pytester, run, outcome, name):
    hook = f"""
    def pytest_generate_tests(metafunc):
        if metafunc.definition.name == "{name}":
            raise SystemExit(1)
    """
    pytester.makeini(INI)
    pytester.makeconftest(exits(outcome, f'collector.name == "{name}"') + "\n\n" + textwrap.dedent(hook))
    pytester.makepyfile(test_m=module(functions("test_1"), class_k(method("test_exits"), marker="")))

    # pytest makes no report of what raises SystemExit, and pluggy enters no wrapper inside one that raises before its yield, so
    # not that of pytest-waves.  The report of the outer one counts as any other: a skipped one adds no tests, and a failed one
    # ends the run as pytest ends it.
    result = run()
    if outcome == "skipped":
        assert_passed(result, 1)
    else:
        assert result.ret == pytest.ExitCode.INTERRUPTED, (result.ret, result.errors)
        assert result.errors == []
    for process, lines in collected(pytester, run).items():
        assert lines.count("test_m.py::TestK") == 1, (process, lines)

    # Here the check collects the class.
    result = run("test_m.py::test_1")
    if outcome == "skipped":
        assert_passed(result, 1)
    else:
        assert_error(result, "test_m.py::TestK: ", "failed to collect", "it exits")


@pytest.mark.parametrize("outcome", ["skipped", "failed"])
@BOTH
def test_module_that_exits_and_of_which_a_wrapper_of_a_conftest_makes_a_report_is_not_collected_again(pytester, run, outcome):
    pytester.makeini(INI)
    pytester.makeconftest(exits(outcome, "type(collector) is pytest.Module"))
    pytester.makepyfile(test_m='"""The module.\n\n>>> 1 + 1\n2\n"""\n\n' + module(functions("test_1")))

    # The doctest of the module is a test of its group, whose other collector is the module.
    result = run("--doctest-modules")
    if outcome == "skipped":
        assert_passed(result, 1)
    else:
        assert result.ret == pytest.ExitCode.INTERRUPTED, (result.ret, result.errors)
        assert result.errors == []
    for process, lines in collected(pytester, run).items():
        assert lines.count("test_m.py") == 2, (process, lines)


#: Stands in for pytest-describe: a pytest.Module that pytest_pycollect_makeitem returns inside a module for
#: each function whose name starts with "describe_", whose tests are the functions in it.
DESCRIBE = """
import types

import pytest


class Block(pytest.Module):
    @classmethod
    def from_parent(cls, parent, function):
        block = super().from_parent(parent=parent, path=parent.path, nodeid=f"{parent.nodeid}::{function.__name__}")
        block.name = function.__name__
        block.function = function
        return block

    def _getobj(self):
        namespace = types.ModuleType(self.function.__name__)
        namespace.__dict__.update(self.function())
        self.own_markers = list(getattr(self.function, "pytestmark", []))
        return namespace

    def funcnamefilter(self, name):
        return not name.startswith("_")

    def classnamefilter(self, name):
        return False


def pytest_pycollect_makeitem(collector, name, obj):
    if isinstance(obj, types.FunctionType) and name.startswith("describe_"):
        return Block.from_parent(collector, obj)
"""


@BOTH
def test_collector_that_another_plugin_makes_inside_the_module(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    block = "def describe_block():\n    def it_works():\n        pass\n\n    def it_also_works():\n        pass\n\n    return locals()\n"
    pytester.makepyfile(
        test_d=module(functions("test_top"), block),
        test_e=module(functions("test_top"), f"@{ASKS}\n{block}", asks=""),
        test_f=module(
            "def describe_block():\n"
            f"    @{ASKS}\n"
            "    def it_works():\n        pass\n\n    return locals()\n",
            asks="",
        ),
        test_g=module(f'@pytest.mark.wave_group(by="class", no_partial_selection=True)\n{block}', asks=""),
        test_h=module(
            "def describe_block():\n"
            '    @pytest.mark.wave_group(by="class", no_partial_selection=False)\n'
            "    def it_works():\n        pass\n\n    return locals()\n",
            asks="",
        ),
        test_x=module(functions("test_top"), 'def describe_block():\n    raise ValueError("a block that fails")\n'),
    )

    # The tests of the block are tests of the module's group: the check collects the block.
    assert_passed(run("test_d.py"), 3)
    tests = ["test_d.py::describe_block::it_works", "test_d.py::describe_block::it_also_works"]
    assert_error(run("test_d.py::test_top"), left_out("test_d.py", tests, "test_d.py"))
    # A block that fails to collect for the check leaves its tests unknown, as a class does (decision 4).
    result = run("test_x.py::test_top")
    assert_error(result, "test_x.py::describe_block: ", "failed to collect", "ValueError: a block that fails")
    # On the function of the block, or on a test in it, the keyword is in no place of decision 16.
    place = "no_partial_selection of a group keyed by the module"
    assert_error(run("test_e.py"), place, "not on test_e.py::describe_block:")
    # Nor does it ask there, also where pytest collects the block, as under -k: the module is not checked.
    assert_passed(run("-k", "test_top", "test_e.py"), 1)
    assert_error(run("test_f.py"), place, "not on test_f.py::describe_block::it_works:")
    # The functions of a block are in no class, so by="class" gives them the group of the module, and the keyword is
    # in no place there either, whatever its value.
    assert_error(run("test_g.py"), place, "not on test_g.py::describe_block:")
    assert_error(run("test_h.py"), place, "not on test_h.py::describe_block::it_works:")


@BOTH
def test_function_in_a_block_of_another_plugin_is_with_by_class_in_the_group_of_the_module(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    block = "def describe_block():\n    def it_works():\n        pass\n\n    return locals()\n"
    pytester.makepyfile(test_d=module(functions("test_top"), block, asks='pytest.mark.wave_group(by="class")'))

    # It is in no class, and the block, though a pytest.Module, is not the module.
    tests = ["test_d.py::test_top", "test_d.py::describe_block::it_works"]
    assert run("--waves-plan").plan == {"main": [("test_d.py", tests)]}
    result = run()
    assert_passed(result, 2)
    groups = {report: attribute["group"] for report, attribute in result.attributes.items()}
    module_group = {"kind": "module", "key": "test_d.py"}
    assert groups == {(test, when): module_group for test in tests for when in ("setup", "call", "teardown")}


#: A collector that a plugin makes inside a module, neither a pytest.Module nor a pytest.Class, with a test.
PLAIN_COLLECTOR = """
import pytest


class PlainItem(pytest.Item):
    def runtest(self):
        pass


class Plain(pytest.Collector):
    def collect(self):
        yield PlainItem.from_parent(self, name="inside")


def pytest_pycollect_makeitem(collector, name, obj):
    if name.startswith("plain_"):
        return Plain.from_parent(collector, name=name)
"""


@BOTH
def test_marker_after_a_collector_that_another_plugin_makes_in_the_module_asks(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    asks = f"@{ASKS}\ndef test_a():\n    pass\n"
    pytester.makepyfile(test_m=module("def describe_block():\n    return {}\n", asks, functions("test_b"), asks=""))

    # The marker of a block is not read, and that of the function after it is.
    assert_error(run("test_m.py::test_b"), disagree("test_m.py::test_a", "test_m.py::test_b", "test_m.py"))


@BOTH
def test_class_whose_markers_cannot_be_read_asks_for_nothing(pytester, run):
    pytester.makeini(INI)
    wrong = 'class TestK:\n    pytestmark = "slow"\n\n    def test_1(self):\n        pass\n'
    pytester.makepyfile(
        test_m=module(functions("test_a"), wrong, asks=""),
        test_n=module(functions("test_a"), wrong),
        test_o=module(wrong, functions("test_a"), f"@{ASKS}\nclass TestLast:\n    def test_2(self):\n        pass\n", asks=""),
    )

    # The markers of the classes of a module are read wherever a selected test is in a group keyed by the module, also where
    # nobody uses the keyword.  pytest reads those of a class when it collects it, which the node id of another test does not
    # do, so the run passes.
    assert_passed(run("test_m.py::test_a"), 1)
    # Where something else in the module asks, the class is collected for the check, and that fails, also where its markers were
    # read before that, since what asks is a class after it.
    for name in "test_n", "test_o":
        error = f"ERROR: {name}.py::TestK: {FAILED}: E   TypeError: got 'slow' instead of Mark"
        assert_error(run(f"{name}.py::test_a"), error)


@BOTH
def test_class_whose_markers_cannot_be_read_asks_for_nothing_also_where_a_plugin_replaces_functions_of_pytest(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(REPLACES)
    wrong = 'class TestK:\n    pytestmark = "slow"\n\n    def test_1(self):\n        pass\n'
    pytester.makepyfile(test_m=module(functions("test_a"), wrong, asks=""))

    assert_passed(run("test_m.py::test_a"), 1)


def test_class_whose_markers_cannot_be_read_asks_for_nothing_also_where_a_plugin_loaded_first_has_replaced_functions(pytester):
    pytester.makeini(INI)
    wrong = 'class TestK:\n    pytestmark = "slow"\n\n    def test_1(self):\n        pass\n'
    pytester.makepyfile(replaced=REPLACED, test_m=module(functions("test_a"), wrong, asks=""))

    result = pytester.runpytest_subprocess("-p", "replaced", "test_m.py::test_a", timeout=60)
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=1)


#: What the class of SUITE has for its object: pytest looks in the module by the name of the class, and the module has no Suite;
#: or the plugin has a way of its own, which skips or fails here, or cannot be set.
WITHOUT_AN_OBJECT = {
    "the module has none of its name": "",
    "the plugin skips": "\n    def _getobj(self):\n        pytest.skip('not here')\n",
    "the plugin fails": "\n    def _getobj(self):\n        pytest.fail('not here')\n",
    "the plugin has a property for it": "\n    @property\n    def obj(self):\n        raise NotImplementedError\n",
}


@BOTH
@pytest.mark.parametrize("case", list(WITHOUT_AN_OBJECT))
def test_class_that_another_plugin_makes_in_the_module_without_an_object(pytester, run, case):
    suite = SUITE + WITHOUT_AN_OBJECT[case]
    hook = "def pytest_pycollect_makeitem(collector, name):\n    return Suite.from_parent(collector) if name == 'suite' else None\n"
    pytester.makeini(INI)
    pytester.makeconftest(module(suite, hook, asks=""))
    pytester.makepyfile(test_m=module(functions("suite", "test_other"), asks=""))

    assert_passed(run(), 3)
    # The marker that the plugin gives the class asks as any other.
    pytester.makeconftest(module(suite.replace('by="class"', 'by="module"'), hook, asks=""))
    assert_error(run("test_m.py::test_other"), disagree("test_m.py::Suite::test_1", "test_m.py::test_other", "test_m.py"))


@BOTH
def test_class_that_no_report_has_is_not_collected_to_find_out_whether_it_asks(pytester, run):
    # The hook adds the tests of a class that it makes: pytest did not collect it, and could not, since the module has no such name.
    hook = """
    def pytest_collection_modifyitems(items):
        added = pytest.Class.from_parent(items[0].getparent(pytest.Module), name="TestAdded")
        added.add_marker(pytest.mark.wave_group(by="class", no_partial_selection=True))
        for name in ("one", "two", "three"):
            test = Check.from_parent(added, name=name)
            test.add_marker(pytest.mark.wave("other" if name == ASKS else "main"))
            test.add_marker(pytest.mark.wave_group(by="class", no_partial_selection=name == ASKS))
            items.append(test)
    """
    pytester.makeini("[pytest]\nwaves = main other\nwaves_default = main\n")
    # None of its tests asks, whose own markers override that of the class.  Those of another class do, which has a report.
    pytester.makepyfile(test_m=module(class_k(TEST_1), asks=""))
    pytester.makeconftest(module(CHECK, hook.replace("ASKS", "None"), asks=""))
    assert_passed(run(), 4)
    # Where one of its selected tests asks, here the second, in a group of another wave, the class is collected.
    pytester.makeconftest(module(CHECK, hook.replace("ASKS", '"two"'), asks=""))
    assert_error(run(), f"ERROR: test_m.py::TestAdded: {FAILED}: E   AttributeError: module 'test_m' has no attribute 'TestAdded'")
    # With the name of the class of the module, it is another object of that one, which has a report.  There test_1 asks.
    pytester.makeconftest(module(CHECK, hook.replace("ASKS", "None").replace("TestAdded", "TestK"), asks=""))
    assert_error(run("-k", "one"), disagree(f"{KEY}::test_1", f"{KEY}::one", KEY))


@BOTH
def test_error_gives_the_path_alone_for_a_class_that_a_hook_makes_at_the_end_of_the_collection(pytester, run):
    hook = """
    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(items):
        module = items[0].getparent(pytest.Module)
        module.obj.TestMade = type("TestMade", (module.obj.TestK,), {})
        items += pytest.Class.from_parent(module, name="TestMade").collect()
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), asks=""))

    # The check finds the class in the module, but for a node id pytest looks for it before the hook has made it.
    key = "test_m.py::TestMade"
    command = "test_m.py, which runs the other tests there as well"
    assert_error(run("-k", "TestMade and test_1"), left_out(key, [f"{key}::test_2"], command))
    assert_passed(run("test_m.py"), 4)


@BOTH
def test_collectors_are_collected_for_the_check_in_every_module_that_is_checked(pytester, run):
    pytester.makeini(INI)
    with_a_test = "class TestC:\n    def test_c(self):\n        pass\n"
    pytester.makepyfile(
        test_m=module(functions("test_a"), "class TestC:\n    pass\n"),
        test_n=module(functions("test_a"), with_a_test),
        test_o=module(functions("test_a"), with_a_test),
    )

    # The class of test_m has no test, so its group is selected whole.
    tests = [f"test_{name}.py::test_a" for name in "mno"]
    assert_error(run(*tests), left_out("test_n.py", ["test_n.py::TestC::test_c"], "test_n.py"))
    assert_error(run(*tests, "test_n.py::TestC"), left_out("test_o.py", ["test_o.py::TestC::test_c"], "test_o.py"))


@BOTH
def test_tests_of_any_collector_inside_the_module_are_tests_of_its_group(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(PLAIN_COLLECTOR)
    pytester.makepyfile(test_m=module(functions("test_a"), "def plain_one():\n    pass\n"))

    # The check collects the collector that the node id leaves out, whatever its class, and finds its test.
    assert_error(run("test_m.py::test_a"), left_out("test_m.py", ["test_m.py::plain_one::inside"], "test_m.py"))
    assert_passed(run("test_m.py"), 2)


#: The marker of a group by class that allows no partial selection, and one that says nothing of it.
CLASS_ASKS = '@pytest.mark.wave_group(by="class", no_partial_selection=True)\n'
BY_CLASS = '@pytest.mark.wave_group(by="class")\n'


def class_k(*parts: str, marker: str = CLASS_ASKS) -> str:
    """The class TestK, whose tests are in test_m.py::TestK, with this marker and these parts."""
    return f"{marker}class TestK:\n" + "\n".join(textwrap.indent(textwrap.dedent(part).strip("\n"), "    ") + "\n" for part in parts)


def block(name: str, *parts: str, marker: str = "") -> str:
    """A function that the conftest of DESCRIBE collects as a block, with these parts in it."""
    body = "\n".join(textwrap.dedent(part).strip("\n") + "\n" for part in (*parts, "return locals()"))
    return f"{marker}def {name}():\n" + textwrap.indent(body, "    ")


TEST_1 = "def test_1(self):\n    pass\n"
IT_WORKS = "def it_works():\n    pass\n"
KEY = "test_m.py::TestK"


@BOTH
def test_tests_of_a_collector_inside_a_class_are_tests_of_its_group(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    pytester.makepyfile(
        test_m=module(class_k(TEST_1, block("describe_block", IT_WORKS, block("describe_more", "def it_is_deep():\n    pass\n"))), asks=""),
        test_o=module(
            "class TestO:\n" + textwrap.indent(block("describe_x", IT_WORKS) + "\n" + block("describe_y", IT_WORKS), "    "),
            asks='pytest.mark.wave_group(by="class", no_partial_selection=True)',
        ),
    )
    works, deep = f"{KEY}::describe_block::it_works", f"{KEY}::describe_block::describe_more::it_is_deep"

    # The nearest class above the tests of a block is TestK, so they are in its group, those of a block in a block too, and
    # the check collects the block that the node id leaves out.
    assert run("--waves-plan", "test_m.py").plan == {"main": [(f"{KEY} (no partial selection)", [f"{KEY}::test_1", works, deep])]}
    assert_passed(run("test_m.py"), 3)
    assert_error(run(f"{KEY}::test_1"), left_out(KEY, [works, deep], KEY))
    assert_error(run("-k", "test_1", "test_m.py"), left_out(KEY, [works, deep], KEY))
    assert_error(run("-k", "it_works", "test_m.py"), left_out(KEY, [f"{KEY}::test_1", deep], KEY))
    # A class that holds blocks only has no test of its own whose marker could ask: the marker of the class does, here that of
    # the module's pytestmark.
    result = run("test_o.py::TestO::describe_x")
    assert_error(result, left_out("test_o.py::TestO", ["test_o.py::TestO::describe_y::it_works"], "test_o.py::TestO"))


@BOTH
def test_tests_of_any_collector_inside_a_class_are_tests_of_its_group(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(PLAIN_COLLECTOR)
    plain = [f"def {name}(self):\n    pass\n" for name in ("plain_one", "plain_two")]
    pytester.makepyfile(test_m=module(class_k(*plain), asks=""))

    # No test is directly in the class, so the marker of the class asks, whatever the class of the collectors in it.
    assert_error(run(f"{KEY}::plain_one"), left_out(KEY, [f"{KEY}::plain_two::inside"], KEY))
    assert_passed(run("test_m.py"), 2)


@BOTH
def test_tests_of_a_collector_inside_a_class_count_where_only_a_method_asks(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    source = class_k(CLASS_ASKS + TEST_1, block("describe_block", IT_WORKS), marker=BY_CLASS)
    pytester.makepyfile(test_m=module(source, asks=""))

    # The closest marker of test_1 asks, and that of the block's test, the marker of the class, says nothing of the keyword.
    assert_error(run(f"{KEY}::test_1"), disagree(f"{KEY}::test_1", f"{KEY}::describe_block::it_works", KEY))


@BOTH
def test_marker_of_a_class_asks_for_the_collectors_in_it_also_where_its_own_tests_override_it(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    pytester.makepyfile(test_m=module(class_k(BY_CLASS + TEST_1, block("describe_block", IT_WORKS)), asks=""))

    # The marker of the class is that of the block's test, and test_1 has one of its own that says nothing of the keyword.
    assert_error(run(f"{KEY}::test_1"), disagree(f"{KEY}::describe_block::it_works", f"{KEY}::test_1", KEY))
    # So it is in a class in another one, and for a collector of any type.
    outer = "class TestOuter:\n" + textwrap.indent(class_k(BY_CLASS + TEST_1, block("describe_block", IT_WORKS)), "    ")
    pytester.makepyfile(test_m=module(outer, asks=""))
    key = "test_m.py::TestOuter::TestK"
    assert_error(run(f"{key}::test_1"), disagree(f"{key}::describe_block::it_works", f"{key}::test_1", key))
    pytester.makeconftest(PLAIN_COLLECTOR)
    pytester.makepyfile(test_m=module(class_k(BY_CLASS + TEST_1, method("plain_one")), asks=""))
    assert_error(run(f"{KEY}::test_1"), disagree(f"{KEY}::plain_one::inside", f"{KEY}::test_1", KEY))


@BOTH
def test_marker_of_a_class_that_asks_for_the_group_of_the_module_does_not_ask_for_that_of_the_class(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    typo = block("describe_block", '@pytest.mark.wave("mian")\n' + IT_WORKS)
    pytester.makepyfile(test_m=module(class_k(BY_CLASS + TEST_1, typo, marker=f"@{ASKS}\n"), asks=""))

    # test_1 is in the group of the class, for which nothing asks, so the block is neither collected nor classified.
    assert_passed(run(f"{KEY}::test_1"), 1)


@BOTH
def test_every_collector_inside_a_class_is_searched_in_the_order_of_the_collection(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    parts = block("describe_x", IT_WORKS), TEST_1, block("describe_y", IT_WORKS), TEST_1.replace("test_1", "test_2")
    pytester.makepyfile(test_m=module(class_k(*parts), asks=""))
    x, y = f"{KEY}::describe_x::it_works", f"{KEY}::describe_y::it_works"

    assert_error(run(f"{KEY}::test_2"), left_out(KEY, [x, f"{KEY}::test_1", y], KEY))
    assert_error(run(f"{KEY}::describe_y", f"{KEY}::test_1", f"{KEY}::test_2"), left_out(KEY, [x], KEY))
    # The blocks count with the options that run no test as well.
    assert_error(run("--collect-only", f"{KEY}::test_1", f"{KEY}::test_2"), left_out(KEY, [x, y], KEY))
    assert_error(run("--waves-plan", f"{KEY}::test_1", f"{KEY}::test_2"), left_out(KEY, [x, y], KEY))


@BOTH
def test_class_nested_in_a_class_that_is_checked_is_not_collected_for_the_check(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(class_k(TEST_1, INIT), asks=""))

    # The nested class is a group of its own.  Collected for the check, it would fail, with the error of decision 4.
    assert_passed(run(*STRICT, f"{KEY}::test_1"), 1)


@BOTH
def test_collectors_inside_a_nested_class(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    key = "test_m.py::TestOuter::TestK"

    def nested(*parts: str, marker: str) -> str:
        return module("class TestOuter:\n" + textwrap.indent(class_k(*parts, marker=marker), "    "), asks="")

    # The marker of a nested class asks for its group as that of a class directly in the module does.
    pytester.makepyfile(test_m=nested(block("describe_x", IT_WORKS), block("describe_y", IT_WORKS), marker=CLASS_ASKS))
    assert_error(run(f"{key}::describe_x"), left_out(key, [f"{key}::describe_y::it_works"], key))
    # The class on which the error says to write the keyword is the nearest one above the test.
    pytester.makepyfile(test_m=nested(block("describe_x", IT_WORKS, marker=CLASS_ASKS), marker=BY_CLASS))
    assert_error(run("test_m.py"), f"write it on the class, {key}, not on {key}::describe_x: ")


def lasting(name: str) -> str:
    """A test or a method with no argument that fails while the file "fail_NAME" stands beside its module."""
    return f'def {name}(*_):\n    assert not __import__("pathlib").Path(__file__).with_name("fail_{name}").exists()\n'


@BOTH
def test_lf_leaves_out_tests_of_a_collector_inside_a_class(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    works, also = (f"{KEY}::describe_block::{name}" for name in ("it_works", "it_also"))
    pytester.makepyfile(
        test_m=module(class_k(lasting("test_1"), block("describe_block", lasting("it_works"), lasting("it_also"))), asks="")
    )

    # --lf keeps a class whole and deselects its tests later.
    (pytester.path / "fail_test_1").touch()
    assert run().ret == pytest.ExitCode.TESTS_FAILED
    assert_error(run("--lf"), left_out(KEY, [works, also], KEY))
    # A block of this kind is a file for pytest, so --lf drops from its report the test that passed, in place.
    (pytester.path / "fail_test_1").rename(pytester.path / "fail_it_works")
    assert run().ret == pytest.ExitCode.TESTS_FAILED
    assert_error(run("--lf"), left_out(KEY, [f"{KEY}::test_1", also], KEY))


#: The error of a collector that fails for the check, up to its text.
FAILED = "collected to find the tests of a group that allows no partial selection, and it failed to collect"

#: Blocks of the class TestK, which asks, and the error that comes when the node id selects test_1 alone.
IN_A_CHECKED_CLASS = {
    "a test that disagrees": (
        block("describe_block", IT_WORKS, marker=BY_CLASS),
        disagree(f"{KEY}::test_1", f"{KEY}::describe_block::it_works", KEY),
    ),
    "a test with an undeclared wave": (
        block("describe_block", '@pytest.mark.wave("mian")\n' + IT_WORKS),
        f"{KEY}::describe_block::it_works: wave 'mian' is not declared in the waves setting",
    ),
    # The error has the text of the failure: here the last line of the traceback, then a text of the block itself.
    "a block that fails to collect": (
        block("describe_block", 'raise ValueError("the block fails")'),
        f"ERROR: {KEY}::describe_block: {FAILED}: E   ValueError: the block fails",
    ),
    "a block that fails with a text of its own": (
        block("describe_block", 'pytest.fail("the block fails\\n", pytrace=False)'),
        f"ERROR: {KEY}::describe_block: {FAILED}: the block fails",
    ),
    # As pytest's error on the number of values of a parametrize, whose last line is a value.
    "a block that fails with a text that ends with a value": (
        block("describe_block", 'pytest.fail("the block fails (for two values):\\n  1\\n\\t2\\n", pytrace=False)'),
        f"ERROR: {KEY}::describe_block: {FAILED}: the block fails (for two values): 1 2",
    ),
}


@BOTH
@pytest.mark.parametrize("case", list(IN_A_CHECKED_CLASS))
def test_tests_of_a_collector_inside_a_class_count_where_the_class_is_checked(pytester, run, case):
    source, error = IN_A_CHECKED_CLASS[case]
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    pytester.makepyfile(test_m=module(class_k(TEST_1, source), asks=""))

    assert_error(run(f"{KEY}::test_1"), error)
    # Where nothing asks in the class, nothing in it is collected or classified for the check.
    pytester.makepyfile(test_m=module(class_k(TEST_1, source, marker=BY_CLASS), asks=""))
    assert_passed(run(f"{KEY}::test_1"), 1)


@BOTH
def test_error_of_a_collector_that_fails_for_the_check_has_no_escapes_of_a_terminal_in_it(pytester, run, monkeypatch):
    monkeypatch.setenv("PY_COLORS", "1")  # pytester sets it to 0.
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    pytester.makepyfile(test_m=module(class_k(TEST_1, block("describe_block", 'raise ValueError("the block fails")')), asks=""))

    result = run(f"{KEY}::test_1")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    # pytest writes the whole error in red, so the line begins and ends with an escape.
    error = f"ERROR: {KEY}::describe_block: {FAILED}: E   ValueError: the block fails"
    assert [line for line in result.stderr.lines if error in line] and "\x1b[" in result.stderr.str(), result.stderr.lines


@BOTH
def test_collector_inside_a_class_whose_collection_is_skipped_adds_no_tests(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    skipped = block("describe_block", 'pytest.skip("not here", allow_module_level=True)')
    pytester.makepyfile(test_m=module(class_k(TEST_1, skipped), asks=""))

    assert_passed(run(f"{KEY}::test_1"), 1)


#: Plugins that make a session collect more than once.
COLLECTS_MORE_THAN_ONCE = {"collects again": COLLECTS_AGAIN, "the module, then the arguments": MODULE_THEN_ARGUMENTS}


@pytest.mark.parametrize("conftest", list(COLLECTS_MORE_THAN_ONCE))
def test_collector_inside_a_class_counts_with_the_report_of_an_earlier_collection(pytester, run, conftest):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE + COLLECTS_MORE_THAN_ONCE[conftest] + COLLECTSTART)
    more = block("describe_more", "def it_is_deep():\n    pass\n")
    pytester.makepyfile(test_m=module(class_k(TEST_1, block("describe_block", IT_WORKS, more)), asks=""))

    # The class of the selected test is a new object in the second collection of the session, and so is the block in it, of which
    # the object of the first has a report: the copy is kept for the session (decision 25), so the tests of the block count, those
    # of a block in it too.  Sequentially: a worker that ends a collection more than once sends its test list again (open item 26).
    works, deep = f"{KEY}::describe_block::it_works", f"{KEY}::describe_block::describe_more::it_is_deep"
    assert_error(run(f"{KEY}::test_1"), left_out(KEY, [works, deep], KEY))
    # So neither is collected for the check of the second collection.
    blocks = f"{KEY}::describe_block", f"{KEY}::describe_block::describe_more"
    assert [collected(pytester, run)["sequential"].count(one) for one in blocks] == [1, 1]
    # Where the later collection collects the block, the one in it counts with its earlier report.
    assert_error(run(works), left_out(KEY, [f"{KEY}::test_1", deep], KEY))
    assert [collected(pytester, run)["sequential"].count(one) for one in blocks] == [1 + 2, 1 + 1]


def test_class_with_no_file_above_it_counts_with_the_report_of_an_earlier_collection(pytester, run):
    hook, key, _, argument, _ = WITHOUT_A_FILE["directly under the session"]
    pytester.makeini(INI)
    # The hook that adds the tests replaces that of the log of the tests, which is not read here.
    pytester.makeconftest(COLLECTSTART + module(SUITE, hook, asks="") + COLLECTS_AGAIN)
    # pytest calls the hooks of a conftest.py only for a path that is there.
    (pytester.path / "suite.yaml").touch()

    # The check of the first collection collects the class, which no report has.  In the second, the class is a new object, and it is
    # not collected again.  Sequentially, as the test before.
    error = left_out(key, [f"{key}::test_2"], f"{argument}, which runs the other tests there as well")
    assert_error(run("-k", "test_1"), error)
    assert collected(pytester, run)["sequential"].count(key) == 1
    assert (pytester.path / "again").exists()


#: A test of a plugin.
CHECK = """

class Check(pytest.Item):
    def runtest(self):
        pass
"""


def method(name: str) -> str:
    return f"def {name}(self):\n    pass\n"


#: Plugins that give several collectors one node id: what tells the collectors apart, the collectors of the plugin with the hook
#: that makes them, the module, the node id for which the later collection of the session is, and the tests that it leaves out.
#: Each collector of the later collection counts with the test that its earlier object has.
ONE_NODE_ID = {
    # Two collectors of one name for each of two methods, all four with the node id of the class.
    "their own numbers": (
        """
        class Style(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name=f"{self.name}_style")


        class Types(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name=f"{self.name}_types")


        def pytest_pycollect_makeitem(collector, name, obj):
            if name.startswith("checked_"):
                return [kind.from_parent(collector, name=name, nodeid=collector.nodeid) for kind in (Style, Types)]
        """,
        class_k(TEST_1, method("checked_a"), method("checked_b")),
        f"{KEY}::test_1",
        [f"{KEY}::checked_{name}" for name in ("a_style", "a_types", "b_style", "b_types")],
    ),
    # One collector in each of two blocks of each of two classes.  The later collection collects one block, not what is in it.
    "the collectors right around them": (
        """
        class Block(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name="one")
                yield Same.from_parent(self, name="same", nodeid="test_m.py::same")


        class Same(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name=f"in_{self.parent.name}_of_{self.parent.parent.name}")


        def pytest_pycollect_makeitem(collector, name, obj):
            if name.startswith("block_"):
                return Block.from_parent(collector, name=name)
        """,
        class_k(method("block_a"), method("block_b"))
        + "\n\n"
        + class_k(method("block_a"), method("block_b"), marker="").replace("TestK", "TestLast"),
        f"{KEY}::block_a::one",
        ["test_m.py::same::in_block_a_of_TestK", f"{KEY}::block_b::one", "test_m.py::same::in_block_b_of_TestK"],
    ),
    # Two collectors of one name for one method, each with one more in it.  The later collection collects the two, not what is in
    # them.
    "the numbers of what is around them": (
        """
        class Inside(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name=f"in_{type(self.parent).__name__}")


        class Style(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name="one")
                yield Inside.from_parent(self, name="inside")


        class Types(Style):
            pass


        def pytest_pycollect_makeitem(collector, name, obj):
            if name == "checked":
                return [kind.from_parent(collector, name=name) for kind in (Style, Types)]
        """,
        class_k(method("checked")),
        f"{KEY}::checked::one",
        [f"{KEY}::checked::inside::in_Style", f"{KEY}::checked::inside::in_Types"],
    ),
    # Two collectors of one name, after another one that only the first collection has.
    "their numbers, counted by their name": (
        """
        class Same(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name=f"in_{type(self).__name__}")


        class Second(Same):
            pass


        MADE = []


        def pytest_pycollect_makeitem(collector, name, obj):
            if name == "once" and not MADE:
                MADE.append(name)
                return Same.from_parent(collector, name=name)
            if name == "same":
                return [kind.from_parent(collector, name=name) for kind in (Same, Second)]
        """,
        class_k(TEST_1, method("once"), method("same")),
        f"{KEY}::test_1",
        [f"{KEY}::same::in_Same", f"{KEY}::same::in_Second"],
    ),
    # One collector in each of two that have one name and node ids of their own.  The later collection collects the two, not what is
    # in them.
    "the node ids of what is around them": (
        """
        class Inside(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name=f"in_{type(self.parent).__name__}")


        class Style(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name="one")
                yield Inside.from_parent(self, name="inside", nodeid="test_m.py::inside")


        class Types(Style):
            pass


        def pytest_pycollect_makeitem(collector, name, obj):
            if name == "checked":
                return [kind.from_parent(collector, name=name, nodeid=f"{collector.nodeid}::{kind.__name__}") for kind in (Style, Types)]
        """,
        class_k(method("checked")),
        f"{KEY}::checked::one",
        ["test_m.py::inside::in_Style", "test_m.py::inside::in_Types"],
    ),
    # Two modules of the file, both of pytest's type, as for the tests of each in two ways.
    "the numbers of their files": (
        """
        class Same(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name=f"in_{self.getparent(pytest.Module).name}")


        def pytest_collect_file(file_path, parent):
            if file_path.name == "test_m.py":
                return pytest.Module.from_parent(parent, path=file_path, name="again")


        def pytest_pycollect_makeitem(collector, name, obj):
            if name == "same":
                return Same.from_parent(collector, name=name)
        """,
        class_k(TEST_1, method("same")),
        f"{KEY}::test_1",
        [f"{KEY}::same::in_again", f"{KEY}::same::in_test_m.py"],
    ),
    # Two modules inside the class, to which pytest gives the node id of the file.  Each is a pytest.File itself, so its name does
    # not count, but its number does.
    "the numbers of two modules": (
        """
        class Part(pytest.Module):
            def collect(self):
                yield Check.from_parent(self, name=f"in_{self.name}")


        def pytest_pycollect_makeitem(collector, name, obj):
            if name == "parts":
                return [Part.from_parent(collector, name=f"part[{n}]", path=collector.path) for n in (1, 2)]
        """,
        class_k(TEST_1, method("parts")),
        f"{KEY}::test_1",
        ["test_m.py::in_part[1]", "test_m.py::in_part[2]"],
    ),
    # One collector, whose type and that of its file two hooks make anew at each call.
    "types that hooks make anew": (
        """
        def pytest_pycollect_makemodule(module_path, parent):
            class Made(pytest.Module):
                pass

            return Made.from_parent(parent, path=module_path)


        def pytest_pycollect_makeitem(collector, name, obj):
            class Same(pytest.Collector):
                def collect(self):
                    yield Check.from_parent(self, name="inside")

            if name == "same":
                assert type(collector.getparent(pytest.Module)).__name__ == "Made"
                return Same.from_parent(collector, name=name)
        """,
        class_k(TEST_1, method("same")),
        f"{KEY}::test_1",
        [f"{KEY}::same::inside"],
    ),
}


@pytest.mark.parametrize("apart", list(ONE_NODE_ID))
def test_collector_counts_with_the_earlier_report_of_the_same_collector_whatever_else_has_its_node_id(pytester, run, apart):
    plugin, source, selected, tests = ONE_NODE_ID[apart]
    pytester.makeini(INI)
    pytester.makeconftest(MODULE_THEN_ARGUMENTS + COLLECTSTART + CHECK + "\n\n" + textwrap.dedent(plugin))
    pytester.makepyfile(test_m=module(source, asks=""))

    # In the second collection of the session the collectors are new objects, whose node id has the reports of all of them from
    # the first.  Sequentially, as the test before.
    run("--no-waves", selected)
    of_pytest = collected(pytester, run)["sequential"]
    assert_error(run(selected), left_out(KEY, tests, KEY))
    # The check collects none of them again.
    assert collected(pytester, run)["sequential"] == of_pytest * 2


def test_class_is_checked_with_the_object_that_holds_the_selected_test(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(NUMBERED + MODULE_THEN_ARGUMENTS)
    pytester.makepyfile(test_m=module(class_k(TEST_1, "def test_2(self, number):\n    pass\n"), asks=""))

    # The second collection selects the class whole.  The class object of the first, whose test_2 has another node id, does not
    # count.  Sequentially, as the test before.
    result = run("test_m.py")
    assert_passed(result, 2)
    assert set(result.outcomes) == {f"{KEY}::test_1", f"{KEY}::test_2[2]"}


@BOTH
def test_class_is_checked_with_the_object_that_holds_the_selected_test_where_another_reported_later(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(NUMBERED + "\n\ndef pytest_collection_modifyitems(items):\n    del items[2:]\n")
    pytester.makepyfile(test_m=module(class_k(TEST_1, "def test_2(self, number):\n    pass\n"), asks=""))

    # With --keep-duplicates, the two arguments make two objects of the class.  The hook, which divides the tests by their places,
    # leaves those of the first, so the class is whole: test_2 of the second object has another node id and does not count.
    result = run("--keep-duplicates", "test_m.py", "test_m.py")
    assert_passed(result, 2)
    assert set(result.outcomes) == {f"{KEY}::test_1", f"{KEY}::test_2[1]"}


@BOTH
@pytest.mark.parametrize("copy", [1, 2])
def test_every_object_of_a_class_that_holds_a_selected_test_is_checked(pytester, run, copy):
    pytester.makeini(INI)
    pytester.makeconftest(NUMBERED + f"\n\ndef pytest_collection_modifyitems(items):\n    del items[{2 * copy - 1}]\n")
    pytester.makepyfile(test_m=module(class_k(TEST_1, "def test_2(self, number):\n    pass\n"), asks=""))

    # As the test before, but the hook leaves out one test, that of the first object or that of the second.
    result = run("--keep-duplicates", "test_m.py", "test_m.py")
    assert_error(result, left_out(KEY, [f"{KEY}::test_2[{copy}]"]))


@pytest.mark.parametrize("conftest", [COLLECTS_AGAIN, ENDS_AGAIN], ids=["collects again", "ends the collection again"])
def test_collector_inside_a_class_that_failed_for_the_check_stays_failed(pytester, run, conftest):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE + conftest + COLLECTSTART)
    fails = block("describe_block", 'raise ValueError("the block fails")')
    pytester.makepyfile(test_m=module(class_k(TEST_1, fails), asks=""))

    # As test_collector_that_failed_to_collect_for_the_check_stays_failed, for a class: the error comes again, and the block is
    # not collected again.
    assert_error(run(f"{KEY}::test_1"), f"ERROR: {KEY}::describe_block: {FAILED}: E   ValueError: the block fails")
    assert (pytester.path / "again").exists()
    for process, lines in collected(pytester, run).items():
        assert lines.count(f"{KEY}::describe_block") == 1, (process, lines)


#: A hook that gives the collectors of some names, for which THESE stands, another node id after their reports.  It sets the
#: attribute of pytest's own that holds the node id: _id since pytest 9.2, before that _nodeid.
WITH_ANOTHER_NODE_ID_LATER = """
import pytest


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector):
    report = yield
    if collector.name in THESE:
        nodeid = f"{collector.nodeid}@web"
        if hasattr(collector, "_id"):
            collector._id = type(collector._id).parse(nodeid)
        else:
            collector._nodeid = nodeid
    return report
"""


@BOTH
def test_module_to_which_a_hook_gives_another_node_id_after_its_report(pytester, run):
    pytester.makeini(INI)
    late = WITH_ANOTHER_NODE_ID_LATER.replace("THESE", '["test_m.py", "first"]')
    chapters = MODULES_IN_A_FILE.replace("NAMES", '["first", "second"]').replace("NODEID", 'f"{self.nodeid}::{name}"')
    pytester.makeconftest(late + chapters)
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")), cells=module(functions("test_c", "test_d")))
    (pytester.path / "test_x.doc").touch()

    # The node id of the module is the key of the group, and before pytest 9.2 its hash comes from that.
    assert_passed(run(), 6)
    assert_error(run("-k", "test_a"), left_out("test_m.py@web", ["test_m.py::test_b"], "test_m.py"))
    # So it is for a module that a plugin makes in a file of its own.
    key = "test_x.doc::chapter::first"
    assert_error(run("-k", "first and test_c"), left_out(f"{key}@web", [f"{key}::test_d"], key))
    assert_passed(run(key), 2)


@BOTH
def test_class_to_which_a_hook_gives_another_node_id_after_its_report(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(WITH_ANOTHER_NODE_ID_LATER.replace("THESE", '["TestK"]'))
    two = class_k(TEST_1, method("test_2")), class_k(TEST_1, CLASS_ASKS + method("test_2"), marker=BY_CLASS)
    pytester.makepyfile(test_m=module(two[0], asks=""), test_n=module(two[1], asks=""))

    # The node id of the class is the key of the group, and before pytest 9.2 its hash comes from that.
    assert_passed(run("test_m.py"), 2)
    assert_error(run("test_m.py", "-k", "test_1"), left_out(f"{KEY}@web", [f"{KEY}::test_2"], KEY))
    # Only the test that is left out asks.
    tests = "test_n.py::TestK::test_2", "test_n.py::TestK::test_1"
    assert_error(run("test_n.py", "-k", "test_1"), disagree(*tests, "test_n.py::TestK@web"))


@BOTH
@pytest.mark.parametrize("copy", [1, 2])
def test_classes_to_whose_objects_a_hook_gives_another_node_id_after_their_reports(pytester, run, copy):
    late = WITH_ANOTHER_NODE_ID_LATER.replace("THESE", '["TestK"]')
    pytester.makeini(INI)
    pytester.makeconftest(late + NUMBERED + f"\n\ndef pytest_collection_modifyitems(items):\n    del items[{2 * copy - 1}]\n")
    pytester.makepyfile(test_m=module(class_k(TEST_1, "def test_2(self, number):\n    pass\n"), asks=""))

    # The test left out is in the first object of the class, or in the second.
    result = run("--keep-duplicates", "test_m.py", "test_m.py")
    assert_error(result, left_out(f"{KEY}@web", [f"{KEY}::test_2[{copy}]"]))


@BOTH
@pytest.mark.parametrize("copy", [1, 2])
def test_modules_to_whose_objects_a_hook_gives_another_node_id_after_their_reports(pytester, run, copy):
    pytester.makeini(INI)
    pytester.makeconftest(WITH_ANOTHER_NODE_ID_LATER.replace("THESE", '["test_m.py"]') + NUMBERED)
    pytester.makepyfile(test_m=module(functions("test_1"), "def test_2(number):\n    pass\n"), test_n=functions("test_n"))

    # With another file between them, the two arguments make two objects of the module.  The test left out is in the first or the second.
    test = f"test_m.py::test_2[{copy}]"
    result = run("--keep-duplicates", "test_m.py", "test_n.py", "test_m.py", "--deselect", test)
    assert_error(result, left_out("test_m.py@web", [test], "test_m.py"))


#: Gives the collectors of the tests another node id after all reports.
WITH_ANOTHER_NODE_ID_AT_THE_END = """
@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    for collector in {item.parent for item in items}:
        nodeid = f"{collector.nodeid}@web"
        if hasattr(collector, "_id"):
            collector._id = type(collector._id).parse(nodeid)
        else:
            collector._nodeid = nodeid
"""


@BOTH
def test_module_in_another_file_to_which_a_hook_gives_another_node_id_later(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITES.replace("BASE", "pytest.File"), WITH_ANOTHER_NODE_ID_AT_THE_END, asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_2")))
    (pytester.path / "all.suite").touch()

    # The report of all.suite lists the module with its first node id, and pytest finds it there.
    error = left_out("checks.py@web", ["checks.py::test_2"], "all.suite::checks.py")
    assert_error(run("all.suite", "-k", "test_1"), error)


@BOTH
def test_test_in_another_object_of_its_class_to_which_a_hook_gives_another_node_id_later(pytester, run):
    pytester.makeini(INI)
    moves = MOVES_A_TEST.replace("HOLDER", "TestK").replace("WAVE", "main")
    pytester.makeconftest(module(moves, WITH_ANOTHER_NODE_ID_AT_THE_END, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_moved")), asks=""))

    # No report lists this object of the class, nor has it one, so the error cannot name the class.
    error = left_out(f"{KEY}@web", [f"{KEY}::moved"], "test_m.py, which runs the other tests there as well")
    assert_error(run("-k", "test_1"), error)


@BOTH
def test_test_in_another_object_of_its_module_to_which_a_hook_gives_another_node_id_later(pytester, run):
    moved = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "test_moved":
            of = Part.from_parent(collector.parent, path=collector.path, name=collector.name, nodeid=collector.nodeid)
            assert of.obj
            return Check.from_parent(of, name="moved")


    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(items):
        for of in {id(item.parent): item.parent for item in items}.values():
            if hasattr(of, "_id"):
                of._id = type(of._id).parse(f"{of.nodeid}@web")
            else:
                of._nodeid = f"{of.nodeid}@web"
    """
    chapter = MODULES_IN_A_FILE.replace("NAMES", '["first"]').replace("NODEID", 'f"{self.nodeid}::{name}"')
    pytester.makeini(INI)
    pytester.makeconftest(chapter + CHECK + textwrap.dedent(moved))
    pytester.makepyfile(cells=module(functions("test_1", "test_moved")))
    (pytester.path / "test_x.doc").touch()

    # As for a class: no report lists this object of the module, nor has it one, so the error cannot name the module.
    key = "test_x.doc::chapter::first"
    error = left_out(f"{key}@web", [f"{key}::moved"], "test_x.doc, which runs the other tests there as well")
    assert_error(run("-k", "test_1"), error)


@BOTH
def test_collector_inside_a_class_counts_with_the_report_of_another_object_of_it(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE + NUMBERED + "\n\ndef pytest_collection_modifyitems(items):\n    del items[1:]\n")
    # pytest leaves out the first argument of a function below a class.
    works = "def it_works(_, number):\n    pass\n"
    pytester.makepyfile(test_m=module(class_k(TEST_1, block("describe_block", works)), asks=""))

    # With --keep-duplicates, the three arguments make three objects of the class.  pytest collects the block of the second and
    # that of the third, and the hook, which divides the tests by their places, leaves only the test of the first class.  The
    # block of that one counts with the last report alone.
    result = run("--keep-duplicates", f"{KEY}::test_1", "test_m.py", "test_m.py")
    assert_error(result, left_out(KEY, [f"{KEY}::describe_block::it_works[2]"]))


@BOTH
def test_collector_counts_with_the_report_of_another_object_of_its_file_that_has_other_directories_above_it(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE + NUMBERED)
    # pytest leaves out the first argument of a function below a class.
    source = module(class_k(TEST_1, block("describe_block", "def it_works(_, number):\n    pass\n")), asks="")
    (pytester.mkpydir("pkg") / "test_p.py").write_text(source)
    (pytester.mkdir("sub") / "test_m.py").write_text(source)
    pytester.makepyfile(test_a=module(block("describe_block", IT_WORKS), asks=""))

    # With --pyargs, the name of a module and its path make two objects of the file.  Under the name of a module in a package, the
    # directory above the package is no collector, and under that of a module in no package, none is, and the file has its path
    # from the root directory as its name.  Each run collects the block in the class of the one, and test_1 in that of the other,
    # where the block counts with that report and is not collected again, though the first node id names one of its name as well.
    for name, path in ("pkg.test_p", "pkg/test_p.py"), ("test_m", "sub/test_m.py"):
        arguments = "test_a.py::describe_block", f"{name}::TestK::describe_block", f"{path}::TestK::test_1"
        result = run("--pyargs", "-k", "test_1", *arguments, "-o", "pythonpath=sub")
        assert_error(result, left_out(f"{path}::TestK", [f"{path}::TestK::describe_block::it_works[1]"], f"{path}::TestK"))


@BOTH
def test_file_that_its_path_and_the_name_of_its_module_give_is_one_file(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest("def pytest_collection_modifyitems(items):\n    assert len(items) == 4\n    del items[2:]\n")
    source = module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n")
    (pytester.mkpydir("pkg") / "test_p.py").write_text(source)
    (pytester.mkdir("sub") / "test_m.py").write_text(source)

    # With --pyargs and --keep-duplicates, the two arguments make two objects of the file, and the hook leaves the tests of the
    # first of them, which are the whole group.
    for name, path in ("pkg.test_p", "pkg/test_p.py"), ("test_m", "sub/test_m.py"):
        for arguments in (name, path), (path, name):
            assert_passed(run("--keep-duplicates", "--pyargs", *arguments, "-o", "pythonpath=sub"), 2)


@BOTH
def test_tests_of_a_file_that_a_plugin_collects_twice_are_told_apart(pytester, run):
    hook = """
    def pytest_collect_file(file_path, parent):
        if file_path.name == "test_m.py":
            return pytest.Module.from_parent(parent, path=file_path, name="again")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # Both modules are of pytest's type, as to run the tests of the file in two ways.
    assert_error(run("-k", "again"), left_out("test_m.py", ["test_m.py::test_a", "test_m.py::test_b"], "test_m.py"))


@BOTH
@pytest.mark.parametrize("by", ["module", "class"])
@pytest.mark.parametrize(
    ("shared", "directories", "around", "partial"),
    [
        ("checks.py", ["backends/postgres", "backends/sqlite"], "backends", ["-k", "sqlite"]),
        ("backends/postgres/test_checks.py", ["backends/sqlite"], "backends", ["-k", "sqlite"]),
        ("backends/shared/test_checks.py", ["backends"], "backends", ["backends/shared/test_checks.py"]),
        ("checks.py", ["backends/sqlite"], "backends/sqlite", []),
    ],
    ids=["two beside each other", "one beside that of the file", "one above that of the file", "one alone"],
)
def test_error_names_the_directory_around_all_in_whose_reports_a_hook_gives_a_file(pytester, run, shared, directories, around, partial, by):
    hook = """
    def pytest_collect_file(file_path, parent):
        if file_path.name == "checks.shared":
            return pytest.Module.from_parent(parent, path=parent.config.rootpath / file_path.read_text())
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    for file in shared, *(f"{directory}/checks.shared" for directory in directories):
        (pytester.path / file).parent.mkdir(parents=True, exist_ok=True)
        (pytester.path / file).write_text(shared)
    class_of_two = module(class_k(TEST_1, TEST_1.replace("test_1", "test_2")), asks="")
    source, key = (module(functions("test_1", "test_2")), shared) if by == "module" else (class_of_two, f"{shared}::TestK")
    (pytester.path / shared).write_text(source)

    # As to run the tests of one module against two backends, each with its own fixtures: all of them are one group, and have two node
    # ids.  By the path of the file, pytest finds it in the directory of that path alone, and collects one above that on the way.
    command, tests = f"{around}, which runs the other tests there as well", [f"{key}::test_1", f"{key}::test_2"]
    assert run(around).outcomes == dict.fromkeys(tests, "passed, passed" if partial else "passed")
    assert_error(run("--deselect", tests[1]), left_out(key, tests[1:], command))
    if partial:
        assert_error(run(*partial), left_out(key, tests, command))


#: Gives the module checks.py in the report of each directory with a file checks.shared, as to run its tests with the fixtures there.
OF_TWO_DIRECTORIES = """
def checks(parent):
    return pytest.Module.from_parent(parent, path=parent.config.rootpath / "checks.py")


def pytest_collect_file(file_path, parent):
    return GIVEN if file_path.name == "checks.shared" else None
"""


@BOTH
def test_error_names_the_file_of_a_module_of_which_a_hook_gives_a_class_in_another_directory(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(module(OF_TWO_DIRECTORIES.replace("GIVEN", 'pytest.Class.from_parent(checks(parent), name="TestK")'), asks=""))
    pytester.makepyfile(checks=module(functions("test_f"), class_k(TEST_1, method("test_2"), marker="")))
    (pytester.mkdir("sqlite") / "checks.shared").touch()

    # The path of the directory would run the class alone, and that is this run.
    assert_error(run("sqlite"), left_out("checks.py", ["checks.py::test_f"], "checks.py"))
    assert_passed(run("checks.py"), 3)


@BOTH
def test_error_names_the_directory_around_all_where_a_hook_gives_a_test_of_the_module_in_a_file_as_well(pytester, run):
    gives = """
    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        return [*made, pytest.Function.from_parent(checks(collector.parent), name="test_1")] if name == "test_n" else made
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(OF_TWO_DIRECTORIES.replace("GIVEN", "checks(parent)"), gives, asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_2")))
    (pytester.mkdir("sqlite") / "checks.shared").touch()
    (pytester.mkdir("other") / "test_n.py").write_text(functions("test_n"))

    left = "checks.py::test_2"
    assert_error(run("-k", "test_n or test_1"), left_out("checks.py", [left], "., which runs the other tests there as well"))
    assert_all_passed(run("."), 4)


@BOTH
def test_error_names_the_directory_around_all_in_one_whose_path_pytest_takes_as_no_argument(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(module(OF_TWO_DIRECTORIES.replace("GIVEN", "checks(parent)"), asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_2")))
    for name in "postgres", "sqlite":
        directory = pytester.path / "a[1]" / "backends" / name
        directory.mkdir(parents=True)
        (directory / "checks.shared").touch()

    command = f"backends in the directory 'a[1]', which runs the other tests there as well {NOTE}"
    assert_error(run("-k", "sqlite"), left_out("checks.py", ["checks.py::test_1", "checks.py::test_2"], command))


@BOTH
@pytest.mark.parametrize("file", ["test_checks.py", "shared/test_checks.py"], ids=["in the directory of the module", "above it"])
@pytest.mark.parametrize("path", ["file_path", 'parent.config.rootpath / "data" / "rows.yaml"'], ids=["beside", "elsewhere"])
def test_error_names_the_directory_in_whose_report_a_hook_gives_a_test_with_a_path_of_its_own(pytester, run, path, file):
    hook = f"""
    def pytest_collect_file(file_path, parent):
        if file_path.name == "rows.yaml" and parent.name == "smoke":
            checks = pytest.Module.from_parent(parent, path=parent.path / "{file}")
            assert checks.obj  # reads the markers of the module
            return Check.from_parent(checks, name="row", path={path})
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, hook, asks=""))
    for name in "smoke/shared", "data":
        (pytester.path / name).mkdir(parents=True)
        (pytester.path / name.partition("/")[0] / "rows.yaml").touch()
    key = f"smoke/{file}"
    (pytester.path / key).write_text(module(functions("test_1", "test_2")))

    # pytest collects the directory smoke on the way to the module, and by the path of the module it leaves out what else is in its
    # report.
    assert_error(run(key), left_out(key, [f"{key}::row"], "smoke, which runs the other tests there as well"))
    assert_passed(run("smoke"), 3)


@BOTH
def test_error_names_the_directory_in_whose_report_a_hook_gives_a_class_of_a_module_there_with_a_path_of_its_own(pytester, run):
    hook = """
    def pytest_collect_file(file_path, parent):
        if file_path.name == "rows.yaml":
            return pytest.Class.from_parent(pytest.Module.from_parent(parent, path=parent.path / "test_m.py"), name="TestK", path=file_path)
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), asks=""))
    (pytester.path / "rows.yaml").touch()

    # The directory has the class twice, and the path of the module finds the one in the module alone.
    assert_error(run("test_m.py"), left_out(KEY, [f"{KEY}::test_1", f"{KEY}::test_2"], "., which runs the other tests there as well"))
    assert_all_passed(run("."), 4)


@BOTH
def test_error_names_the_directory_in_whose_report_a_hook_gives_a_test_of_a_module_in_a_file_of_a_plugin(pytester, run):
    hook = """
    class SuiteFile(pytest.File):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.path.with_name("checks.py"))]


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        if file_path.name != "all.suite":
            return collectors
        suite = SuiteFile.from_parent(parent, path=file_path)
        return [suite, pytest.Function.from_parent(suite.collect()[0], name="test_1")]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_2")))
    (pytester.path / "all.suite").touch()

    # The test has the path of the module, by which pytest does not find the file of the plugin around it.
    key = "checks.py"
    assert_error(run("--deselect", f"{key}::test_2"), left_out(key, [f"{key}::test_2"], "., which runs the other tests there as well"))
    assert_all_passed(run("."), 3)


@BOTH
def test_error_names_the_file_of_a_test_in_a_file_of_a_plugin_that_the_directory_above_it_lists(pytester, run):
    hook = """
    class Suites(pytest.File):
        def collect(self):
            checks = pytest.Module.from_parent(self.session, path=self.config.rootpath / "checks.py")
            return [pytest.Function.from_parent(checks, name="test_1")]


    def pytest_collect_file(file_path, parent):
        return Suites.from_parent(parent, path=file_path.parent / "fast" / "all.suite") if file_path.name == "suites.txt" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_2")))
    (pytester.path / "smoke" / "fast").mkdir(parents=True)
    for name in "suites.txt", "fast/all.suite":
        (pytester.path / "smoke" / name).touch()

    # The directory smoke is above the file of the plugin and not above checks.py, and its path is this very run.
    assert_error(run("smoke"), left_out("checks.py", ["checks.py::test_2"], "checks.py"))
    assert_passed(run("checks.py"), 2)


@BOTH
def test_error_names_the_file_of_a_test_that_a_hook_gives_in_a_file_of_the_directory_above_it(pytester, run):
    gives = of_another_file("test_1").replace('collector.path.with_name("checks.py")', 'collector.path.parent / "sub" / "test_checks.py"')
    pytester.makeini(INI)
    pytester.makeconftest(gives)
    pytester.makepyfile(test_n=functions("test_n"))
    (pytester.mkdir("sub") / "test_checks.py").write_text(module(functions("test_1", "test_2")))

    # By the path of the module, pytest collects the directory above it on the way, but not test_n.py there.
    key = "sub/test_checks.py"
    assert_error(run("test_n.py"), left_out(key, [f"{key}::test_2"], key))
    assert_passed(run(key), 2)


@BOTH
def test_error_names_the_directory_around_all_in_whose_reports_a_hook_gives_a_class(pytester, run):
    hook = """
    def pytest_collect_file(file_path, parent):
        if file_path.name == "checks.shared":
            shared = pytest.Module.from_parent(parent, path=parent.config.rootpath / "backends" / "postgres" / "test_checks.py")
            return pytest.Class.from_parent(shared, name="TestK")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    for directory in "postgres", "sqlite":
        (pytester.path / "backends" / directory).mkdir(parents=True)
    (pytester.path / "backends" / "postgres" / "test_checks.py").write_text(module(class_k(TEST_1, method("test_2")), asks=""))
    (pytester.path / "backends" / "sqlite" / "checks.shared").touch()

    # By the path of its file, pytest finds the class in the directory of that path alone.
    key, command = "backends/postgres/test_checks.py::TestK", "backends, which runs the other tests there as well"
    left = f"{key}::test_2"
    assert_error(run("--deselect", left), left_out(key, [left], command))
    assert_all_passed(run("backends"), 4)


@BOTH
def test_error_names_a_file_in_a_directory_that_a_plugin_collects_with_a_collector_of_its_own(pytester, run):
    hook = """
    class Folder(pytest.Collector):
        def collect(self):
            return [pytest.Module.from_parent(self, path=path) for path in sorted(self.path.glob("test_*.py"))]


    @pytest.hookimpl(tryfirst=True)
    def pytest_collect_directory(path, parent):
        return Folder.from_parent(parent, name=path.name, path=path) if path.name == "inner" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    inner = pytester.mkdir("inner")
    (inner / "test_n.py").write_text(functions("test_n"))
    (inner / "test_m.py").write_text(module(functions("test_1", "test_2")))

    # The directory is that of the collector, which is no pytest.Directory, and by the path of the file pytest finds it there.
    key = "inner/test_m.py"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], key))
    assert_passed(run(key), 2)


@BOTH
def test_error_names_the_directory_in_whose_report_a_hook_gives_a_test_of_a_file_below_it(pytester, run):
    hook = """
    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        if file_path.name != "smoke.txt":
            return collectors
        module = pytest.Module.from_parent(parent, path=parent.path / "shared" / "deep" / "test_checks.py")
        return [pytest.Function.from_parent(module, name="test_1")]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    (pytester.mkdir("checks") / "smoke.txt").touch()
    (pytester.path / "checks/shared/deep").mkdir(parents=True)
    (pytester.path / "checks/shared/deep/test_checks.py").write_text(module(functions("test_1", "test_2")))

    # pytest collects the directory checks on the way to the file, and by the path of the file it leaves out what is in its report.
    key, command = "checks/shared/deep/test_checks.py", "checks, which runs the other tests there as well"
    assert_error(run("--deselect", f"{key}::test_2"), left_out(key, [f"{key}::test_2"], command))
    assert run("checks").outcomes == {f"{key}::test_1": "passed, passed", f"{key}::test_2": "passed"}


#: Plugins that collect the file test_m.py once more, as a module of another type, and what the types of the two are: one of the name
#: of pytest's own in another module, and two of one name in two classes.
TWO_TYPES = {
    "the module of the type": (
        """
        class Module(pytest.Module):
            pass


        def pytest_collect_file(file_path, parent):
            if file_path.name == "test_m.py":
                return Module.from_parent(parent, path=file_path)
        """,
        ["conftest.Module", "_pytest.python.Module"],
    ),
    "the class around the type": (
        """
        class One:
            class Module(pytest.Module):
                pass


        class Two:
            class Module(pytest.Module):
                pass


        def pytest_collect_file(file_path, parent):
            if file_path.name == "test_m.py":
                return One.Module.from_parent(parent, path=file_path)


        def pytest_pycollect_makemodule(module_path, parent):
            return Two.Module.from_parent(parent, path=module_path)
        """,
        ["conftest.One.Module", "conftest.Two.Module"],
    ),
}

#: A plugin that makes a collector for a method named same, whose test is named after the type of the module around it.
NAMED_AFTER_THE_TYPE = """

class Same(pytest.Collector):
    def collect(self):
        kind = type(self.getparent(pytest.Module))
        yield Check.from_parent(self, name=f"in_{kind.__module__}.{kind.__qualname__}")


def pytest_pycollect_makeitem(collector, name, obj):
    if name == "same":
        return Same.from_parent(collector, name=name)
"""


@BOTH
@pytest.mark.parametrize("types", list(TWO_TYPES))
def test_files_that_no_report_lists_are_told_apart_by_their_types(pytester, run, types):
    plugin, kinds = TWO_TYPES[types]
    pytester.makeini(INI)
    pytester.makeconftest("import pytest\n" + CHECK + NAMED_AFTER_THE_TYPE + "\n" + textwrap.dedent(plugin))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("same")), asks=""))

    # With --pyargs, pytest makes a module in no package directly below the session, whose report lists what the argument names,
    # a test of each of the two modules here.  So no report lists the modules, and none has a number.
    result = run("--pyargs", "test_m::TestK::test_1", "-o", "pythonpath=.")
    assert_error(result, left_out(KEY, [f"{KEY}::same::in_{kind}" for kind in kinds], KEY))


#: A plugin that makes a collector with one test in it for each function whose name begins with "same_" or "file_".  A plain
#: collector gets the node id of the one around it, and a pytest.Module without a node id that of its path from pytest.
WITH_A_NODE_ID_OF_ANOTHER = """
import pytest


class Check(pytest.Item):
    def runtest(self):
        pass

    def reportinfo(self):
        return self.path, None, self.name


class Same(pytest.Collector):
    def collect(self):
        yield Check.from_parent(self, name=f"in_{self.name}")


class File(pytest.Module):
    def collect(self):
        yield Check.from_parent(self, name=f"in_{self.name}")


def pytest_pycollect_makeitem(collector, name, obj):
    if name.startswith("same_"):
        return Same.from_parent(collector, name=name, nodeid=collector.nodeid)
    if name.startswith("file_"):
        return File.from_parent(collector, name=name, path=collector.path)
"""


@BOTH
def test_directory_above_the_file_of_a_group_is_not_collected_for_the_check(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(COLLECTSTART)
    (pytester.mkpydir("pkg") / "test_a.py").write_text(module(class_k(TEST_1), asks=""))
    pytester.makepyfile(test_m=functions("test_m"))

    # The report of the directory of the run, which pytest collects for the second argument, lists the package in an object that
    # pytest does not collect: for the first argument, the name of the module, it collects another.
    arguments = "--pyargs", "pkg.test_a::TestK::test_1", "test_m.py"
    assert_passed(run("--no-waves", *arguments), 2)
    of_pytest = collected(pytester, run)
    assert_passed(run(*arguments), 2)
    assert collected(pytester, run) == {process: lines * 2 for process, lines in of_pytest.items()}


@BOTH
def test_collector_in_no_file_with_the_node_id_of_the_module_is_not_collected_for_the_check(pytester, run):
    hook = """
    class Suites(pytest.Collector):
        def collect(self):
            raise ValueError("the suites are collected")


    def pytest_collect_file(file_path, parent):
        if file_path.name == "suites.yaml":
            return Suites.from_parent(parent, name=file_path.name, path=parent.path, nodeid="test_m.py")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1")))
    (pytester.path / "suites.yaml").touch()

    # The report of the directory lists the collector, which pytest does not collect for this argument.
    assert_passed(run("test_m.py"), 1)


@BOTH
def test_collector_with_the_node_id_of_the_one_around_it(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(WITH_A_NODE_ID_OF_ANOTHER)
    in_class = class_k(*(method(name) for name in ("test_1", "same_1", "file_1")))
    pytester.makepyfile(
        test_m=module(functions("test_a", "same_a", "file_a")),
        test_k=module('@pytest.mark.wave("mian")\n' + functions("test_top"), in_class, asks=""),
    )

    # Under -k pytest collects such a collector, and under the node id of another test the check does, though the node id of the
    # collector has a report, that of the module or of the class.  The tests of that one do not count for it: those of the module
    # are no tests of the class, so the undeclared wave of test_top is no error.
    for key, test, others in (
        ("test_m.py", "test_a", ["test_m.py::in_same_a", "test_m.py::in_file_a"]),
        ("test_k.py::TestK", "test_1", ["test_k.py::TestK::in_same_1", "test_k.py::in_file_1"]),
    ):
        assert_error(run("-k", test), left_out(key, others, key))
        assert_error(run(f"{key}::{test}"), left_out(key, others, key))


@BOTH
def test_keyword_on_a_collector_with_the_node_id_of_its_class_asks_for_nothing(pytester, run):
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "same_1":
            same = Same.from_parent(collector, name=name, nodeid=collector.nodeid)
            same.add_marker(pytest.mark.wave_group(by="class", no_partial_selection=True))
            return same
    """
    conftest = WITH_A_NODE_ID_OF_ANOTHER.partition("def pytest_pycollect_makeitem")[0] + textwrap.dedent(hook)
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(class_k(method("test_1"), method("same_1"), marker=BY_CLASS), asks=""))

    # The collector is no class, though it has the node id of one: what asks is not read from its test, as in any other collector
    # that a plugin makes in the class.  So it is where the hook gives the test in place of the collector.  Where that test is
    # selected, the keyword on the collector is an error.
    for given in "same", "list(same.collect())":
        pytester.makeconftest(conftest.replace("return same", f"return {given}"))
        assert_passed(run("-k", "test_1"), 1)
        assert_error(run(), f"{KEY}::in_same_1: no_partial_selection of a group by class does not go on what a plugin collects")


@BOTH
def test_keyword_in_a_block_with_the_node_id_of_its_module_asks_for_nothing(pytester, run):
    marker = f"@{ASKS}\n"
    conftest = DESCRIBE.replace("::{function.__name__}", "")
    pytester.makeini(INI)
    pytester.makeconftest(conftest)
    pytester.makepyfile(
        test_m=module(functions("test_a"), block("describe_x", marker + IT_WORKS), asks=""),
        test_n=module(functions("test_a"), block("describe_x", IT_WORKS, marker=marker), asks=""),
    )

    # The block is a pytest.Module, but not the module collector of the file: it is no place for the keyword, nor is its test, so
    # neither asks.  Where the test is selected, the keyword there is an error.
    place = "no_partial_selection of a group keyed by the module goes in the module's pytestmark or on a test or a class directly in"
    for name in "test_m.py", "test_n.py":
        assert_passed(run(name, "-k", "test_a"), 1)
        assert_error(run(name), f"{name}::it_works: {place}")
    # So it is where a hook gives the test in place of the block.
    made = "return Block.from_parent(collector, obj)"
    pytester.makeconftest(conftest.replace(made, f"{made}.collect()"))
    assert_passed(run("test_m.py", "-k", "test_a"), 1)


@BOTH
@pytest.mark.parametrize(
    ("made", "of"),
    [('Check.from_parent(self.parent, name="asks")', "asks"), ('pytest.Class.from_parent(self.parent, name="TestK")', "TestK::test_1")],
    ids=["a test", "a class"],
)
def test_what_is_in_the_module_asks_in_the_report_of_a_module_collector_in_it(pytester, run, made, of):
    checks = f"""
    class Checks(pytest.Module):
        def collect(self):
            made = {made}
            made.add_marker(pytest.mark.wave_group(by="module", no_partial_selection=True))
            return [made]


    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "checks":
            return Checks.from_parent(collector, path=collector.path, name=name, nodeid=collector.nodeid)
        return [] if name == "TestK" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, checks, asks=""))
    pytester.makepyfile(test_m=module(functions("test_a"), class_k(TEST_1, marker=""), "checks = None", asks=""))

    # The collector has the node id of the module, so what asks is read from its report as from that of the module.  The test there has
    # the module as its parent, as those that schemathesis collects for a test function, so its marker is at a place of the keyword.
    assert_error(run("-k", "test_a"), disagree(f"test_m.py::{of}", "test_m.py::test_a", "test_m.py"))


@BOTH
def test_class_with_a_module_collector_in_it_does_not_ask_for_the_group_of_the_module(pytester, run):
    cells = """
    class Cells(pytest.Module):
        def collect(self):
            return [Check.from_parent(self, name="in_cells")]


    def pytest_pycollect_makeitem(collector, name, obj):
        return Cells.from_parent(collector, path=collector.path) if name == "cells" else None
    """
    wrong = '@pytest.mark.wave("mian")\n' + functions("test_b")
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, cells, asks=""))
    pytester.makepyfile(test_m=module(functions("test_a"), wrong, class_k(TEST_1, "cells = None"), asks=""))

    # The collector has the node id of the file, so its report is read with that of the module.  Its marker is that of the class around
    # it, which asks for the group of the class alone: the module is not checked, and the undeclared wave in it is no error.
    assert_passed(run("test_m.py::test_a", KEY), 3)


def of_one_name(*blocks: str) -> str:
    """These functions describe_x, each under another name: the conftest of DESCRIBE collects each as a block of the name
    describe_x, as pytest-describe does with functions of one docstring (describe_docstrings) or one name."""
    return "\n\n".join(f"{one}\n\ndescribe_{number} = describe_x\ndel describe_x\n" for number, one in enumerate(blocks))


@BOTH
@pytest.mark.parametrize("key", ["test_m.py", KEY])
def test_every_one_of_several_blocks_of_one_name_counts(pytester, run, key):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    names = ("it_works", "it_is_deep"), ("it_counts", "it_is_deeper")
    blocks = of_one_name(
        *(
            block("describe_x", f"def {test}():\n    pass\n", block("describe_more", f"def {deep}():\n    pass\n"))
            for test, deep in names
        )
    )
    in_module = module(functions("test_1"), blocks)
    pytester.makepyfile(test_m=in_module if key == "test_m.py" else module(class_k(TEST_1, blocks), asks=""))

    works, deep, counts, deeper = (
        f"{key}::describe_x::{test}" for test in ("it_works", "describe_more::it_is_deep", "it_counts", "describe_more::it_is_deeper")
    )
    # Under the node id of test_1 pytest collects none of the blocks, and under that of a test in the second both of them, but
    # not the blocks in them.
    assert_error(run("-k", "test_1"), left_out(key, [works, deep, counts, deeper], key))
    assert_error(run(f"{key}::test_1"), left_out(key, [works, deep, counts, deeper], key))
    assert_error(run(f"{key}::test_1", counts), left_out(key, [works, deep, deeper], key))


@BOTH
def test_every_one_of_several_collectors_with_one_node_id_counts(pytester, run):
    plugin = """

    class Same(pytest.Collector):
        def collect(self):
            yield Check.from_parent(self, name=f"in_{self.name}")


    def pytest_pycollect_makeitem(collector, name, obj):
        if name.startswith("same_"):
            return Same.from_parent(collector, name=name, nodeid=f"{collector.nodeid}::same")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, plugin, asks=""))
    in_class = class_k(*(method(name) for name in ("test_1", "same_a", "same_b")))
    pytester.makepyfile(test_m=module(functions("test_1", "same_a", "same_b")), test_k=module(in_class, asks=""))

    # pytest finds the two by their names, so a node id can have it collect one of them.
    for key in "test_m.py", "test_k.py::TestK":
        in_a, in_b = f"{key}::same::in_same_a", f"{key}::same::in_same_b"
        assert_error(run(f"{key}::test_1"), left_out(key, [in_a, in_b], key))
        assert_error(run(f"{key}::test_1", f"{key}::same_a"), left_out(key, [in_b], key))


#: Marks a test to leave out by its mark.
OUT = "@pytest.mark.out\n"


@BOTH
def test_every_one_of_several_tests_with_one_node_id_counts(pytester, run):
    pytester.makeini("[pytest]\nwaves = main other\nwaves_default = main\nmarkers =\n    out\n    x\n")
    pytester.makeconftest(DESCRIBE)

    def blocks(first: str = "", second: str = "", mark: str = "") -> str:
        """Two blocks of one name with a test of one name each: the markers of the blocks, and the mark of the second test."""
        return of_one_name(block("describe_x", IT_WORKS, marker=first), block("describe_x", mark + IT_WORKS, marker=second))

    other = '@pytest.mark.wave("other")\n'
    parametrized = """
    @pytest.mark.parametrize("second", ["z", pytest.param("y-z", marks=pytest.mark.out)])
    @pytest.mark.parametrize("first", ["x-y", pytest.param("x", marks=pytest.mark.x)])
    def test_p(first, second):
        pass
    """
    pytester.makepyfile(
        test_m=module(functions("test_1"), blocks(other)),
        test_n=module(class_k(TEST_1, blocks(mark=OUT)), asks=""),
        test_p=module(parametrized),
    )

    # Both are left out, the first in a group of another wave.
    works = "test_m.py::describe_x::it_works"
    assert_error(run("test_m.py::test_1"), left_out("test_m.py", [works], "test_m.py"))
    assert_error(run("test_m.py", "-k", "test_1"), left_out("test_m.py", [works], "test_m.py"))
    # One of the two is selected.
    key = "test_n.py::TestK"
    assert_error(run("test_n.py", "-m", "not out"), left_out(key, [f"{key}::describe_x::it_works"], key))
    assert_error(run("test_n.py", "-m", "out"), left_out(key, [f"{key}::test_1", f"{key}::describe_x::it_works"], key))
    # Two cases of one function, for which no plugin is needed: x-y with z, and x with y-z, which is left out.
    assert_error(run("test_p.py", "-m", "not (x and out)"), left_out("test_p.py", ["test_p.py::test_p[x-y-z]"], "test_p.py"))
    # Those of test_m.py cannot run together, since they are in two groups (test_node_ids.py).
    for name, count in ("test_n.py", 3), ("test_p.py", 4):
        result = run(name)
        assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
        assert ", ".join(result.outcomes.values()) == ", ".join(["passed"] * count), result.outcomes


@BOTH
def test_tests_with_one_node_id_in_two_classes_are_told_apart_by_the_classes(pytester, run):
    hook = """

    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "check":
            return Check.from_parent(collector, name=name, nodeid="test_m.py::check")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, hook, asks=""))
    in_a = class_k(method("check"), marker="").replace("TestK", "TestA")
    pytester.makepyfile(test_m=module(in_a, in_a.replace("TestA", "TestB")))

    assert_all_passed(run("test_m.py"), 2)
    for name in "TestA", "TestB":
        assert_error(run("test_m.py", "-k", name), left_out("test_m.py", ["test_m.py::check"], "test_m.py"))


#: Gives what the classes TestK and TestOuter collect in place of the class, but no test_0.
IN_PLACE_OF_THE_CLASS = """
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_pycollect_makeitem(collector, name, obj):
    if name in ("TestK", "TestOuter") and isinstance(collector, pytest.Module):
        return [child for child in pytest.Class.from_parent(collector, name=name).collect() if child.name != "test_0"]
"""


@BOTH
def test_tests_that_a_hook_gives_in_place_of_their_class_are_those_of_the_class(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(IN_PLACE_OF_THE_CLASS)
    two = TEST_1, method("test_2")
    pytester.makepyfile(
        test_m=module(functions("test_1"), class_k(method("test_0"), *two, method("test_3")), asks=""),
        test_n=module(class_k(TEST_1, CLASS_ASKS + method("test_2"), marker=BY_CLASS), asks=""),
        test_o=module("class TestOuter:\n" + textwrap.indent(class_k(*two), "    "), asks=""),
        test_p=module(functions("test_3"), "class TestOuter:\n" + textwrap.indent(class_k(*two, marker=""), "    ")),
    )

    # The report of the module lists the tests of the class, and pytest does not collect the class.  Nor does the check, which would
    # find test_0 there.  pytest finds no class by its name that no report lists, nor one inside it.
    others = ", which runs the other tests there as well"
    assert_passed(run("test_m.py"), 4)
    assert_error(run("test_m.py", "-k", "test_2"), left_out(KEY, [f"{KEY}::test_1", f"{KEY}::test_3"], f"test_m.py{others}"))
    key = "test_o.py::TestOuter::TestK"
    assert_error(run("test_o.py", "-k", "test_2"), left_out(key, [f"{key}::test_1"], f"test_o.py{others}"))
    # Only the test that is left out asks.
    key = "test_n.py::TestK"
    assert_error(run("test_n.py", "-k", "test_1"), disagree(f"{key}::test_2", f"{key}::test_1", key))
    # They are tests of the module too, also where the hook gives those of TestK in place of both classes.
    for conftest in IN_PLACE_OF_THE_CLASS, IN_PLACE_OF_THE_CLASS.replace(" and isinstance(collector, pytest.Module)", ""):
        pytester.makeconftest(conftest)
        error = left_out("test_p.py", ["test_p.py::TestOuter::TestK::test_1"], "test_p.py")
        assert_error(run("test_p.py", "-k", "not test_1"), error)


@BOTH
def test_class_whose_tests_a_hook_gives_in_its_place_asks_for_the_group_of_the_module(pytester, run):
    asks = f"@{ASKS}\n"
    wrong = '@pytest.mark.wave("mian")\n' + functions("test_b")
    pytester.makeini(INI)
    pytester.makeconftest(IN_PLACE_OF_THE_CLASS.replace(" and isinstance(collector, pytest.Module)", ""))
    pytester.makepyfile(
        test_m=module(functions("test_a"), class_k(TEST_1, marker=asks), asks=""),
        test_n=module(functions("test_a"), wrong, class_k(inside("TestOuter", TEST_1, marker=asks), marker=""), asks=""),
    )

    assert_error(run("test_m.py::test_a"), disagree(f"{KEY}::test_1", "test_m.py::test_a", "test_m.py"))
    # It is the class directly in the module that asks.  One in it is no place for the keyword, and asks for nothing.
    assert_passed(run("test_n.py::test_a"), 1)
    # So it is where the class in it has a marker of its own.
    around = class_k(inside("TestOuter", TEST_1, marker=BY_CLASS), marker=asks)
    pytester.makepyfile(test_o=module(functions("test_a"), wrong, around, asks=""))
    assert_error(run("test_o.py::test_a"), "test_o.py::test_b: wave 'mian' is not declared")


@BOTH
def test_each_class_whose_tests_a_hook_gives_in_its_place_has_its_own_alone(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(IN_PLACE_OF_THE_CLASS)
    source = class_k(method("test_0"), TEST_1, method("test_2"))
    pytester.makepyfile(
        test_m=module('@pytest.mark.wave("mian")\n' + functions("test_a"), source, source.replace("TestK", "TestOuter"), asks=""),
        test_n=module(source, source.replace("TestK", "TestLast"), asks=""),
    )

    # The report of the module lists the tests of two classes, and a function that is in no class, whose undeclared wave is no error.
    # The check collects neither class, and would find test_0 there.
    assert_passed(run("test_m.py", "-k", "TestK or TestOuter"), 4)
    for name in "TestK", "TestOuter":
        key = f"test_m.py::{name}"
        error = left_out(key, [f"{key}::test_2"], "test_m.py, which runs the other tests there as well")
        assert_error(run("test_m.py", "-k", f"{name} and test_1"), error)
    # It lists the tests of the one, and the other itself, which pytest collects.
    assert_passed(run("test_n.py"), 5)


@BOTH
def test_test_that_a_hook_gives_in_place_of_its_class_asks_for_that_class_alone(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(IN_PLACE_OF_THE_CLASS.replace(" and isinstance(collector, pytest.Module)", ""))
    undeclared = '@pytest.mark.wave("mian")\n'
    two = class_k(TEST_1, method("test_2"))

    def around(*parts: str, marker: str) -> str:
        return class_k(*parts, marker=marker).replace("class TestK:", "class TestAround:", 1)

    pytester.makepyfile(
        test_m=module(functions("test_a"), undeclared + functions("test_b"), two, asks=""),
        test_n=module(functions("test_a"), class_k(f"@{ASKS}\n{TEST_1}", marker=""), asks=""),
        test_o=module(around(method("test_a"), undeclared + method("test_b"), two, marker=BY_CLASS), asks=""),
        test_p=module(around(method("test_a"), class_k(undeclared + TEST_1, marker=BY_CLASS), marker=CLASS_ASKS), asks=""),
    )

    # The report of the module, or of the class around TestK, lists the tests of TestK.  All the same they are not directly in the
    # module, or in that class, so what asks in them does not ask for its group: neither by class, nor by module, for which a method
    # is no place.  And where the class around asks, they are not among its tests.  So no wrong marker of another test is an error.
    for selected in "test_m.py::test_a", "test_n.py::test_a", "test_o.py::TestAround::test_a", "test_p.py::TestAround::test_a":
        assert_passed(run(selected), 1)
    # In their own class they ask.
    key = "test_o.py::TestAround::TestK"
    error = left_out(key, [f"{key}::test_2"], "test_o.py, which runs the other tests there as well")
    assert_error(run("test_o.py::TestAround::test_1"), error)


@BOTH
def test_object_of_a_class_whose_tests_a_hook_gives_in_its_place_is_not_read_for_the_check(pytester, run):
    # The hook does not read the object of the class, so neither the class nor its tests have the marker of the class.
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "TestK":
            cls = pytest.Class.from_parent(collector, name=name)
            return [Check.from_parent(cls, name=name) for name in ("one", "two")]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(marker=f"@{ASKS}\n") + "    pass\n", asks=""))

    # Read for the check, the marker would come to the test that is left out, once the other had been classified without it.
    assert_passed(run("-k", "one"), 1)


@BOTH
def test_tests_of_a_class_that_a_hook_gives_each_in_an_object_of_its_own_are_one_group(pytester, run):
    pytester.makeini(INI)
    # Each function check_* is a test of one name in the class Checks, which has its markers once its object is read.
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name.startswith("check_"):
            cls = pytest.Class.from_parent(collector, name="Checks")
            assert cls.obj
            test = Check.from_parent(cls, name="works")
            test.extra_keyword_matches.add(name)
            return [test]
    """
    pytester.makeconftest(module(CHECK, hook, asks=""))
    pytester.makepyfile(test_m=module(CLASS_ASKS + "class Checks:\n    pass\n", functions("check_a", "check_b"), asks=""))

    key = "test_m.py::Checks"
    error = left_out(key, [f"{key}::works"], "test_m.py, which runs the other tests there as well")
    for name in "check_a", "check_b":
        assert_error(run("-k", name), error)
    result = run()
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert ", ".join(result.outcomes.values()) == "passed, passed", result.outcomes


#: Gives GIVEN for the class TestK: cls and own() are objects of the class, or of one in it, and check() makes a test in one.
GIVES_FOR_THE_CLASS = """
def own(parent, name="TestK"):
    cls = pytest.Class.from_parent(parent, name=name)
    assert cls.obj  # which gives it the markers of the class
    return cls


def check(cls, name, *marks):
    test = Check.from_parent(cls, name=name)
    for mark in marks:
        test.add_marker(mark)
    return test


def pytest_pycollect_makeitem(collector, name, obj):
    if name == "TestK":
        cls = own(collector)
        return GIVEN
"""


def gives(given: str) -> str:
    return module(CHECK, GIVES_FOR_THE_CLASS.replace("GIVEN", given), asks="")


@BOTH
@pytest.mark.parametrize("place", [0, 1, 2], ids=["first", "between", "last"])
def test_class_object_without_a_report_that_holds_a_selected_test_counts_with_the_last_that_reported(pytester, run, place):
    pytester.makeini(INI)
    pytester.makeconftest(gives('[cls, check(cls, "beside")]') + NUMBERED)
    numbered = class_k("def test_1(self, number):\n    pass\n")
    pytester.makepyfile(test_m=module(numbered, asks=""), test_n=functions("test_n"), test_o=functions("test_o"))

    # Each of the three arguments makes an object of the class.  That of the test beside the class has no report of its own, so its
    # tests are those of the last report, wherever the argument stands.
    first, second, third = [KEY] * place + ["test_m.py::beside"] + [KEY] * (2 - place)
    test = f"{KEY}::test_1[2]"
    result = run("--keep-duplicates", first, "test_n.py", second, "test_o.py", third, "--deselect", test)
    assert_error(result, left_out(KEY, [test], "test_m.py, which runs the other tests there as well"))


@BOTH
def test_many_tests_that_a_hook_gives_each_in_an_object_of_its_class_of_its_own(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(gives('[check(own(collector), f"check_{number}") for number in range(1100)]'))
    pytester.makepyfile(test_m=module(class_k("pass"), asks=""))

    # They are more than the calls that Python allows inside each other.
    assert_passed(run(), 1100)
    error = left_out(KEY, [f"{KEY}::check_1099"], "test_m.py, which runs the other tests there as well")
    assert_error(run("--deselect", f"{KEY}::check_1099"), error)


@BOTH
@pytest.mark.parametrize("around", ["cls", "own(collector)"], ids=["the listed object", "an object of its own"])
def test_test_that_a_hook_gives_beside_its_class_is_a_test_of_the_class(pytester, run, around):
    pytester.makeini(INI)
    pytester.makeconftest(gives(f'[cls, check({around}, "beside")]'))
    pytester.makepyfile(test_m=module(class_k(TEST_1), asks=""), test_n=module(class_k(TEST_1, marker="")))

    # The report of the module lists the class and the test.  So pytest finds the test by its name in the module, where it does not
    # collect the class, and does not find it under that of the class.  The path alone runs the whole class.
    others = ", which runs the other tests there as well"
    for path, key, command in ("test_m.py", KEY, f"test_m.py{others}"), ("test_n.py", "test_n.py", "test_n.py"):
        test_1, beside = f"{path}::TestK::test_1", f"{path}::TestK::beside"
        assert_passed(run(path), 2)
        assert_error(run(f"{path}::TestK"), left_out(key, [beside], command))
        assert_error(run(f"{path}::beside"), left_out(key, [test_1], command))
        assert_error(run(path, "-k", "beside"), left_out(key, [test_1], command))


@BOTH
def test_class_beside_which_a_hook_gives_a_test_is_not_collected_to_find_out_whether_it_asks(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(gives('[cls, check(cls, "beside")]'))
    fails = '@pytest.mark.parametrize("missing", [1])\n' + TEST_1
    pytester.makepyfile(test_m=module(class_k(fails, marker=BY_CLASS), asks=""), test_n=module(class_k(fails), asks=""))

    # The node id names the test, so pytest does not collect the class, which cannot be collected.  The test does not ask.
    assert_passed(run("test_m.py::beside"), 1)
    # Where it asks, the check collects the class.
    assert_error(run("test_n.py::beside"), f"test_n.py::TestK: {FAILED}: ", "function uses no argument 'missing'")


#: What a hook gives for the class TestK where the test that is left out has the name of another of its class, and that class.
OF_ONE_NAME_BESIDE_THE_CLASS = {
    "one of the class": ('[cls, check(cls, "test_1", "out")]', KEY, "test_1"),
    "another beside the class": ('[cls, check(cls, "beside"), check(cls, "beside", "out")]', KEY, "beside"),
    "one before the class": (
        '[check(inner := own(cls, "TestInner"), "beside"), inner, check(inner, "beside", "out")]',
        f"{KEY}::TestInner",
        "beside",
    ),
}


@BOTH
@pytest.mark.parametrize("other", list(OF_ONE_NAME_BESIDE_THE_CLASS))
def test_tests_of_one_name_beside_a_class_are_told_apart(pytester, run, other):
    given, key, name = OF_ONE_NAME_BESIDE_THE_CLASS[other]
    pytester.makeini(INI + "markers = out\n")
    pytester.makeconftest(gives(given))
    pytester.makepyfile(test_m=module(class_k(TEST_1, "class TestInner:\n" + textwrap.indent(TEST_1, "    ")), asks=""))

    error = left_out(key, [f"{key}::{name}"], "test_m.py, which runs the other tests there as well")
    assert_error(run("-m", "not out"), error)


def inside(name: str, *parts: str, marker: str = "") -> str:
    """The class of this name, to stand in another class."""
    return class_k(*parts, marker=marker).replace("class TestK:", f"class {name}:", 1)


#: What a hook gives for the class TestK beside a test of a class in it, the classes in TestK, the key of the group of that test, and
#: the argument by which pytest runs the other test of the group.
BESIDE_THE_CLASS_AROUND = {
    "the class around, whose report lists its own": (
        '[cls, check(own(cls, "TestInner"), "beside")]',
        inside("TestInner", TEST_1),
        f"{KEY}::TestInner",
        f"{KEY}::TestInner",
    ),
    # The report of TestK has to list TestInner first, and that of TestInner lists TestDeep.
    "the class around the one around": (
        '[cls, check(own(own(cls, "TestInner"), "TestDeep"), "beside")]',
        inside("TestInner", inside("TestDeep", TEST_1)),
        f"{KEY}::TestInner::TestDeep",
        f"{KEY}::TestInner::TestDeep",
    ),
    "its own class, in place of the one around": (
        '[*cls.collect(), check(own(own(collector), "TestInner"), "beside")]',
        inside("TestInner", TEST_1),
        f"{KEY}::TestInner",
        "test_m.py::TestInner",
    ),
    # pytest collects no class of this name, so the report of TestK does not list it.
    "its own class, which no other report lists": (
        '[cls, own(cls, "Inner"), check(own(cls, "Inner"), "beside")]',
        inside("Inner", TEST_1),
        f"{KEY}::Inner",
        "test_m.py::Inner",
    ),
}


@BOTH
@pytest.mark.parametrize("case", list(BESIDE_THE_CLASS_AROUND))
def test_test_that_a_hook_gives_beside_the_class_around_its_own(pytester, run, case):
    given, inner, key, argument = BESIDE_THE_CLASS_AROUND[case]
    pytester.makeini(INI)
    pytester.makeconftest(gives(given))
    pytester.makepyfile(test_m=module(class_k(inner), asks=""))

    # The report of the module lists the test and what is beside it.  The test does not stand for its class, also where pytest collects
    # neither its class nor the one around it.
    command = "test_m.py, which runs the other tests there as well"
    assert_passed(run("test_m.py"), 2)
    assert_error(run("test_m.py::beside"), left_out(key, [f"{key}::test_1"], command))
    assert_error(run(argument), left_out(key, [f"{key}::beside"], command))


@BOTH
def test_class_that_no_report_lists_has_only_the_tests_that_a_hook_gives(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(gives('[cls, check(own(cls, "Inner"), "one"), check(own(cls, "Inner"), "two")]'))
    pytester.makepyfile(test_m=module(class_k(TEST_1, inside("Inner", TEST_1, marker=CLASS_ASKS), marker=""), asks=""))

    # pytest does not collect a class of this name, so its test_1 is no test of the run.  Nor does the check, though the class around
    # it is one that a report lists.
    key = f"{KEY}::Inner"
    assert_passed(run("test_m.py"), 3)
    error = left_out(key, [f"{key}::two"], "test_m.py, which runs the other tests there as well")
    for selected in ["test_m.py::one"], ["test_m.py", "-k", "one"]:
        assert_error(run(*selected), error)


@BOTH
def test_error_gives_the_path_alone_for_a_class_that_the_report_of_the_one_around_it_does_not_list(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(gives('[cls, own(cls, "Inner")]'))
    deep = inside("TestDeep", method("test_3"), method("test_4"))
    pytester.makepyfile(test_m=module(class_k(inside("Inner", TEST_1, method("test_2"), deep)), asks=""))

    # pytest finds the class in the module, not in TestK.  So it finds no class in that one by the names, though its report lists it.
    key, command = f"{KEY}::Inner", "test_m.py, which runs the other tests there as well"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], command))
    assert_error(run("-k", "test_3"), left_out(f"{key}::TestDeep", [f"{key}::TestDeep::test_4"], command))
    assert_passed(run("test_m.py::Inner"), 4)


@BOTH
def test_error_gives_the_path_alone_for_a_class_with_one_of_its_name_and_node_id_in_a_block(pytester, run):
    hook = """
    class Block(pytest.Collector):
        def collect(self):
            cls = pytest.Class.from_parent(self, name="TestK", nodeid=f"{self.parent.nodeid}::TestK")
            cls.obj = self.parent.obj.TestK
            cls.add_marker(pytest.mark.wave_group(by="class", no_partial_selection=True))
            yield cls


    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "block":
            return Block.from_parent(collector, name=name)
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), functions("block"), asks=""))

    # The name of the class runs the tests of the one in the module alone.
    result = run("-k", "test_1")
    assert_error(result, left_out(KEY, [f"{KEY}::test_2"], "test_m.py, which runs the other tests there as well"))
    assert run("test_m.py").outcomes == {f"{KEY}::test_1": "passed, passed", f"{KEY}::test_2": "passed, passed"}


@BOTH
def test_class_that_the_report_lists_is_read_for_what_asks_not_that_of_a_test_beside_it(pytester, run):
    # The hook does not read the object of the class that the test is in.
    pytester.makeini(INI)
    pytester.makeconftest(gives('[cls, check(pytest.Class.from_parent(collector, name=name), "beside")]').replace("assert cls.obj", "pass"))
    pytester.makepyfile(test_m=module(functions("test_a"), class_k(TEST_1, marker=f"@{ASKS}\n"), asks=""))

    assert_error(run("test_m.py::test_a"), disagree(f"{KEY}::test_1", "test_m.py::test_a", "test_m.py"))


@BOTH
def test_test_beside_a_class_asks_where_it_is_left_out(pytester, run):
    pytester.makeini(INI)
    asks = 'pytest.mark.wave_group(by="class", no_partial_selection=True)'
    pytester.makeconftest(gives(f'[cls, check(cls, "beside", {asks})]'))
    pytester.makepyfile(test_m=module(class_k(TEST_1, marker=BY_CLASS), asks=""))

    assert_error(run(KEY), disagree(f"{KEY}::beside", f"{KEY}::test_1", KEY))


@BOTH
def test_collector_of_a_class_that_a_hook_gives_beside_it(pytester, run):
    block = """
    class Block(pytest.Collector):
        def collect(self):
            yield Check.from_parent(self, name="works")
    """
    pytester.makeini(INI)
    pytester.makeconftest(gives('[Block.from_parent(cls, name="block"), cls]') + textwrap.dedent(block))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), asks=""))

    # The tests of the class come first in the error, then those of what is beside it, wherever the report of the module lists it.
    works, command = f"{KEY}::block::works", "test_m.py, which runs the other tests there as well"
    assert_passed(run(), 3)
    assert_error(run(KEY), left_out(KEY, [works], command))
    assert_error(run("test_m.py::block"), left_out(KEY, [f"{KEY}::test_1", f"{KEY}::test_2"], command))
    assert_error(run("-k", "test_1"), left_out(KEY, [f"{KEY}::test_2", works], command))


@BOTH
def test_every_test_of_the_class_in_a_collector_that_a_hook_gives_beside_it(pytester, run):
    block = """
    class Block(pytest.Collector):
        def collect(self):
            yield Check.from_parent(self, name=f"in_{self.name}")
            if self.name == "block":
                yield Block.from_parent(self, name="more")
                inner = pytest.Class.from_parent(self, name="Inner")
                inner.obj = self.parent.obj.Inner
                yield inner
    """
    inner = inside("Inner", '@pytest.mark.wave("mian")\n' + method("test_2"))
    pytester.makeini(INI)
    pytester.makeconftest(gives('[cls, Block.from_parent(cls, name="block")]') + textwrap.dedent(block))
    pytester.makepyfile(test_m=module(class_k(TEST_1, inner), asks=""))

    # The tests of a class in the collector are not those of the class around it, so the undeclared wave is no error.
    assert_passed(run("-k", "test_1 or in_block or in_more"), 3)
    error = left_out(KEY, [f"{KEY}::block::more::in_more"], "test_m.py, which runs the other tests there as well")
    assert_error(run("-k", "test_1 or in_block"), error)


@BOTH
def test_marker_of_a_class_asks_for_a_collector_in_it_that_a_hook_gives_beside_it(pytester, run):
    block = """
    class Block(pytest.Collector):
        def collect(self):
            yield Check.from_parent(self, name="works")
    """
    pytester.makeini(INI)
    pytester.makeconftest(gives('[Block.from_parent(cls, name="block"), cls]') + textwrap.dedent(block))
    pytester.makepyfile(test_m=module(class_k(BY_CLASS + TEST_1), asks=""))

    # The test of the block has the marker of the class, and test_1 one of its own that says nothing of the keyword.
    assert_error(run(KEY), disagree(f"{KEY}::block::works", f"{KEY}::test_1", KEY))


@BOTH
def test_class_that_a_hook_gives_in_another_report_counts_with_the_object_of_the_selected_test(pytester, run):
    one = "\n\ndef pytest_collection_modifyitems(items):\n    del items[1:]\n"
    pytester.makeini(INI)
    pytester.makeconftest(gives('[cls, own(cls, "Inner")]') + NUMBERED + one)
    inner = inside("Inner", "def test_1(self, number):\n    pass\n", marker=CLASS_ASKS)
    pytester.makepyfile(test_m=module(class_k(inner, marker=""), asks=""))

    # Each of the objects of the class has a test of its own.
    result = run("--keep-duplicates", "test_m.py", "test_m.py")
    assert_passed(result, 1)
    assert set(result.outcomes) == {f"{KEY}::Inner::test_1[1]"}


#: Gives a test of the class TestK, in an object of its own, where the class HOLDER lists its test_moved.
MOVES_A_TEST = CHECK + """

def pytest_pycollect_makeitem(collector, name, obj):
    if name == "test_moved" and collector.name == "HOLDER":
        cls = pytest.Class.from_parent(collector.getparent(pytest.Module), name="TestK")
        assert cls.obj
        test = Check.from_parent(cls, name="moved")
        test.add_marker(pytest.mark.wave("WAVE"))
        return test
"""


@BOTH
def test_test_that_a_hook_gives_in_the_report_of_another_class_is_of_its_own_class(pytester, run):
    pytester.makeini(INI)
    moves = MOVES_A_TEST.replace("HOLDER", "TestLast")
    last = class_k(method("test_2"), method("test_moved")).replace("TestK", "TestLast")
    pytester.makepyfile(test_m=module(class_k(TEST_1), last, asks=""))

    pytester.makeconftest(module(moves.replace("WAVE", "main"), asks=""))
    error = left_out(KEY, [f"{KEY}::moved"], "test_m.py, which runs the other tests there as well")
    assert_error(run("-k", "test_1"), error)
    assert_passed(run(), 3)
    # The class whose report lists it is whole without it, and does not have it classified.
    pytester.makeconftest(module(moves.replace("WAVE", "undeclared"), asks=""))
    assert_passed(run("-k", "test_2"), 1)


@BOTH
def test_test_that_a_hook_gives_in_the_report_of_a_class_with_the_name_of_its_own_is_of_its_own_class(pytester, run):
    # The hook has test_2 run after test_3: the report of the class in TestK leaves it out, and that of the class in TestLast lists it.
    hook = """
    later = []


    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "test_2":
            later.append(pytest.Function.from_parent(collector, name=name))
            return []
        return [pytest.Function.from_parent(collector, name=name), *later] if name == "test_3" else None
    """
    first = inside("TestInner", method("test_1"), method("test_2"), marker=CLASS_ASKS)
    last = class_k(inside("TestInner", method("test_3")), marker="").replace("TestK", "TestLast")
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(first, marker=""), last, asks=""))

    key = f"{KEY}::TestInner"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], "test_m.py, which runs the other tests there as well"))
    assert_passed(run(), 3)


@BOTH
def test_test_that_a_hook_gives_in_the_report_of_a_class_inside_its_own_is_of_its_own_class(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(module(MOVES_A_TEST.replace("HOLDER", "TestInner").replace("WAVE", "main"), asks=""))
    inner = inside("TestInner", method("test_2"), method("test_moved"))
    pytester.makepyfile(test_m=module(class_k(TEST_1, inner), asks=""))

    error = left_out(KEY, [f"{KEY}::moved"], "test_m.py, which runs the other tests there as well")
    assert_error(run("-k", "test_1"), error)
    assert_passed(run(), 3)


@BOTH
def test_groups_are_read_again_until_nothing_more_is_collected(pytester, run):
    chain = """
    class Last(pytest.Collector):
        def collect(self):
            module = pytest.Module.from_parent(self.parent, path=self.path)
            assert module.obj  # read, so that the node has the markers of the module
            return [Check.from_parent(module, name="last")]


    class Chain(pytest.Collector):
        def collect(self):
            number, folder = int(self.name) - 1, self.getparent(pytest.Directory)
            if number:
                module = pytest.Module.from_parent(folder, path=folder.path / f"test_k{number}.py")
                return [Chain.from_parent(pytest.Class.from_parent(module, name="TestK"), name=str(number))]
            return [Last.from_parent(folder, path=folder.path / "test_m.py", name="last", nodeid="test_m.py")]


    def pytest_pycollect_makeitem(collector, name, obj):
        return Chain.from_parent(collector, name="3") if name == "chain" else None
    """
    files = {f"test_k{number}": module(class_k(TEST_1, *["chain = None"] * (number == 3)), asks="") for number in (1, 2, 3)}
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, chain, asks=""))
    pytester.makepyfile(test_m=module(functions("test_a")), **files)

    # Under these node ids pytest does not collect the chain.  For the check, the collector in the class of the third file lists one of
    # the class of the second, that one another of the class of the first, and that one a collector of test_m.py, whose report has a
    # test of the module.  The groups are read in the other order, so each of the four is collected when all groups are read once more.
    arguments = "test_m.py::test_a", *(f"test_k{number}.py::TestK::test_1" for number in (1, 2, 3))
    assert_error(run(*arguments), left_out("test_m.py", ["test_m.py::last"]))
    assert_passed(run(), 5)


@BOTH
def test_test_in_another_object_of_its_class_that_a_hook_gives_in_the_report_of_the_class(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(module(MOVES_A_TEST.replace("HOLDER", "TestK").replace("WAVE", "main"), asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_moved")), asks=""))

    # The report of the class lists it, so pytest runs it by the name of the class.
    assert_error(run("-k", "test_1"), left_out(KEY, [f"{KEY}::moved"], KEY))
    assert_passed(run(KEY), 2)


@BOTH
@pytest.mark.parametrize("of", ["the directory", "another module"])
def test_test_that_a_hook_gives_in_the_report_of_a_module_and_that_is_none_of_the_module(pytester, run, of):
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "test_0":
            parent = collector.parent
            if ANOTHER:
                parent = pytest.Module.from_parent(parent, path=collector.path.with_name("test_n.py"))
            stray = Check.from_parent(parent, name="stray")
            stray.add_marker(MARKER)
            return stray
    """
    conftest = module(CHECK, hook, asks="").replace("ANOTHER", str(of == "another module"))
    pytester.makeini(INI)
    pytester.makeconftest(conftest.replace("MARKER", 'pytest.mark.wave("main")'))
    asks = f"@{ASKS}\n"
    pytester.makepyfile(test_m=module(functions("test_0"), asks + functions("test_1"), asks + functions("test_2"), asks=""))

    # It is in the group of the directory, or of the other module.
    assert_passed(run(), 3)
    assert_error(run("-k", "test_1"), left_out("test_m.py", ["test_m.py::test_2"], "test_m.py"))
    # So it is not classified with the module, where its undeclared wave would be an error.
    pytester.makeconftest(conftest.replace("MARKER", 'pytest.mark.wave("undeclared")'))
    assert_passed(run("-k", "test_1 or test_2"), 2)

    # Nor does it ask for the group of the module, where the undeclared wave of a test that is left out is no error then.
    pytester.makeconftest(conftest.replace("MARKER", ASKS))
    wrong = '@pytest.mark.wave("mian")\n' + functions("test_2")
    pytester.makepyfile(test_m=module(functions("test_0", "test_1"), wrong, asks=""))
    assert_passed(run("-k", "test_1"), 1)


@BOTH
def test_class_of_another_module_that_a_hook_gives_in_the_report_of_a_module_is_not_collected_for_it(pytester, run):
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "test_0":
            other = pytest.Module.from_parent(collector.parent, path=collector.path.with_name("test_n.py"))
            return pytest.Class.from_parent(other, name="TestK")
    """
    fails = '@pytest.mark.parametrize("missing", [1])\ndef test_3(self):\n    pass\n'
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_0", "test_1", "test_2")), test_n=module(class_k(fails, marker=""), asks=""))

    # The two tests are the whole group, and that the class fails to collect is no error of a run that does not have it.
    assert_passed(run("test_m.py::test_1", "test_m.py::test_2"), 2)
    assert_error(run("test_m.py::test_1"), left_out("test_m.py", ["test_m.py::test_2"], "test_m.py"))


@BOTH
def test_test_of_the_module_that_a_hook_gives_in_the_report_of_a_class_is_a_test_of_the_module(pytester, run):
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "test_1":
            return Check.from_parent(collector.parent, name="moved")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2"), marker="")))

    assert_passed(run(), 2)
    assert_error(run("-k", "test_2"), left_out("test_m.py", ["test_m.py::moved"], "test_m.py"))


#: Gives what GIVEN stands for in the report of the directory of test_m.py, in place of the module.
IN_PLACE_OF_THE_MODULE = """

@pytest.hookimpl(wrapper=True)
def pytest_collect_file(file_path, parent):
    collectors = yield
    if file_path.name == "test_m.py":
        module, = collectors
        return GIVEN
    return collectors
"""

#: What it gives there, what the module has after test_1, and which tests a run of test_1 alone leaves out.
GIVEN_OF_THE_MODULE = {
    "a test beside the module": ("[module, Check.from_parent(module, name='given')]", functions("test_2"), ["test_2", "given"]),
    "a test before the module": ("[Check.from_parent(module, name='given'), module]", functions("test_2"), ["test_2", "given"]),
    "its tests": ("module.collect()", functions("test_2", "test_3"), ["test_2", "test_3"]),
    "two of its three tests": ("module.collect()[:2]", functions("test_2", "test_3"), ["test_2"]),
    "a function and a class": ("module.collect()", class_k(method("test_2"), marker=""), ["TestK::test_2"]),
    "a function and the tests of a block": (
        "[module.collect()[0], *module.collect()[1].collect()]",
        block("describe_block", IT_WORKS),
        ["describe_block::it_works"],
    ),
    "a function and a block": ("module.collect()", block("describe_block", IT_WORKS), ["describe_block::it_works"]),
    "a function and the tests of a class": (
        "[module.collect()[0], *module.collect()[1].collect()]",
        class_k(method("test_2"), marker=""),
        ["TestK::test_2"],
    ),
}


@BOTH
@pytest.mark.parametrize("case", list(GIVEN_OF_THE_MODULE))
def test_what_a_hook_gives_of_a_module_in_the_report_of_its_directory_is_of_the_module(pytester, run, case):
    given, source, others = GIVEN_OF_THE_MODULE[case]
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE + CHECK + IN_PLACE_OF_THE_MODULE.replace("GIVEN", given))
    pytester.makepyfile(test_m=module(functions("test_1"), source), test_n=functions("test_n"))

    # pytest gives them to a run by the path of the file.
    assert_error(run("-k", "test_1"), left_out("test_m.py", [f"test_m.py::{test}" for test in others], "test_m.py"))
    assert_passed(run("test_m.py"), 1 + len(others))
    # A test of another group makes no difference, and the whole group is no partial selection.
    assert_passed(run("-k", "test_n"), 1)
    assert_passed(run(), 2 + len(others))


@BOTH
def test_tests_of_a_class_that_a_hook_gives_in_place_of_its_module_are_all_of_the_class(pytester, run):
    given = "module.collect()[0].collect()[:2]"
    pytester.makeini(INI)
    pytester.makeconftest(module(IN_PLACE_OF_THE_MODULE.replace("GIVEN", given), asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2"), method("test_3")), asks=""))

    # pytest collects neither the module nor the class, so test_3 is no test of the run.
    assert_passed(run(), 2)
    assert_error(run("-k", "test_1"), "group 'test_m.py::TestK' of wave 'main'", "leaves out test_m.py::TestK::test_2: ")


@BOTH
@pytest.mark.parametrize("given", ["a class", "a test"])
def test_what_a_hook_gives_in_place_of_a_module_in_a_directory_below_is_all_of_it(pytester, run, given):
    first = class_k(TEST_1, marker="") if given == "a class" else functions("test_1")
    pytester.makeini(INI)
    pytester.makeconftest(module(IN_PLACE_OF_THE_MODULE.replace("GIVEN", "module.collect()[:1]"), asks=""))
    (pytester.mkdir("sub") / "test_m.py").write_text(module(first, functions("test_2")))

    # pytest does not collect the module, so test_2 is no test of the run.
    assert_passed(run(), 1)


@BOTH
def test_what_a_hook_gives_in_place_of_a_module_is_all_of_it_for_each_object_of_the_module(pytester, run):
    given = IN_PLACE_OF_THE_MODULE.replace("GIVEN", "module.collect()[:2]")
    pytester.makeini(INI)
    pytester.makeconftest(module(given, "def pytest_collection_modifyitems(items):\n    items.reverse()\n", asks=""))
    pytester.makepyfile(test_m=module(functions("test_1", "test_2", "test_3")))

    # The two arguments make two objects of the module, neither of which pytest collects, and the hook puts the tests of the first at
    # the end.
    assert_all_passed(run("--keep-duplicates", "test_m.py", "test_m.py"), 4)


@BOTH
def test_what_a_hook_gives_in_place_of_a_module_is_all_of_it_where_one_gives_a_test_in_another_file_as_well(pytester, run):
    gives_another = """
    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name != "test_n":
            return made
        module = pytest.Module.from_parent(collector.parent, path=collector.path.with_name("test_m.py"))
        return [*made, pytest.Function.from_parent(module, name="test_1")]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(IN_PLACE_OF_THE_MODULE.replace("GIVEN", "module.collect()[:1]"), gives_another, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1", "test_2")), test_n=functions("test_n"))

    # The report of test_n.py comes after that of the directory.
    assert_all_passed(run(), 3)


@BOTH
def test_module_that_pytest_collects_with_no_directory_around_it_is_checked_as_any_other(pytester, run):
    by_name = "--pyargs", "-o", "pythonpath=."
    error = left_out("test_m.py", ["test_m.py::test_2"], "test_m.py")
    pytester.makeini(INI)
    two = module(functions("test_1", "test_2"))
    pytester.makepyfile(test_m=two, test_n=two)

    # So pytest collects a module in no package by its name.  The two modules have tests of the same names, and one of each is selected.
    assert_error(run(*by_name, "test_m::test_1", "test_n::test_2"), error)
    assert_passed(run(*by_name, "test_m", "test_n"), 4)
    # A hook gives the tests of the one in its place, and the report of the session, which lists them, is not read.
    pytester.makeconftest("import pytest\n" + IN_PLACE_OF_THE_MODULE.replace("GIVEN", "module.collect()"))
    assert_error(run(*by_name, "test_m", "-k", "test_1"), error)
    assert_passed(run(*by_name, "test_m"), 2)


@BOTH
def test_two_modules_that_pytest_collects_with_no_directory_around_them_are_told_apart(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_1", "test_2")), test_n=module(functions("test_1", "test_2")))

    arguments = "--pyargs", "test_m", "test_n", "-o", "pythonpath=."
    assert_passed(run(*arguments), 4)
    for path in "test_m.py", "test_n.py":
        assert_error(run(*arguments, "--deselect", f"{path}::test_2"), left_out(path, [f"{path}::test_2"], path))


@BOTH
def test_what_a_hook_gives_of_a_module_in_the_report_of_its_directory_asks_for_the_module(pytester, run):
    marked = f"@{ASKS}\n"
    conftest = CHECK + IN_PLACE_OF_THE_MODULE
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_1"), asks=""))
    pytester.makeconftest("import pytest\n" + conftest.replace("GIVEN", "[module, given(module)]") + textwrap.dedent(f"""

    def given(module):
        test = Check.from_parent(module, name="given")
        test.add_marker({ASKS})
        return test
    """))

    # A test beside the module, a test in its place, and a class there, which asks and not its test.
    assert_error(run("-k", "test_1"), disagree("test_m.py::given", "test_m.py::test_1", "test_m.py"))
    pytester.makeconftest("import pytest\n" + conftest.replace("GIVEN", "module.collect()"))
    for source, asking in (marked + functions("test_2"), "test_2"), (class_k(method("test_2"), marker=marked), "TestK::test_2"):
        pytester.makepyfile(test_m=module(functions("test_1"), source, asks=""))
        assert_error(run("-k", "test_1"), disagree(f"test_m.py::{asking}", "test_m.py::test_1", "test_m.py"))


@BOTH
def test_keyword_of_a_module_counts_where_a_hook_gives_only_collectors_of_its_own_in_its_place(pytester, run):
    blocks = """
    class Block(pytest.Collector):
        def collect(self):
            return [Check.from_parent(self, name="it_works")]


    def pytest_pycollect_makeitem(collector, name, obj):
        if name.startswith("describe_"):
            block = Block.from_parent(collector, name=name)
            if name == "describe_one":
                block.add_marker(pytest.mark.wave_group(by="module"))
            return block
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, blocks, IN_PLACE_OF_THE_MODULE.replace("GIVEN", "module.collect()"), asks=""))
    pytester.makepyfile(test_m=module("describe_one = describe_two = None"))

    # No test and no class directly in the module shows its marker, nor is a block a module collector, and the closest marker of the
    # selected test is another one.
    error = disagree("test_m.py::describe_two::it_works", "test_m.py::describe_one::it_works", "test_m.py")
    assert_error(run("-k", "describe_one"), error)


@BOTH
def test_keyword_of_a_module_counts_where_a_hook_gives_only_blocks_in_its_place(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE + IN_PLACE_OF_THE_MODULE.replace("GIVEN", "module.collect()"))
    pytester.makepyfile(test_m=module(block("describe_one", IT_WORKS), block("describe_two", IT_WORKS)))

    # There is no test and no class directly in the module that shows its marker.
    assert_error(run("-k", "describe_one"), left_out("test_m.py", ["test_m.py::describe_two::it_works"], "test_m.py"))
    assert_passed(run("test_m.py"), 2)
    # It counts also where the closest marker of the selected test is another one.
    marked = block("describe_one", IT_WORKS, marker='@pytest.mark.wave_group(by="module")\n')
    pytester.makepyfile(test_m=module(marked, block("describe_two", IT_WORKS)))
    error = disagree("test_m.py::describe_two::it_works", "test_m.py::describe_one::it_works", "test_m.py")
    assert_error(run("-k", "describe_one"), error)


@BOTH
def test_keyword_on_a_test_counts_where_a_collector_in_the_module_lists_the_test(pytester, run):
    hook = """
    class Cases(pytest.Collector):
        def collect(self):
            for number in 1, 2:
                yield pytest.Function.from_parent(self.parent, name=f"{self.name}[{number}]", callobj=self.function)


    @pytest.hookimpl(tryfirst=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        if name.startswith("test_api"):
            cases = Cases.from_parent(collector, name=name)
            cases.function = obj
            return cases
    """
    marked = f"@{ASKS}\n"
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(marked + functions("test_api_1"), marked + functions("test_api_2"), asks=""))

    # The tests are directly in the module, so the keyword is in its place, but the report of the module does not list them.
    error = left_out("test_m.py", ["test_m.py::test_api_2[1]", "test_m.py::test_api_2[2]"], "test_m.py")
    assert_error(run("-k", "test_api_1"), error)
    assert_passed(run("test_m.py"), 4)


@BOTH
def test_keyword_on_a_test_that_a_hook_adds_in_the_module_asks_for_the_module(pytester, run):
    hook = f"""
    def pytest_collection_modifyitems(items):
        test = Check.from_parent(items[0].parent, name="test_added")
        test.add_marker({ASKS})
        items.append(test)
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1"), asks=""))

    # No report lists the test, and nothing else in the module asks.
    assert_error(run("-k", "test_added"), disagree("test_m.py::test_added", "test_m.py::test_1", "test_m.py"))


@BOTH
@pytest.mark.parametrize(
    "given", ["module.collect()", "[module, Check.from_parent(module, name='given')]"], ids=["in its place", "beside it"]
)
def test_what_a_hook_gives_of_a_module_in_the_reports_of_two_objects_of_its_directory_is_given_once(pytester, run, given):
    pytester.makeini(INI)
    pytester.makeconftest("import pytest\n" + CHECK + IN_PLACE_OF_THE_MODULE.replace("GIVEN", given))
    package = pytester.mkpydir("pkg")
    (package / "test_m.py").write_text(module(functions("test_1", "test_2")))
    (package / "test_n.py").write_text(functions("test_n"))

    # With --pyargs, the name of a module and a path make two objects of the package, one of them with a directory above it.
    assert_passed(run("--pyargs", "pkg.test_m", "pkg/test_n.py"), 4 if "Check" in given else 3)


@BOTH
def test_what_a_hook_gives_of_a_module_with_the_keyword_in_no_place_asks_for_nothing(pytester, run):
    wrong = '@pytest.mark.wave("mian")\n' + functions("test_wrong")
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE + IN_PLACE_OF_THE_MODULE.replace("GIVEN", "module.collect()"))

    # A block, and a class with by="class", are no places for the keyword of the group of the module.  So the module is not checked,
    # and the undeclared wave of a test that is not selected is no error.
    for given in block("describe_x", IT_WORKS, marker=f"@{ASKS}\n"), class_k(method("test_2")):
        pytester.makepyfile(test_m=module(functions("test_1"), wrong, given, asks=""))
        assert_passed(run("-k", "test_1"), 1)


@BOTH
def test_what_a_hook_gives_of_each_of_two_modules_is_of_its_own(pytester, run):
    hook = IN_PLACE_OF_THE_MODULE.replace('file_path.name == "test_m.py"', 'file_path.name.startswith("test_")')
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, hook.replace("GIVEN", "[module, Check.from_parent(module, name='given')]"), asks=""))
    pytester.makepyfile(test_m=module(functions("test_1")), test_n=module(functions("test_2")))

    for file, test in ("test_m.py", "test_1"), ("test_n.py", "test_2"):
        assert_error(run("-k", test), left_out(file, [f"{file}::given"], file))
    assert_passed(run(), 4)


#: A plugin's file with one module in it, whose tests are those of cells.py.  The module has a node id of its own.
ONE_MODULE_IN_A_FILE = MODULES_IN_A_FILE.replace("NAMES", '["first"]').replace("NODEID", 'f"{self.nodeid}::{name}"')


@BOTH
def test_test_that_a_plugin_gives_beside_a_module_in_a_file_of_its_own_is_of_the_module(pytester, run):
    part = "Part.from_parent(self, path=self.path, name=name, nodeid=f\"{self.nodeid}::{name}\")"
    given = f"yield (part := {part})\n            yield Check.from_parent(part, name='given')"
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, ONE_MODULE_IN_A_FILE.replace(f"yield {part}", given), asks=""))
    pytester.makepyfile(cells=module(functions("test_1")))
    (pytester.path / "test_x.doc").touch()

    # The names of the module do not run it.
    key, command = "test_x.doc::chapter::first", "test_x.doc, which runs the other tests there as well"
    for arguments in ("-k", "test_1"), (key,):
        assert_error(run(*arguments), left_out(key, [f"{key}::given"], command))
    assert_passed(run("test_x.doc"), 2)


@BOTH
@pytest.mark.parametrize("around, names", [("part", "moved"), ("pytest.Class.from_parent(part, name='TestMoved')", "TestMoved::moved")])
def test_test_in_another_object_of_a_module_that_a_plugin_makes_in_a_file_of_its_own(pytester, run, around, names):
    hook = f"""
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "test_moved":
            part = Part.from_parent(collector.parent, path=collector.path, name=collector.name, nodeid=collector.nodeid)
            assert part.obj
            return Check.from_parent({around}, name="moved")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, ONE_MODULE_IN_A_FILE, hook, asks=""))
    pytester.makepyfile(cells=module(functions("test_1", "test_moved")))
    (pytester.path / "test_x.doc").touch()

    # The report of the module lists it, so it is none beside the module: the names of the module run it, also where no report lists
    # the class of the test.
    key = "test_x.doc::chapter::first"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::{names}"], key))
    assert_passed(run(key), 2)


#: Gives a test of the module test_m.py, in an object of its own, where a module lists its test_moved.
MOVES_A_TEST_OF_THE_MODULE = CHECK + """

def pytest_pycollect_makeitem(collector, name, obj):
    if name == "test_moved":
        module = pytest.Module.from_parent(collector.parent, path=collector.path.with_name("test_m.py"))
        assert module.obj
        test = Check.from_parent(module, name="moved")
        test.add_marker(pytest.mark.wave("WAVE"))
        return test
"""


@BOTH
def test_test_that_a_hook_gives_in_the_report_of_another_module_is_of_its_own_module(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_1")), test_n=module(functions("test_2", "test_moved")))

    pytester.makeconftest(module(MOVES_A_TEST_OF_THE_MODULE.replace("WAVE", "main"), asks=""))
    error = "group 'test_m.py' of wave 'main' allows no partial selection", "the run leaves out test_m.py::moved: select the whole group"
    assert_error(run("-k", "test_1"), *error)
    assert_passed(run(), 3)
    # The module whose report lists it is whole without it, and does not have it classified.
    pytester.makeconftest(module(MOVES_A_TEST_OF_THE_MODULE.replace("WAVE", "undeclared"), asks=""))
    assert_passed(run("-k", "test_2"), 1)


@BOTH
def test_test_that_a_hook_gives_in_the_report_of_a_file_inside_its_own_is_of_its_own_module(pytester, run):
    moves = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "included":
            return pytest.Module.from_parent(collector, path=collector.path.with_name(obj))
        if name == "test_moved":
            return Check.from_parent(collector.parent, name="moved")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, moves, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1"), 'included = "checks.py"'), checks=functions("test_2", "test_moved"))

    # The report of checks.py, which test_m.py includes, lists a test of test_m.py.
    error = "group 'test_m.py' of wave 'main' allows no partial selection", "the run leaves out test_m.py::moved: select the whole group"
    assert_error(run("-k", "test_1"), *error)
    assert_passed(run(), 3)


@BOTH
def test_test_that_a_hook_gives_in_the_report_of_a_class_of_another_module_is_of_its_own_module(pytester, run):
    moves = MOVES_A_TEST_OF_THE_MODULE.replace("collector.parent,", "collector.getparent(pytest.Directory),").replace("WAVE", "main")
    pytester.makeini(INI)
    pytester.makeconftest(module(moves, asks=""))
    pytester.makepyfile(
        test_m=module(functions("test_1")), test_n=module(functions("test_2"), class_k(method("test_moved"), marker=""))
    )

    error = "group 'test_m.py' of wave 'main' allows no partial selection", "the run leaves out test_m.py::moved: select the whole group"
    assert_error(run("-k", "test_1"), *error)
    assert_passed(run(), 3)
    # Under these node ids pytest does not collect the class, but the check does for test_n.py, whichever of the two is read first.
    for arguments in ("test_m.py::test_1", "test_n.py::test_2"), ("test_n.py::test_2", "test_m.py::test_1"):
        assert_error(run(*arguments), *error)


#: Collects a file in the module, or in the class, that names it as "included", as a plugin for suites can.
INCLUDES = """
import pytest


def pytest_pycollect_makeitem(collector, name, obj):
    if name == "included":
        return pytest.Module.from_parent(collector, path=collector.path.with_name(obj))
"""
#: What names the file test_b.py in test_a.py.
INCLUDED = {"in the module": 'included = "test_b.py"\n', "in a class": 'class TestIncludes:\n    included = "test_b.py"\n'}


@BOTH
@pytest.mark.parametrize("where", list(INCLUDED))
def test_file_that_a_plugin_collects_in_another_as_well_counts_where_a_selected_test_is_in_it(pytester, run, where):
    pytester.makeini(INI)
    pytester.makeconftest(INCLUDES + COLLECTSTART)
    pytester.makepyfile(test_a=module(functions("test_own"), INCLUDED[where], asks=""), test_b=module(functions("test_1", "test_2")))

    # pytest collects test_b.py for its path, and not that in test_a.py.  Nor does the check, since no selected test is in that one.
    assert_passed(run("test_a.py::test_own", "test_b.py"), 3)
    for process, lines in collected(pytester, run).items():
        assert lines.count("test_b.py") == 1, (process, lines)
    error = left_out("test_b.py", ["test_b.py::test_2"], "test_b.py")
    assert_error(run("test_a.py::test_own", "test_b.py::test_1"), error)
    # The tests of test_b.py in test_a.py are of the group of test_b.py as well, but there its pytestmark is no place for the
    # keyword (item 21, decision 16).  Where pytest collects both, it does not count while those in test_a.py are left out.
    one = "test_own or (test_b and not test_a)"
    assert_passed(run("-k", one), 3)
    place = "test_b.py::test_1: no_partial_selection of a group keyed by the module goes in", "not on test_b.py: "
    assert_error(run("test_a.py"), *place)
    # With by="class" it is a place for the keyword.  One of the two can be selected alone, but not one and a part of the other.
    pytester.makepyfile(test_b=module(class_k(TEST_1, method("test_2")), asks=""))
    for arguments in ("test_a.py",), ("test_a.py::test_own", "test_b.py"), ("-k", one):
        assert_passed(run(*arguments), 3)
    assert_all_passed(run(), 5)
    # pytest finds the one in test_a.py by the names below test_a.py.
    inside = f"test_a.py::{'TestIncludes::' if where == 'in a class' else ''}test_b.py::TestK"
    key, others = "test_b.py::TestK", ["test_b.py::TestK::test_2"]
    assert_error(run("test_a.py", "-k", "test_own or test_1"), left_out(key, others, inside))
    assert_error(run("test_a.py", "test_b.py::TestK::test_1"), left_out(key, others, key))
    assert_passed(run(inside), 2)


@BOTH
@pytest.mark.parametrize("where", list(INCLUDED))
def test_file_that_a_plugin_collects_in_another_as_well_is_not_collected_itself_for_the_check(pytester, run, where):
    pytester.makeini(INI)
    pytester.makeconftest(INCLUDES + COLLECTSTART)
    source = module(class_k(TEST_1, method("test_2")), asks="")
    pytester.makepyfile(test_a=module(functions("test_own"), INCLUDED[where], asks=""), test_b=source)

    # The report of the directory lists test_b.py, in which no test is selected.
    assert_passed(run("test_a.py"), 3)
    for process, lines in collected(pytester, run).items():
        assert lines.count("test_b.py") == 1, (process, lines)


@BOTH
def test_file_that_a_plugin_collects_in_one_of_the_same_name_is_told_apart_from_that_one(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(INCLUDES.replace("collector.path.with_name(obj)", "collector.path.parent.parent / obj") + COLLECTSTART)
    for name in "a", "b":
        pytester.mkpydir(name)
    (pytester.path / "a/test_m.py").write_text(module(functions("test_own"), 'included = "b/test_m.py"\n', asks=""))
    (pytester.path / "b/test_m.py").write_text(module(functions("test_1", "test_2")))

    # The check does not collect the b/test_m.py that a/test_m.py lists.
    assert_passed(run("a/test_m.py::test_own", "b/test_m.py"), 3)
    for process, lines in collected(pytester, run).items():
        assert lines.count("b/test_m.py") == 1, (process, lines)


@BOTH
@pytest.mark.parametrize("where", list(INCLUDED))
def test_file_that_a_plugin_collects_in_a_module_is_no_part_of_the_module(pytester, run, where):
    pytester.makeini(INI)
    pytester.makeconftest(INCLUDES + COLLECTSTART)
    on_each = "".join(f"@{ASKS}\n{functions(name)}\n" for name in ("test_own", "test_more"))
    pytester.makepyfile(
        test_a=module(on_each, INCLUDED[where], asks=""),
        test_b=functions("test_1", "test_2"),
        test_c=module(functions("test_own"), INCLUDED[where]),
    )

    # The group of test_a.py is whole without the tests of test_b.py, which the check does not collect there, and need not agree
    # with them on the keyword.
    assert_passed(run("test_a.py::test_own", "test_a.py::test_more"), 2)
    for process, lines in collected(pytester, run).items():
        assert "test_b.py" not in lines, (process, lines)
    assert_error(run("test_a.py", "-k", "test_own or test_1"), left_out("test_a.py", ["test_a.py::test_more"], "test_a.py"))
    assert_passed(run("test_a.py"), 4)
    # The pytestmark of test_c.py reaches the tests of test_b.py in it, and asks for each of the two groups.
    assert_passed(run("test_c.py::test_own"), 1)
    assert_passed(run("test_c.py"), 3)
    inside = f"test_c.py::{'TestIncludes::' if where == 'in a class' else ''}test_b.py"
    assert_error(run("test_c.py", "-k", "test_own or test_1"), left_out("test_b.py", ["test_b.py::test_2"], inside))
    assert_passed(run(inside), 2)


@BOTH
def test_doctests_of_a_file_that_a_plugin_collects_in_a_module_do_not_hide_its_module(pytester, run):
    # The plugin asks the hook of pytest for the collectors of the file, which are two with --doctest-modules.
    includes = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "included":
            made = collector.ihook.pytest_collect_file(file_path=collector.path.with_name(obj), parent=collector)
            return [one for some in made for one in (some if isinstance(some, list) else [some])]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(includes, asks=""))
    source = '"""The file.\n\n>>> 1 + 1\n2\n"""\n\n' + functions("test_1")
    pytester.makepyfile(test_a=module(functions("test_own"), INCLUDED["in the module"]), test_b=source)

    # The one test of test_b.py that is selected is its doctest.
    result = run("--doctest-modules", "test_a.py", "--deselect", "test_b.py::test_1")
    assert_error(result, left_out("test_b.py", ["test_b.py::test_1"], "test_a.py::test_b.py"))
    assert_passed(run("--doctest-modules", "test_a.py"), 3)


@BOTH
def test_every_object_of_a_file_that_a_plugin_collects_in_a_module_is_checked(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(INCLUDES + NUMBERED)
    source = functions("test_1") + "\n\ndef test_2(number):\n    pass\n"
    pytester.makepyfile(test_a=module(functions("test_own"), INCLUDED["in the module"]), test_b=source)

    # The two arguments make two objects of test_a.py, and with them two of the test_b.py in it.  The first is not the last to report.
    test = "test_b.py::test_2[1]"
    result = run("--keep-duplicates", "test_a.py", "test_a.py", "--deselect", test)
    assert_error(result, left_out("test_b.py", [test], "test_a.py::test_b.py"))


#: The keyword in the file test_b.py, beside a test_1 without it, and where test_2 has it from.
KEYWORD_IN_THE_FILE = {
    "in the pytestmark": (module('@pytest.mark.wave_group(by="module")\n' + functions("test_1"), functions("test_2")), "test_b.py"),
    "on a test": (module(functions("test_1"), f"@{ASKS}\n" + functions("test_2"), asks=""), "test_b.py::test_2"),
    "on a class": (
        module(functions("test_1"), class_k(method("test_2"), marker=f"@{ASKS}\n"), asks=""),
        "test_b.py::TestK (the marker may come from a base class of it)",
    ),
}


@BOTH
@pytest.mark.parametrize("place", list(KEYWORD_IN_THE_FILE))
def test_keyword_in_a_file_that_a_plugin_collects_in_a_module_asks_for_nothing(pytester, run, place):
    content, holder = KEYWORD_IN_THE_FILE[place]
    pytester.makeini(INI)
    pytester.makeconftest(INCLUDES)
    pytester.makepyfile(test_a=INCLUDED["in the module"], test_b=content)

    # The places of the keyword are those of the module around the file (item 21, decision 16).  Elsewhere it is an error of a test
    # that has it, and a run without that test does not have the group checked.
    assert_passed(run("test_a.py", "-k", "test_1"), 1)
    error = "test_2: no_partial_selection of a group keyed by the module goes in the module's pytestmark", f"not on {holder}:"
    assert_error(run("test_a.py", "-k", "test_2"), *error)
    # Where pytest collects the file itself, they are its own.
    error = "test_2 and test_b.py::test_1 are in one group, 'test_b.py' of wave 'main', but only the first has no_partial_selection=True"
    assert_error(run("test_b.py", "-k", "test_1"), error)


@BOTH
def test_module_with_the_node_id_of_another_file_does_not_ask_for_that_file(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        import pytest


        class Notes(pytest.Module):
            def collect(self):
                return [pytest.Function.from_parent(self, name="test_note", callobj=lambda: None)]


        def pytest_pycollect_makeitem(collector, name, obj):
            if name == "notes":
                other = pytest.Module.from_parent(collector.parent, path=collector.path.with_name("test_b.py"))
                notes = Notes.from_parent(collector, path=collector.path, nodeid=other.nodeid)
                return [notes, pytest.Function.from_parent(other, name="test_1")]
        """
    )
    fails = 'class TestK:\n    pytestmark = "slow"\n'
    pytester.makepyfile(test_a=module(functions("test_own"), "notes = True\n"), test_b=module(functions("test_1"), fails, asks=""))

    # The plugin's module has the path of test_a.py, so its test is of that file's group.  The keyword that reaches it from there asks
    # for that group, and not for the one of test_b.py, which the check would collect for the test_1 in test_a.py, with an error.
    assert_passed(run("test_a.py"), 3)
    assert_error(run("test_a.py", "-k", "not test_note"), left_out("test_a.py", ["test_b.py::test_note"], "test_a.py"))


@BOTH
def test_class_in_two_copies_of_its_file_counts_where_a_test_of_its_own_group_is_selected(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(INCLUDES)
    pytester.makepyfile(
        test_a=module(functions("test_own"), INCLUDED["in the module"]),
        test_b=module(functions("test_1"), class_k(method("test_2")), asks=""),
    )

    # The pytestmark of test_a.py asks for the group of test_1, whose module is checked in test_a.py.  TestK is read there, but
    # no test of its own group is selected in it: that group is whole in test_b.py.
    assert_all_passed(run("test_b.py::TestK", "test_a.py::test_b.py::test_1"), 2)


@BOTH
def test_what_asks_is_looked_for_in_each_copy_of_a_file_with_a_selected_test(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(INCLUDES)
    by_class = ASKS.replace("module", "class")
    pytester.makepyfile(
        test_a=module(functions("test_own"), INCLUDED["in the module"], asks=by_class),
        test_b=module(class_k(BY_CLASS + TEST_1, method("test_2"), marker=""), asks=""),
    )

    # Where test_a.py includes test_b.py, its pytestmark asks for the group of TestK.  In test_b.py itself nothing does.
    test_1, test_2 = "test_b.py::TestK::test_1", "test_b.py::TestK::test_2"
    for arguments in ((test_1, f"test_a.py::{test_1}"), (f"test_a.py::{test_1}", test_1)):
        assert_error(run(*arguments), disagree(test_2, test_1, "test_b.py::TestK"))


@BOTH
def test_what_a_hook_gives_of_a_copy_of_a_file_counts_where_a_selected_test_is_in_the_copy(pytester, run):
    copy = "pytest.Module.from_parent(collector, path=collector.path.with_name(obj))"
    pytester.makeini(INI)
    pytester.makeconftest(INCLUDES.replace(copy, f"[copy := {copy}, *copy.collect()]"))
    pytester.makepyfile(test_a=module(functions("test_own"), INCLUDED["in the module"], asks=""), test_b=module(functions("test_1")))

    # The report of test_a.py lists test_b.py and what is in this copy, which is run twice there.
    assert_passed(run("test_a.py::test_own", "test_b.py"), 2)
    pytester.makepyfile(test_b=module(class_k(TEST_1), asks=""))
    assert_passed(run("test_a.py::test_own", "test_b.py"), 2)
    assert_all_passed(run("test_a.py"), 3)
    assert_error(run("test_a.py::test_b.py"), "group 'test_b.py::TestK' of wave 'main'", "leaves out test_b.py::TestK::test_1:")
    # What the hook gives is of test_b.py, not of the module around the copy, whose pytestmark asks for the group of test_b.py here.
    pytester.makepyfile(test_a=module(functions("test_own"), INCLUDED["in the module"]), test_b=functions("test_1"))
    assert_all_passed(run("test_a.py"), 3)
    error = left_out("test_b.py", ["test_b.py::test_1"], "test_a.py, which runs the other tests there as well")
    assert_error(run("test_a.py::test_b.py"), error)


@BOTH
def test_what_the_arguments_name_is_not_the_report_of_its_class(pytester, run):
    # A plain wrapper adds the test once pytest-waves has read the report.  So the first that lists it is that of the session, where the
    # node id names it.
    hook = """
    @pytest.hookimpl(wrapper=True)
    def pytest_make_collect_report(collector):
        report = yield
        if isinstance(collector, pytest.Module):
            report.result.append(check(own(collector), "added"))
        return report
    """
    pytester.makeini(INI)
    pytester.makeconftest(gives("cls") + textwrap.dedent(hook))
    pytester.makepyfile(test_m=module(class_k(TEST_1), asks=""))

    assert_passed(run("test_m.py"), 2)
    assert_error(run("test_m.py::added"), f"group {KEY!r}", "allows no partial selection", f"leaves out {KEY}::test_1:")

    # Nor is it given beside its class.  The hook leaves out what the first argument names, the test of another object of the class.
    pytester.makeconftest(NUMBERED + "\n\ndef pytest_collection_modifyitems(items):\n    del items[0]\n")
    pytester.makepyfile(test_m=module(class_k(TEST_1, "def test_2(self, number):\n    pass\n"), asks=""))
    result = run("--keep-duplicates", f"{KEY}::test_2", "test_m.py")
    assert_passed(result, 2)
    assert set(result.outcomes) == {f"{KEY}::test_1", f"{KEY}::test_2[2]"}


#: Shows the characters of test ids that are not ASCII, which pytest escapes, as the conftests of many projects do.  It sets the
#: attribute that holds the node id as WITH_ANOTHER_NODE_ID_LATER does.
UNESCAPED_IDS = """
def pytest_collection_modifyitems(items):
    for item in items:
        item.name = item.name.encode().decode("unicode_escape")
        nodeid = item.nodeid.encode().decode("unicode_escape")
        if hasattr(item, "_id"):
            item._id = type(item._id).parse(nodeid)
        else:
            item._nodeid = nodeid
"""


@BOTH
def test_test_to_which_a_hook_gives_another_name_is_one_test(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(UNESCAPED_IDS)
    accent = '@pytest.mark.parametrize("word", ["\\u00e9"])\ndef test_b(word):\n    pass\n'
    pytester.makepyfile(test_m=module(functions("test_a"), accent), test_n=functions("test_c"))

    # For these arguments pytest makes two objects of the module, and one test of the group is selected in each.  Only the selected
    # ones get other names and node ids.
    result = run("test_m.py::test_a", "test_n.py", "test_m.py::test_b")
    assert_passed(result, 3)
    assert set(result.outcomes) == {"test_m.py::test_a", "test_n.py::test_c", "test_m.py::test_b[\u00e9]"}


#: Makes two copies of a test or of a class, as to run it with each of two backends.  They have the node id of the one that pytest made.
COPIES = """
import copy

import pytest


def copies(node):
    for backend in "sqlite", "postgres":
        made = copy.copy(node)
        made.name = f"{node.name}[{backend}]"
        yield made
"""

#: Gives the copies in place of what pytest collects from the module.
COPIES_IN_THE_REPORT = COPIES + """

@pytest.hookimpl(wrapper=True)
def pytest_pycollect_makeitem(collector):
    made = yield
    if made and isinstance(collector, pytest.Module):
        nodes = made if isinstance(made, list) else [made]
        assert all(node.obj for node in nodes)  # pytest reads the object by the name
        return [one for node in nodes for one in copies(node)]
    return made
"""

#: Gives the copies in place of the tests at the end of the collection.
COPIES_AT_THE_END = COPIES + """

def pytest_collection_modifyitems(items):
    items[:] = [one for item in items for one in copies(item)]
"""


@BOTH
def test_every_copy_that_a_hook_makes_of_a_test_or_of_a_class_counts(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_a"), class_k(TEST_1, marker="")))

    pytester.makeconftest(COPIES_IN_THE_REPORT)
    tests = ["test_m.py::test_a", "test_m.py::TestK::test_1"]
    assert_error(run("-k", "sqlite"), left_out("test_m.py", tests, "test_m.py"))
    for conftest in COPIES_IN_THE_REPORT, COPIES_AT_THE_END:
        pytester.makeconftest(conftest)
        result = run()
        assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
        assert result.outcomes == dict.fromkeys(tests, "passed, passed")


@BOTH
def test_test_that_a_hook_puts_in_place_of_another_counts_for_one_with_its_node_id(pytester, run):
    pytester.makeini(INI + "markers =\n    out\n    x\n")
    # After the selection by -m, the hook puts a test of its own in place of each, and gives that of test_a another name.
    hook = """
    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(items):
        for index, item in enumerate(items):
            items[index] = Check.from_parent(item.parent, name=item.name)
            items[index].name = item.name.replace("test_a", "another name")
    """
    pytester.makeconftest(module(CHECK, hook, asks=""))
    parametrized = """
    @pytest.mark.parametrize("second", ["z", pytest.param("y-z", marks=pytest.mark.out)])
    @pytest.mark.parametrize("first", ["x-y", pytest.param("x", marks=pytest.mark.x)])
    def test_p(first, second):
        pass
    """
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")), test_n=functions("test_c"), test_p=module(parametrized))

    # No report lists such a test.  For these arguments pytest makes two objects of the module, each with test_a and test_b.
    assert_passed(run("test_m.py::test_a", "test_n.py", "test_m.py::test_b"), 3)
    assert_error(run("test_m.py::test_a"), left_out("test_m.py", ["test_m.py::test_b"], "test_m.py"))
    # Two cases of one function with one node id, x-y with z, and x with y-z, which is left out.
    assert_error(run("test_p.py", "-m", "not (x and out)"), left_out("test_p.py", ["test_p.py::test_p[x-y-z]"], "test_p.py"))
    result = run("test_p.py")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert ", ".join(result.outcomes.values()) == "passed, passed, passed, passed", result.outcomes


@BOTH
def test_test_that_a_hook_puts_in_place_of_one_of_two_with_one_node_id(pytester, run):
    # Two tests of one name, of which the hook leaves the first, and puts one of its own in place of the second.
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "test_1":
            return [Check.from_parent(collector, name=name) for _ in range(2)]


    def pytest_collection_modifyitems(items):
        items[-1] = Check.from_parent(items[-1].parent, name="test_1")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_2", "test_1")), test_n=functions("test_c"))

    # For the three arguments pytest makes two objects of the module, and the tests of the second one are the selected ones.
    for arguments in ("test_m.py",), ("test_m.py::test_2", "test_n.py", "test_m.py::test_1"):
        result = run(*arguments)
        assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
        assert result.outcomes["test_m.py::test_1"] == "passed, passed"


@BOTH
def test_test_that_a_hook_puts_in_place_of_another_counts_for_it_from_another_group_as_well(pytester, run):
    hook = """
    def pytest_collection_modifyitems(items):
        items[-1] = Check.from_parent(items[-1].parent, name=items[-1].name)
        items[-1].add_marker(pytest.mark.wave_group("own"))
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1", "test_2")))

    assert_passed(run(), 2)


@BOTH
def test_module_of_the_tests_that_a_hook_adds_is_checked_where_the_run_does_not_collect_it(pytester, run):
    hook = """
    def pytest_collection_modifyitems(session, items):
        path = session.path / "checks" / "smoke.py"
        module = pytest.Module.from_parent(pytest.Dir.from_parent(session, path=path.parent), path=path)
        items += [pytest.Function.from_parent(module, name=name) for name in NAMES]
    """
    pytester.makeini(INI)
    pytester.makepyfile(test_m=functions("test_m"))
    (pytester.mkdir("checks") / "smoke.py").write_text(module(functions("test_1", "test_2")))

    # pytest collects no file with this name, so no report lists the module or its tests.
    pytester.makeconftest(module(hook.replace("NAMES", '["test_1"]'), asks=""))
    key = "checks/smoke.py"
    for arguments in (), ("test_m.py",):
        assert_error(run(*arguments), left_out(key, [f"{key}::test_2"], key))
    pytester.makeconftest(module(hook.replace("NAMES", '["test_1", "test_2"]'), asks=""))
    assert_passed(run(), 3)


@BOTH
def test_test_that_a_hook_adds_of_a_file_that_the_run_does_not_collect_counts_for_one_with_its_node_id(pytester, run):
    hook = """
    def pytest_collection_modifyitems(items):
        checks = pytest.Module.from_parent(items[0].getparent(pytest.Directory), path=items[0].path.with_name("checks.py"))
        items += [test for test in checks.collect() if test.callspec.params not in LEAVES_OUT]
    """
    parametrized = """
    @pytest.mark.parametrize("second", ["z", "y-z"])
    @pytest.mark.parametrize("first", ["x-y", "x"])
    def test_p(first, second):
        pass
    """
    pytester.makeini(INI)
    pytester.makepyfile(checks=module(parametrized), test_n=functions("test_n"))

    # Two cases have one node id, x-y with z, and x with y-z, which the hook leaves out.
    pytester.makeconftest(module(hook.replace("LEAVES_OUT", '[{"first": "x", "second": "y-z"}]'), asks=""))
    assert_error(run(), left_out("checks.py", ["checks.py::test_p[x-y-z]"], "checks.py"))
    pytester.makeconftest(module(hook.replace("LEAVES_OUT", "[]"), asks=""))
    assert_all_passed(run(), 5)


@BOTH
def test_file_of_a_plugin_that_pyargs_names_is_in_the_directory_of_its_path(pytester, run):
    hook = """
    class SuiteFile(pytest.File):
        def collect(self):
            return [Suite.from_parent(self)]


    def pytest_collect_file(file_path, parent):
        return SuiteFile.from_parent(parent, path=file_path) if file_path.name == "checks.py" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE, hook, asks=""))
    (pytester.mkdir("lib") / "checks.py").touch()

    # The name puts no directory around the file, and the path does: these are two objects of it, with a selected test in each.
    arguments = "-o", "pythonpath=lib", "--pyargs", "checks::Suite::test_1", "lib/checks.py::Suite::test_2"
    assert_passed(run(*arguments), 2)
    key = "lib/checks.py::Suite"
    assert_error(run(*arguments, "--deselect", f"{key}::test_2"), left_out(key, [f"{key}::test_2"], key))


#: Gives tests of the file checks.py in the report of the module that has a function test_n.  pytest collects no file with this name.
GIVES_OF_ANOTHER_FILE = """
import pytest


@pytest.hookimpl(wrapper=True)
def pytest_pycollect_makeitem(collector, name, obj):
    made = yield
    if name != "test_n":
        return made
    module = pytest.Module.from_parent(collector.parent, path=collector.path.with_name("checks.py"))
    TestK = pytest.Class.from_parent(module, name="TestK")
    return [*made, GIVEN]
"""


def of_another_file(*given: str) -> str:
    """The conftest that gives these: "test_1" is a test of the module, "TestK::test_1" one of the class, and "TestK" the class."""
    tests = []
    for one in given:
        around, _, name = one.rpartition("::")
        tests.append(one if one == "TestK" else f'pytest.Function.from_parent({around or "module"}, name="{name}")')
    return GIVES_OF_ANOTHER_FILE.replace("GIVEN", ", ".join(tests))


@BOTH
def test_module_or_class_of_which_a_hook_gives_tests_in_another_file_is_checked_where_no_report_lists_its_file(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_n=functions("test_n"), test_z=functions("test_z"))
    in_class = class_k(TEST_1, method("test_2"))
    others = ", which runs the other tests there as well"
    for source, key, command in (
        (module(functions("test_1", "test_2")), "checks.py", "checks.py"),
        (module(in_class, asks=""), "checks.py::TestK", f"checks.py{others}"),
    ):
        (pytester.path / "checks.py").write_text(source)
        prefix = key.removeprefix("checks.py").removeprefix("::")
        test_1, test_2 = (f"{prefix}::{name}".removeprefix("::") for name in ("test_1", "test_2"))
        # What the hook gives need not be all of it: the module or the class is collected for the check.
        pytester.makeconftest(of_another_file(test_1))
        assert_error(run("test_n.py"), left_out(key, [f"checks.py::{test_2}"], command))
        # Its report lists the tests anew.  They count by their node ids, each for as many as the hook gives.
        pytester.makeconftest(of_another_file(test_1, test_2))
        assert_passed(run("test_n.py"), 3)
        # With another file between them, the two arguments make two objects of test_n.py, and a test is selected in each.
        assert_passed(run("test_n.py::test_1", "test_z.py", "test_n.py::test_2"), 3)
        pytester.makeconftest(of_another_file(test_1, test_2, test_1))
        assert_all_passed(run("test_n.py"), 4)
        leaves_out = "\n\ndef pytest_collection_modifyitems(items):\n    del items[-1]\n"
        pytester.makeconftest(of_another_file(test_1, test_2, test_1) + leaves_out)
        assert_error(run("test_n.py"), left_out(key, [f"checks.py::{test_1}"]))


#: What a hook gives of a module in the report of another directory.
OF_ANOTHER_DIRECTORY = {
    "its tests": "cases.collect()",
    "a collector with them": "[cases]",
    "a collector with the path of the module": "[Cases.from_parent(parent, name='cases', path=checks.path)]",
    "a file with the path of the module": "[CasesFile.from_parent(parent, path=checks.path)]",
}

#: The directory in whose report it is given, the file of the module, and the parent of the module in the hook.
OTHER_DIRECTORIES = {
    "beside": ("sub", "checks.py", "parent.parent"),
    "beside, as the parent": ("sub", "checks.py", "parent"),
    "above": (".", "sub/test_checks.py", "parent"),
}


@BOTH
@pytest.mark.parametrize(
    ("where", "given"),
    [
        (where, given)
        for where in OTHER_DIRECTORIES
        for given in OF_ANOTHER_DIRECTORY
        if "as the parent" not in where or "path of the module" not in given  # these two have the directory as their parent anyway
    ],
)
def test_what_a_hook_gives_of_a_module_in_the_report_of_another_directory_is_not_all_of_it(pytester, run, where, given):
    hook = """
    class Cases(pytest.Collector):
        def collect(self):
            module = self.parent
            if not isinstance(module, pytest.Module):
                module = pytest.Module.from_parent(module, path=self.path)
            names = (self.config.rootpath / DIRECTORY / "smoke.txt").read_text().split()
            return [pytest.Function.from_parent(module, name=name) for name in names]


    class CasesFile(Cases, pytest.File):
        pass


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        if file_path.name != "smoke.txt":
            return collectors
        checks = pytest.Module.from_parent(AROUND, path=parent.config.rootpath / FILE)
        cases = Cases.from_parent(checks, name="cases")
        return GIVEN
    """
    directory, file, around = OTHER_DIRECTORIES[where]
    hook = hook.replace("DIRECTORY", repr(directory)).replace("FILE", repr(file)).replace("AROUND", around)
    pytester.makeini(INI)
    pytester.makeconftest(module(hook.replace("GIVEN", OF_ANOTHER_DIRECTORY[given]), asks=""))
    pytester.mkdir("sub")
    (pytester.path / file).write_text(module(functions("test_1", "test_2")))
    smoke = pytester.path / directory / "smoke.txt"

    # pytest does not collect the file here, neither by the name checks.py nor with the option.
    command = file if directory == "sub" else "., which runs the other tests there as well"
    if given == "a collector with the path of the module":  # it has a node id of its own: any command that runs the file will do
        command = None
    error = left_out(file, [f"{file}::test_2"], command)
    smoke.write_text("test_1")
    assert_error(run("--ignore=sub/test_checks.py"), error)
    smoke.write_text("test_1 test_2")
    assert_passed(run("--ignore=sub/test_checks.py"), 2)


@BOTH
def test_what_a_hook_gives_of_a_class_in_the_report_of_another_class_is_not_all_of_it(pytester, run):
    hook = """
    def pytest_collect_file(file_path, parent):
        if file_path.name == "checks.py":
            return pytest.Class.from_parent(pytest.Module.from_parent(parent, path=file_path), name="TestL")


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name != "test_l":
            return made
        return [*made, pytest.Function.from_parent(pytest.Class.from_parent(collector.parent, name="TestK"), name="test_1")]
    """
    other = class_k(method("test_l"), marker="").replace("class TestK:", "class TestL:", 1)
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(checks=module(other, class_k(TEST_1, method("test_2")), asks=""))

    # The report of the directory has a class in place of the module, so no report says which tests the other class has.
    key, command = "checks.py::TestK", "checks.py, which runs the other tests there as well"
    assert_error(run(), left_out(key, [f"{key}::test_2"], command))


@BOTH
def test_class_in_no_file_is_checked_where_a_hook_gives_its_tests_in_the_reports_of_two_files(pytester, run):
    hook = """
    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name not in ("test_n", "test_o"):
            return made
        return [*made, Suite.from_parent(collector.parent).collect()[name == "test_o"]]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE_IN_NO_FILE, hook, asks=""))
    pytester.makepyfile(test_n=functions("test_n"), test_o=functions("test_o"))

    # No report says which tests the class has, so it is collected for the check.
    assert_passed(run("."), 4)
    assert_error(run("test_n.py"), left_out(".::Suite", [".::Suite::test_2"], "., which runs the other tests there as well"))


@BOTH
def test_what_the_report_of_a_directory_has_in_place_of_a_class_in_no_file_is_all_of_the_class(pytester, run):
    folder = in_a_directory("inner").replace("[Suite.from_parent(self)]", "Suite.from_parent(self).collect()[:2]")
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE_IN_NO_FILE.replace('"test_2")', '"test_2", "test_3")'), folder, asks=""))
    pytester.mkdir("inner")

    # The report of the directory has two of the three in place of the class: these are all that pytest runs of it.
    assert_passed(run("inner"), 2)
    error = left_out("inner::Suite", ["inner::Suite::test_2"], "inner, which runs the other tests there as well")
    assert_error(run("-k", "test_1", "inner"), error)


@BOTH
def test_class_in_no_file_around_a_module_says_which_tests_the_module_has(pytester, run):
    hook = """
    class Files(pytest.Class):
        def collect(self):
            module = pytest.Module.from_parent(self, path=self.path / "checks.py")
            return [pytest.Function.from_parent(module, name=name) for name in ("test_1", "test_2")]

        def _getobj(self):
            return type("Files", (), {})


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        return [Files.from_parent(parent, name="Files")] if file_path.name == "checks.py" else collectors
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_2", "test_3")))

    # The class leaves out test_3 of the module that it makes, and its report has the others: these are all that pytest runs of it.
    assert_passed(run(), 2)
    assert_error(run("-k", "test_1"), "but the run leaves out checks.py::test_2: select the whole group")


@BOTH
def test_files_beside_the_tests_that_a_hook_gives_in_place_of_a_module_are_not_collected_for_the_check(pytester, run):
    hook = """
    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        return collectors[0].collect() if file_path.name == "test_m.py" else collectors
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1", "test_2")), test_fails="raise ValueError")

    assert_passed(run("test_m.py"), 2)
    assert_error(run("test_m.py", "-k", "test_1"), left_out("test_m.py", ["test_m.py::test_2"], "test_m.py"))


#: Gives a file with a str as its path in the report of the directory, or its tests at the end, with the session around it.
STR_AS_THE_PATH_OF_A_FILE = {
    "in the report of the directory": """
        def pytest_collect_file(file_path, parent):
            return suites(parent, file_path) if file_path.name == "all.suite" else None
    """,
    "at the end": """
        def pytest_collection_modifyitems(session, items):
            (suite,) = suites(session, session.path / "all.suite").collect()
            items.extend(suite.collect())
    """,
}


@BOTH
@pytest.mark.parametrize("given", STR_AS_THE_PATH_OF_A_FILE)
def test_error_names_the_directory_of_a_file_that_pytest_does_not_find_since_its_path_is_a_str(pytester, run, given):
    suites = """
    class Suites(pytest.File):
        def collect(self):
            return [Suite.from_parent(self)]


    def suites(parent, path):
        return Suites.from_parent(parent, name=path.name, nodeid=path.name, path=str(path))
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE_IN_NO_FILE, suites, STR_AS_THE_PATH_OF_A_FILE[given], asks=""))
    (pytester.path / "all.suite").touch()

    assert_passed(run(), 2)
    key = "all.suite::Suite"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], "., which runs the other tests there as well"))


@BOTH
def test_test_with_a_path_of_its_own_in_a_class_in_no_file_is_in_no_file(pytester, run):
    suite = SUITE_IN_NO_FILE.replace("name=name)", 'name=name, path=self.getparent(pytest.Directory).path / "a.suite")')
    hook = """
    class SuiteFile(pytest.File):
        def collect(self):
            return [Suite.from_parent(self, nodeid="suite")]


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        if file_path.name != "a.suite":
            return collectors
        return [SuiteFile.from_parent(parent, path=file_path), *Suite.from_parent(parent, nodeid="suite").collect()]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(suite, hook, asks=""))
    (pytester.path / "a.suite").touch()

    # The report of the directory has the tests of a second class of the group in its place, with the path of the file of the first.
    assert_all_passed(run(), 4)
    error = left_out("suite", ["suite::test_1", "suite::test_2"], "., which runs the other tests there as well")
    assert_error(run("-k", "a.suite"), error)


@BOTH
def test_directory_that_a_plugin_collects_as_a_file_is_a_file_for_what_a_hook_gives_of_it_in_another(pytester, run):
    hooks = """
    class Bundle(pytest.File):
        def collect(self):
            return [Suite.from_parent(self)]


    @pytest.hookimpl(tryfirst=True)
    def pytest_collect_directory(path, parent):
        return Bundle.from_parent(parent, path=path) if path.name == "inner" else None


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name != "test_n":
            return made
        (suite,) = Bundle.from_parent(collector.parent, path=collector.path.with_name("inner")).collect()
        return [*made, suite.collect()[0]]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE_IN_NO_FILE, hooks, asks=""))
    pytester.makepyfile(test_n=functions("test_n"))
    pytester.mkdir("inner")

    # The check collects it, which it does with no other directory.
    tests = ["inner::Suite::test_1", "inner::Suite::test_2"]
    assert_error(run("test_n.py"), left_out("inner::Suite", tests, "inner, which runs the other tests there as well"))
    assert_all_passed(run(), 4)


#: Collects checks.py in a pytest.File of its own, with one check in it, as pytest-ruff does each Python file.
LINT = CHECK + """

class Lint(pytest.File):
    def collect(self):
        return [Check.from_parent(self, name="lint")]


def pytest_collect_file(file_path, parent):
    if file_path.name == "checks.py":
        return Lint.from_parent(parent, path=file_path)
"""


#: Gives the doctests of checks.py in place of their collector.
DOCTESTS_THEMSELVES = """
@pytest.hookimpl(wrapper=True)
def pytest_collect_file(file_path, parent):
    collectors = yield
    if file_path.name != "checks.py":
        return collectors
    return [test for collector in collectors for test in collector.collect()]
"""


@BOTH
@pytest.mark.parametrize("beside", ["the doctests", "the doctests themselves", "a check"])
@pytest.mark.parametrize("by", ["module", "class"])
def test_another_collector_of_a_file_does_not_say_which_tests_its_module_has(pytester, run, by, beside):
    around = "" if by == "module" else "TestK::"
    tests = [f"{around}{name}" for name in ("test_1", "test_2")]
    source = module(functions(*tests)) if by == "module" else module(class_k(TEST_1, method("test_2")), asks="")
    key, command = "checks.py", "checks.py"
    if by == "class":
        key, command = "checks.py::TestK", "checks.py, which runs the other tests there as well"
    error = left_out(key, [f"checks.py::{tests[1]}"], command)
    options, lint = (["--doctest-modules"], "") if beside != "a check" else ([], module(LINT, asks=""))
    if beside == "the doctests themselves":
        lint = module(DOCTESTS_THEMSELVES, asks="")
    pytester.makeini(INI)
    pytester.makepyfile(checks='"""The checks.\n\n>>> 1 + 1\n2\n"""\n\n' + source)

    # pytest collects no module of checks.py for its name, but the other collector, which has the node id of the module and a test
    # of its own, or that test in its place.  It comes before the test that a hook gives, or after it.
    for name in "test_n.py", "a_test.py":
        (pytester.path / name).write_text(functions("test_n"))
        pytester.makeconftest(of_another_file(tests[0]) + lint)
        assert_error(run(*options), error)
        pytester.makeconftest(of_another_file(*tests) + lint)
        assert_passed(run(*options), 4)
        (pytester.path / name).unlink()


#: Collects test_m.py with a module class of its own, which has the tests of the module that pytest makes, also those of a class, but
#: for test_3.
WRAPS_THE_MODULE = """
class Quick(pytest.Module):
    def tests(self):
        made = pytest.Module.from_parent(self.parent, path=self.path).collect()
        tests = [test for one in made for test in (one.collect() if isinstance(one, pytest.Class) else [one])]
        return [test for test in tests if test.name != "test_3"]

    def collect(self):
        return COLLECTED


class Section(pytest.Collector):
    def of(self, made):
        self.made = made
        return self

    def collect(self):
        return self.made


def pytest_pycollect_makemodule(module_path, parent):
    return Quick.from_parent(parent, path=module_path) if module_path.name == "test_m.py" else None
"""


#: What the report of the module class lists: the tests, or a collector in whose report they are, or in that of one there.
COLLECTED = {
    "itself": "self.tests()",
    "in a collector": '[Section.from_parent(self, name="tests").of(self.tests())]',
    "in a collector in one, each with the directory as its parent": """[
            Section.from_parent(self.parent, name="outer").of([Section.from_parent(self.parent, name="inner").of(self.tests())])
        ]""",
}


@BOTH
@pytest.mark.parametrize("by", ["module", "class"])
@pytest.mark.parametrize("collected", list(COLLECTED))
def test_module_class_of_a_project_that_wraps_the_module_of_pytest_says_which_tests_it_has(pytester, run, by, collected):
    source = module(functions("test_1", "test_2", "test_3"))
    key, command = "test_m.py", "test_m.py"
    if by == "class":
        source = module(class_k(TEST_1, method("test_2"), method("test_3")), asks="")
        key, command = KEY, "test_m.py, which runs the other tests there as well"
    pytester.makeini(INI)
    pytester.makeconftest(module(WRAPS_THE_MODULE.replace("COLLECTED", COLLECTED[collected]), asks=""))
    pytester.makepyfile(test_m=source)

    # No report lists the module that pytest makes, nor the class in it, but what the other one lists is all that pytest runs of them.
    assert_passed(run(), 2)
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], command))


#: What stands in place of the module that pytest makes of a file, which the session has collected.
OF_THE_MODULE = {
    "a module": "[Quick.from_parent(parent, path=file_path)]",
    "a module with its own tests": "[QuickOwn.from_parent(parent, path=file_path)]",
    "a module with other objects of the tests": "[QuickAnew.from_parent(parent, path=file_path)]",
    "a module that has them collected twice": "[QuickTwice.from_parent(parent, path=file_path)]",
    "a module that has them collected when its report is read": "[QuickLate.from_parent(parent, path=file_path)]",
    "a module around one with all of them": "[QuickOuter.from_parent(parent, path=file_path)]",
    "a file": "[QuickFile.from_parent(parent, path=file_path)]",
    "a collector": "[QuickCollector.from_parent(parent, name=file_path.name, path=file_path)]",
    "its tests": "tests(*collectors)",
}


@BOTH
@pytest.mark.parametrize("by", ["module", "class"])
@pytest.mark.parametrize("given", list(OF_THE_MODULE))
def test_what_stands_in_place_of_a_module_that_the_session_collected_says_which_tests_it_has(pytester, run, given, by):
    hook = """
    def tests(node):
        return [test for test in node.session.genitems(node) if test.name != "test_3"]


    class Collects:
        def collect(self):
            return tests(pytest.Module.from_parent(self.parent, path=self.path))


    class Quick(Collects, pytest.Module):
        pass


    class QuickOwn(pytest.Module):
        def collect(self):
            return [test for one in super().collect() for test in tests(one)]


    class QuickAnew(Quick):
        def collect(self):
            return [pytest.Function.from_parent(test.parent, name=test.name) for test in super().collect()]


    class QuickTwice(Quick):
        def collect(self):
            return super().collect() and super().collect()


    class QuickLate(Quick):
        def collect(self):
            yield from super().collect()


    @pytest.hookimpl(tryfirst=True)
    def pytest_make_collect_report(collector):
        if isinstance(collector, QuickLate):
            collector.config.rootpath.joinpath("late").touch()
            return pytest.CollectReport(collector.nodeid, "passed", None, collector.collect())


    class All(pytest.Module):
        def collect(self):
            return [*self.session.genitems(pytest.Module.from_parent(self.parent, path=self.path))]


    class QuickOuter(pytest.Module):
        def collect(self):
            return tests(All.from_parent(self.parent, path=self.path))


    class QuickFile(Collects, pytest.File):
        pass


    class QuickCollector(Collects, pytest.Collector):
        pass


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        return GIVEN if file_path.name == "test_m.py" else collectors
    """
    source = module(functions("test_1", "test_2", "test_3"))
    key, command = "test_m.py", "test_m.py"
    if by == "class":
        source = module(class_k(TEST_1, method("test_2"), method("test_3")), asks="")
        key, command = KEY, "test_m.py, which runs the other tests there as well"
    pytester.makeini(INI)
    pytester.makeconftest(module(hook.replace("GIVEN", OF_THE_MODULE[given]), asks=""))
    pytester.makepyfile(test_m=source)

    # The module, or the class, has a report of its own, with test_3 in it.  What stands in the reports by which pytest comes to the
    # tests is what counts.
    assert_passed(run(), 2)
    assert (pytester.path / "late").exists() == ("QuickLate" in OF_THE_MODULE[given])
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], command))


@BOTH
def test_class_that_a_hook_has_the_session_collect_in_a_class_has_the_tests_that_the_hook_gives(pytester, run):
    hook = """
    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        return [test for test in collector.session.genitems(made) if test.name != "test_2"] if name == "TestInner" else made
    """
    inner = class_k(TEST_1, method("test_2"), method("test_3")).replace("TestK", "TestInner")
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(inner, marker=""), asks=""))

    # The inner class has a report of its own, with test_2 in it, which the session makes while the outer one is being collected.
    assert_passed(run(), 2)
    key = f"{KEY}::TestInner"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_3"]))


@BOTH
def test_module_that_a_hook_has_the_session_collect_at_the_end_does_not_count_where_no_test_of_it_is_in_the_run(pytester, run):
    hook = """
    class Quick(pytest.Module):
        pass


    def pytest_pycollect_makemodule(module_path, parent):
        return Quick.from_parent(parent, path=module_path)


    def pytest_collection_modifyitems(session, items):
        module = pytest.Module.from_parent(session, path=session.config.rootpath / "test_m.py")
        assert len([*session.genitems(module)]) == 2
        assert [type(item.parent).__name__ for item in items] == ["Quick", "Quick"]
        (session.config.rootpath / "looked").touch()
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1", "test_2")))

    # The hook only looks at the module that pytest makes, whose tests are not those of the run.
    assert_passed(run(), 2)
    assert (pytester.path / "looked").exists()


@BOTH
def test_object_that_a_plugin_gives_in_place_of_a_test_that_it_leaves_out_counts_for_nothing(pytester, run):
    # Stands in for pytest-testmon, which gives one such object for each test that it leaves out.
    hook = """
    class LeftOut:
        def __init__(self, config):
            self.config = config


    def pytest_collection_modifyitems(session, config, items):
        items.extend(session.genitems(pytest.Module.from_parent(session, path=config.rootpath / "checks.py")))
        config.hook.pytest_deselected(items=[LeftOut(config)])
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_n=functions("test_n"), checks=module(functions("test_1", "test_2")))

    # The hook has the session collect a module, so it is asked whether pytest came to a test in it.
    assert_passed(run(), 3)
    error = left_out("checks.py", ["checks.py::test_2"], "checks.py")
    assert_error(run("--deselect", "checks.py::test_2"), error)


@BOTH
def test_module_beside_a_collector_with_tests_that_the_session_collected_of_another_object_of_it_has_its_own(pytester, run):
    hook = """
    class Quick(pytest.Collector):
        def collect(self):
            module = pytest.Module.from_parent(self.parent, path=self.path)
            tests = [test for test in self.session.genitems(module) if test.name != "test_3"]
            for test in tests:
                test.add_marker("quick")
            return tests


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        return collectors and [Quick.from_parent(parent, name="quick", path=file_path), *collectors]
    """
    pytester.makeini(f"{INI}markers = quick")
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1", "test_2", "test_3")))

    # Both objects of the module have one place.  The one that the directory lists has test_3.
    assert_all_passed(run(), 5)
    assert_error(run("--deselect", "test_m.py::test_3"), left_out("test_m.py", ["test_m.py::test_3"], "test_m.py"))
    # No selected test comes by that one here.
    tests = [f"test_m.py::test_{number}" for number in (3, 1, 2)]  # the first report is that of the other one
    assert_error(run("-m", "quick"), left_out("test_m.py", tests, "test_m.py"))


@BOTH
@pytest.mark.parametrize("by", ["module", "class", "class, its tests in its place"])
def test_tests_of_a_module_that_the_session_collected_for_another_directory_are_a_part_of_it(pytester, run, by):
    hook = """
    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name):
        made = yield
        return made.collect() if name == "TestK" and IN_ITS_PLACE else made


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        if file_path.name != "smoke.txt":
            return collectors
        checks = pytest.Module.from_parent(parent, path=parent.config.rootpath / "all" / "test_checks.py")
        return [test for test in parent.session.genitems(checks) if test.name == "test_1"]
    """
    key = command = "all/test_checks.py"
    source = module(functions("test_1", "test_2"))
    if by != "module":
        source = module(class_k(TEST_1, method("test_2")), asks="")
        key, command = f"{key}::TestK", f"{command}, which runs the other tests there as well"
    pytester.makeini(INI)
    pytester.makeconftest('pytest_plugins = ["hooks"]\n')  # those of a conftest take no part in a directory that is not collected
    pytester.makepyfile(hooks=module(hook.replace("IN_ITS_PLACE", str("place" in by)), asks=""))
    (pytester.mkdir("all") / "test_checks.py").write_text(source)
    (pytester.mkdir("smoke") / "smoke.txt").touch()

    # The session has collected the module for the hook as well, and that report has the test_2 that the hook leaves out.
    assert_all_passed(run(), 3)
    assert_error(run("smoke"), left_out(key, [f"{key}::test_2"], command))


@BOTH
def test_directory_that_the_session_collected_for_a_file_with_other_objects_of_its_tests_does_not_count(pytester, run):
    hook = """
    class Suite(pytest.File):
        def collect(self):
            tests = [*self.session.genitems(pytest.Dir.from_parent(self.parent, path=self.path.parent / "cases"))]
            module = pytest.Module.from_parent(self.parent, path=tests[0].path)
            return [pytest.Function.from_parent(module, name=test.name) for test in tests]


    def pytest_ignore_collect(collection_path):
        return True if collection_path.name == "cases" else None


    def pytest_collect_file(file_path, parent):
        return Suite.from_parent(parent, path=file_path) if file_path.suffix == ".txt" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_n=functions("test_n"))
    (pytester.mkdir("cases") / "test_m.py").write_text(module(functions("test_1", "test_2")))
    (pytester.path / "suite.txt").touch()

    # The report of the file has other objects of the tests that the session collected in the directory.
    assert_all_passed(run(), 3)
    result = run("-k", "not test_2")
    assert_error(result, "but the run leaves out cases/test_m.py::test_2: select the whole group")


#: Two module classes of a project, each with a part of the tests of a file, and a hook that adds at the end the tests that it keeps.
QUICK_AND_SLOW = """
import pytest

KEPT = []


class Quick(pytest.Module):
    def collect(self):
        return [one for one in super().collect() if isinstance(one, pytest.Function)]


class Slow(pytest.Module):
    def collect(self):
        return [one for one in super().collect() if isinstance(one, pytest.Class)]


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    items.extend(KEPT)
"""

#: Keeps the tests of the slow one, which the session collects for it when pytest makes the module.
KEEPS_A_MODULE = """

def pytest_pycollect_makemodule(module_path, parent):
    KEPT.extend(parent.session.genitems(Slow.from_parent(parent, path=module_path)))
    parent.config.rootpath.joinpath("kept").touch()
    return Quick.from_parent(parent, path=module_path)
"""

#: Keeps the tests of both, with their directory, which the session collects for the report of a file beside it.
KEEPS_A_DIRECTORY = """

class Suite(pytest.File):
    def collect(self):
        KEPT.extend(self.session.genitems(pytest.Dir.from_parent(self.parent, path=self.path.with_name("cases"))))
        self.config.rootpath.joinpath("kept").touch()
        return []


def pytest_ignore_collect(collection_path):
    return True if collection_path.name == "cases" else None


@pytest.hookimpl(wrapper=True)
def pytest_collect_file(file_path, parent):
    collectors = yield
    if file_path.name == "suite.txt":
        return [Suite.from_parent(parent, path=file_path)]
    return [cls.from_parent(parent, path=file_path) for cls in (Quick, Slow)] if collectors else collectors
"""


@BOTH
@pytest.mark.parametrize("keeps", [KEEPS_A_MODULE, KEEPS_A_DIRECTORY], ids=["a module", "a directory"])
def test_what_the_session_collected_for_a_hook_that_adds_the_tests_at_the_end_counts_where_they_are_left_out(pytester, run, keeps):
    pytester.makeini(INI + "markers =\n    slow\n    other\n")
    pytester.makeconftest(f"{QUICK_AND_SLOW}{keeps}")
    (pytester.mkdir("cases") / "test_m.py").write_text(module(functions("test_1"), class_k(method("test_2"), marker="@pytest.mark.slow\n")))
    other = "import pytest\n\n\n@pytest.mark.other\ndef test_3():\n    pass\n\n\n"
    other += "@pytest.mark.other\nclass TestL:\n    def test_4(self):\n        pass\n"
    (pytester.path / "cases" / "test_n.py").write_text(other)
    pytester.path.joinpath("suite.txt").touch()

    # The slow test is in a class in a module, for which only its own test speaks, or that is in a directory with the others.
    assert_all_passed(run(), 4)
    assert (pytester.path / "kept").exists()
    error = "but the run leaves out cases/test_m.py::TestK::test_2: select the whole group"
    assert_error(run("-k", "test_1"), error)
    # pytest tells of the tests that -k leaves out and of those that -m does one after the other.
    assert_error(run("-k", "not test_2", "-m", "not other"), error)
    assert_error(run("-k", "not test_3 and not test_4", "-m", "not slow"), error)


#: Has the session collect the doctests of a file for a hook that adds them at the end, after all other tests.
DOCTESTS_LAST = """
import pytest

KEPT = []


@pytest.hookimpl(wrapper=True)
def pytest_collect_file(file_path, parent):
    collectors = yield
    doctests = [one for one in collectors if type(one).__name__ == "DoctestModule"]
    if doctests:
        parent.config.rootpath.joinpath("kept").touch()
    KEPT.extend(test for one in doctests for test in parent.session.genitems(one))
    return [one for one in collectors if one not in doctests]


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    items.extend(KEPT)
"""


@BOTH
def test_doctests_that_a_hook_adds_at_the_end_count_where_an_option_leaves_them_out(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DOCTESTS_LAST)
    double = 'def double(number):\n    """\n    >>> double(2)\n    4\n    """\n    return 2 * number\n'
    pytester.makepyfile(test_m=module(double, functions("test_1")))

    # A doctest is a test, and no pytest.Function.
    assert_all_passed(run("--doctest-modules"), 2)
    assert (pytester.path / "kept").exists()
    assert_error(run("--doctest-modules", "-k", "test_1"), left_out("test_m.py", ["test_m.py::test_m.double"], "test_m.py"))


@BOTH
@pytest.mark.parametrize("gives", ["[quick]", "self.session.genitems(quick)"], ids=["a module class", "its tests"])
@pytest.mark.parametrize("by", ["module", "class"])
def test_module_counts_where_a_file_beside_it_that_gives_a_part_of_its_tests_had_the_session_collect_it(pytester, run, by, gives):
    hook = f"""
    class Quick(pytest.Module):
        def collect(self):
            tests = [test for one in super().collect() for test in (one.collect() if isinstance(one, pytest.Class) else [one])]
            return [test for test in tests if test.name == "test_1"]


    class Smoke(pytest.File):
        def collect(self):
            path = self.path.with_name("test_m.py")
            assert len([*self.session.genitems(pytest.Module.from_parent(self.parent, path=path))]) == 2
            quick = Quick.from_parent(self.parent, path=path)
            return {gives}


    def pytest_collect_file(file_path, parent):
        return Smoke.from_parent(parent, path=file_path) if file_path.name == "smoke.txt" else None
    """
    source = module(functions("test_1", "test_2"))
    key, command = "test_m.py", "test_m.py"
    if by == "class":
        source = module(class_k(TEST_1, method("test_2")), asks="")
        key, command = KEY, "test_m.py, which runs the other tests there as well"
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=source)
    pytester.path.joinpath("smoke.txt").touch()

    # pytest has not come to the module here, but the report of the directory lists it.
    assert_all_passed(run(), 3)
    tests = [f"{key}::test_{number}" for number in (1, 2)]  # those of the module that pytest makes, not of the other one
    assert_error(run("smoke.txt"), left_out(key, tests, command))


#: A collector for each test function, whose tests have the module as their parent, as those of schemathesis; and the tests of a
#: class in place of the class, which the session has collected.
CASES = """
class Cases(pytest.Collector):
    def collect(self):
        test = self.name.removeprefix("cases of ")
        function = getattr(self.parent.obj, test)
        return [pytest.Function.from_parent(self.parent, name=f"{test}_{case}", callobj=function) for case in "ab"]


@pytest.hookimpl(wrapper=True)
def pytest_pycollect_makeitem(collector, name, obj):
    made = yield
    if name == "TestK":
        return [*collector.session.genitems(made)]
    return Cases.from_parent(collector, name=f"cases of {name}") if name in ("test_1", "test_2") else made


def pytest_collection_modifyitems(session, items):
    if session.config.getini("minversion") == "1":
        checks = pytest.Module.from_parent(items[0].getparent(pytest.Directory), path=session.config.rootpath / "lib" / "checks.py")
        items += session.genitems(checks)
"""


@BOTH
@pytest.mark.parametrize(
    "arguments",
    [("-o", "pythonpath=lib", "--pyargs", "checks", "lib/test_n.py"), ("-o", "minversion=1", "lib/test_n.py")],
    ids=["named by --pyargs", "added at the end"],
)
def test_module_that_no_report_lists_has_the_tests_in_the_reports_of_its_collectors(pytester, run, arguments):
    pytester.makeini(INI)
    pytester.makeconftest(module(CASES, asks=""))
    methods = "class TestK:\n    def test_3(self):\n        pass\n"
    lib = pytester.mkdir("lib")
    (lib / "checks.py").write_text(module(functions("test_1", "test_2"), methods))
    (lib / "test_n.py").write_text(functions("test_n"))

    # Under the name of a module in no package, no directory is around it.  The hooks of the conftest take part in it only where a
    # path in its directory is named as well.
    assert_passed(run(*arguments), 6)
    key = "lib/checks.py"
    assert_error(run(*arguments, "-k", "not test_3"), left_out(key, [f"{key}::TestK::test_3"], key))
    assert_error(run(*arguments, "-k", "not test_2"), left_out(key, [f"{key}::test_2_a", f"{key}::test_2_b"], key))


@BOTH
def test_class_of_a_module_that_no_report_lists_has_all_of_its_tests_where_a_collector_beside_it_is_named(pytester, run):
    hook = """
    class Fast(pytest.Collector):
        def collect(self):
            return [pytest.Function.from_parent(self.cls, name="test_1")]


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name != "TestK":
            return made
        fast = Fast.from_parent(collector, name="fast")
        fast.cls = made
        return [made, fast]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    lib = pytester.mkdir("lib")
    (lib / "checks.py").write_text(module(class_k(TEST_1, method("test_2")), asks=""))
    (lib / "test_n.py").write_text(functions("test_n"))
    # The hooks of the conftest take part in the module only where a path in its directory is named as well.
    arguments = "-o", "pythonpath=lib", "--pyargs", "lib/test_n.py"

    key = "lib/checks.py::TestK"
    assert_all_passed(run(*arguments, "checks"), 4)
    assert_error(run(*arguments, "checks::fast"), f"but the run leaves out {key}::test_1, {key}::test_2: select the whole group")


def test_module_that_no_report_lists_counts_where_an_earlier_collection_of_the_session_had_another(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(MODULE_THEN_ARGUMENTS.replace("test_m.py", "other"))
    lib = pytester.mkdir("lib")
    (lib / "other.py").write_text(functions("test_other"))
    (lib / "checks.py").write_text(module(functions("test_1", "test_2")))
    arguments = "-o", "pythonpath=lib", "--pyargs", "checks"

    # Sequentially: a worker that ends a collection more than once sends its test list again (open item 26).
    assert_passed(run(*arguments), 2)
    assert_error(run(*arguments, "-k", "test_other or test_1"), left_out("lib/checks.py", ["lib/checks.py::test_2"], "lib/checks.py"))
    assert (pytester.path / "again").exists()


@BOTH
@pytest.mark.parametrize("collected", ["itself", "in a collector"])
def test_collector_that_a_hook_gives_in_place_of_a_class_says_which_tests_the_class_has(pytester, run, collected):
    hook = f"""
    class Quick(pytest.Collector):
        def tests(self):
            return [test for test in pytest.Class.from_parent(self.parent, name=self.name).collect() if test.name != "test_3"]

        def collect(self):
            return {COLLECTED[collected]}


    class Section(pytest.Collector):
        def of(self, made):
            self.made = made
            return self

        def collect(self):
            return self.made


    def pytest_pycollect_makeitem(collector, name, obj):
        return Quick.from_parent(collector, name=name) if name == "TestK" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2"), method("test_3")), asks=""))

    # No report lists the class that pytest makes, but what the other collector lists is all that pytest runs of it.
    command = "test_m.py, which runs the other tests there as well"
    assert_passed(run(), 2)
    assert_error(run("-k", "test_1"), left_out(KEY, [f"{KEY}::test_2"], command))


#: The collector that a hook gives in place of a module: its base, its arguments, and where its report has the tests (COLLECTED).
IN_PLACE_OF_A_MODULE = {
    "no file": ("pytest.Collector", "parent, name=file_path.name, path=file_path", "itself"),
    "no file, in a collector": ("pytest.Collector", "parent, name=file_path.name, path=file_path", "in a collector"),
    "no file, in one in one": (
        "pytest.Collector",
        "parent, name=file_path.name, path=file_path",
        "in a collector in one, each with the directory as its parent",
    ),
    "with the session as its parent": ("pytest.Collector", 'parent.session, name="quick", path=file_path', "itself"),
    "a file with a node id of its own": ("pytest.File", 'parent, path=file_path, nodeid="quick"', "itself"),
    "a module with a node id of its own": ("pytest.Module", 'parent, path=file_path, nodeid="quick"', "itself"),
}


@BOTH
@pytest.mark.parametrize(("place", "by"), [*((place, "module") for place in IN_PLACE_OF_A_MODULE), ("no file", "class")])
def test_collector_in_place_of_a_module_says_which_tests_the_module_has(pytester, run, place, by):
    base, arguments, collected = IN_PLACE_OF_A_MODULE[place]
    hook = f"""
    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        return [Quick.from_parent({arguments})] if file_path.name == "test_m.py" else collectors
    """
    quick = WRAPS_THE_MODULE.replace("Quick(pytest.Module)", f"Quick({base})").partition("def pytest_pycollect_makemodule")[0]
    source = module(functions("test_1", "test_2", "test_3"))
    key, command = "test_m.py", "test_m.py"
    if by == "class":
        source = module(class_k(TEST_1, method("test_2"), method("test_3")), asks="")
        key, command = KEY, "test_m.py, which runs the other tests there as well"
    pytester.makeini(INI)
    pytester.makeconftest(module(quick.replace("COLLECTED", COLLECTED[collected]), hook, asks=""))
    pytester.makepyfile(test_m=source)

    # The collector has not the node id of the module, which is in the directory as well, but it is the collector of the file.
    assert_passed(run(), 2)
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], command))
    assert_passed(run("test_m.py"), 2)


#: A hook that gives a collector in place of a module, with a str as its path, which pytest takes as well.
STR_AS_THE_PATH = {
    "of the module": """
        @pytest.hookimpl(wrapper=True)
        def pytest_collect_file(file_path, parent):
            made = yield
            return [Quick.from_parent(parent, name="quick", path=str(file_path))] if file_path.name == "test_m.py" else made
    """,
    "of its directory": """
        def pytest_collect_directory(path, parent):
            return Quick.from_parent(parent, name="quick", path=str(path)) if path.name == "inner" else None
    """,
    "of both": """
        class Folder(pytest.Collector):
            def collect(self):
                return [Quick.from_parent(self, name="quick", path=f"{self.path}/test_m.py")]


        def pytest_collect_directory(path, parent):
            return Folder.from_parent(parent, name="inner", path=str(path)) if path.name == "inner" else None
    """,
}


@BOTH
@pytest.mark.parametrize("path", STR_AS_THE_PATH)
def test_collector_in_place_of_a_module_with_a_str_as_its_path_says_which_tests_the_module_has(pytester, run, path):
    quick = """
    class Quick(pytest.Collector):
        def collect(self):
            made = pytest.Module.from_parent(self.parent, path=self.config.rootpath / "inner" / "test_m.py")
            return [test for test in made.collect() if test.name != "test_3"]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(quick, STR_AS_THE_PATH[path], asks=""))
    (pytester.mkdir("inner") / "test_m.py").write_text(module(functions("test_1", "test_2", "test_3")))

    assert_passed(run(), 2)
    assert_error(run("-k", "test_1"), "but the run leaves out inner/test_m.py::test_2: select the whole group")


@BOTH
def test_collector_in_place_of_a_file_of_a_plugin_says_which_tests_the_module_in_it_has(pytester, run):
    hook = """
    class Suites(pytest.File):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.path.with_name("checks.py"))]


    class Section(pytest.Collector):
        def collect(self):
            (made,) = Suites.from_parent(self.parent, path=self.path).collect()
            return [test for test in made.collect() if test.name != "test_3"]


    def pytest_collect_file(file_path, parent):
        return Section.from_parent(parent, name="section", path=file_path) if file_path.suffix == ".suite" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_2", "test_3")))
    (pytester.path / "all.suite").touch()

    # The file of the module is all.suite, whose path the collector has, and not checks.py.
    assert_passed(run(), 2)


@BOTH
def test_collector_in_place_of_a_module_that_a_plugin_writes_elsewhere_says_which_tests_the_module_has(pytester, run):
    hook = """
    class Notebook(pytest.File):
        def collect(self):
            path = self.config.rootpath / "build" / "notebook.py"
            made = pytest.Module.from_parent(self.parent, path=path, nodeid=self.nodeid)
            return [test for test in made.collect() if test.name != "test_3"]


    def pytest_collect_file(file_path, parent):
        return Notebook.from_parent(parent, path=file_path) if file_path.suffix == ".notebook" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    (pytester.mkdir("build") / "notebook.py").write_text(module(functions("test_1", "test_2", "test_3")))
    (pytester.path / "a.notebook").touch()

    # The module has the node id of the notebook, and a path of its own in another directory.
    assert_passed(run(), 2)
    assert_error(run("-k", "test_1"), "group 'a.notebook' of wave 'main' allows", "but the run leaves out a.notebook::test_2: ")


@BOTH
def test_collector_in_place_of_a_file_does_not_say_which_tests_a_file_of_its_name_in_another_directory_has(pytester, run):
    hook = """
    class Section(pytest.Collector):
        def collect(self):
            above = pytest.Module.from_parent(self.session, path=self.config.rootpath / "checks.py")
            return [*pytest.Module.from_parent(self.parent, path=self.path).collect(), pytest.Function.from_parent(above, name="test_1")]


    def pytest_collect_file(file_path, parent):
        if file_path.name == "checks.py" and file_path.parent.name == "sub":
            return Section.from_parent(parent, name="section", path=file_path)
    """
    pytester.makeini(f"{INI}addopts = --import-mode=importlib\n")
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_2")))
    (pytester.mkdir("sub") / "checks.py").write_text(functions("test_3"))

    assert_error(run(), left_out("checks.py", ["checks.py::test_2"], "checks.py"))


@BOTH
def test_error_names_the_file_around_a_module_that_the_module_class_of_a_project_wraps(pytester, run):
    hook = """
    class Suite(pytest.File):
        def collect(self):
            return [self.ihook.pytest_pycollect_makemodule(module_path=self.path.with_name("test_m.py"), parent=self)]


    def pytest_collect_file(file_path, parent):
        return Suite.from_parent(parent, path=file_path) if file_path.suffix == ".suite" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(WRAPS_THE_MODULE.replace("COLLECTED", "self.tests()"), hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1", "test_2", "test_3")))
    (pytester.path / "all.suite").touch()

    # No report lists the module around the tests, but that of all.suite lists the one with its node id, by whose name pytest finds them.
    command = "all.suite::test_m.py"
    assert_error(run("all.suite", "-k", "test_1"), left_out("test_m.py", ["test_m.py::test_2"], command))
    assert_passed(run(command), 2)


@BOTH
def test_module_class_of_a_project_that_wraps_the_module_of_pytest_says_so_where_a_hook_gives_a_test_in_another_file(pytester, run):
    gives = of_another_file("test_1").replace("checks.py", "test_m.py")
    pytester.makeini(INI)
    pytester.makeconftest(gives + module(WRAPS_THE_MODULE.replace("COLLECTED", "self.tests()"), asks=""))
    pytester.makepyfile(test_m=module(functions("test_1", "test_2", "test_3")), test_n=functions("test_n"))

    assert_all_passed(run(), 4)
    assert_error(run("test_n.py"), "group 'test_m.py' of wave 'main' allows", "leaves out test_m.py::test_1, test_m.py::test_2: ")


@BOTH
@pytest.mark.parametrize("around", ["module", "TestK"])
def test_collector_that_a_hook_gives_in_another_file_does_not_say_which_tests_the_module_or_class_around_it_has(pytester, run, around):
    # The tests that its report lists have the module or the class as their parent, as those of schemathesis.
    cases = """
    class Cases(pytest.Collector):
        def collect(self):
            return [pytest.Function.from_parent(self.parent, name=name) for name in NAMES]
    """
    source = module(functions("test_1", "test_2")) if around == "module" else module(class_k(TEST_1, method("test_2")), asks="")
    pytester.makeini(INI)
    pytester.makepyfile(checks=source, test_n=functions("test_n"))
    gives = GIVES_OF_ANOTHER_FILE.replace("GIVEN", f"Cases.from_parent({around}, name='cases')") + module(cases, asks="")
    pytester.makeconftest(gives.replace("NAMES", "['test_1']"))
    key, command = "checks.py", "checks.py"
    if around == "TestK":
        key, command = "checks.py::TestK", "checks.py, which runs the other tests there as well"
    assert_error(run(), left_out(key, [f"{key}::test_2"], command))
    pytester.makeconftest(gives.replace("NAMES", "['test_1', 'test_2']"))
    assert_passed(run(), 3)


@BOTH
@pytest.mark.parametrize(
    ("collector", "by"),
    [
        ('Smoke.from_parent(module.parent, name="smoke", path=path)', "module"),
        ('Smoke.from_parent(module.parent, name="smoke", path=path, nodeid="checks.py")', "module"),
        ("SmokeFile.from_parent(module.parent, path=path)", "module"),
        ("SmokeFile.from_parent(module.parent, path=path)", "class"),
    ],
    ids=["with its path", "with its node id", "a file", "a file, by class"],
)
@pytest.mark.parametrize("given", ["in the report of another file", "at the end"])
def test_collector_of_a_file_that_the_directory_does_not_list_does_not_say_which_tests_the_module_has(pytester, run, given, collector, by):
    hook = """
    class Smoke(pytest.Collector):
        def collect(self):
            made = pytest.Module.from_parent(self.parent, path=self.path).collect()
            tests = made[0].collect() if isinstance(made[0], pytest.Class) else made
            return [test for test in tests if test.name in (self.config.rootpath / "smoke.txt").read_text().split()]


    class SmokeFile(Smoke, pytest.File):
        pass


    def smoke(module):
        path = module.path.with_name("checks.py")
        return COLLECTOR
    """
    hooks = {
        "in the report of another file": """
        @pytest.hookimpl(wrapper=True)
        def pytest_pycollect_makeitem(collector, name, obj):
            made = yield
            return [*made, smoke(collector)] if name == "test_n" else made
        """,
        "at the end": """
        def pytest_collection_modifyitems(session, items):
            items += session.genitems(smoke(items[0].parent))
        """,
    }
    source, key, command = module(functions("test_1", "test_2")), "checks.py", "checks.py"
    if by == "class":
        source = module(class_k(TEST_1, method("test_2")), asks="")
        key, command = "checks.py::TestK", "checks.py, which runs the other tests there as well"
    pytester.makeini(INI)
    pytester.makeconftest(module(hook.replace("COLLECTOR", collector), hooks[given], asks=""))
    pytester.makepyfile(checks=source, test_n=functions("test_n"))

    # The collector has the directory as its parent, and is not in the report of the directory.
    (pytester.path / "smoke.txt").write_text("test_1")
    assert_error(run(), left_out(key, [f"{key}::test_2"], command))
    (pytester.path / "smoke.txt").write_text("test_1 test_2")
    assert_passed(run(), 3)


@BOTH
@pytest.mark.parametrize("listed", ["tests", '[Section.from_parent(self, name="inner")]'], ids=["itself", "in a collector"])
def test_collector_with_the_node_id_of_a_class_that_a_hook_gives_in_another_file_does_not_say_which_tests_it_has(pytester, run, listed):
    section = """
    class Section(pytest.Collector):
        def collect(self):
            cls = pytest.Class.from_parent(self.getparent(pytest.Module), name="TestK")
            tests = [pytest.Function.from_parent(cls, name=name) for name in NAMES]
            return LISTED if self.name == "TestK" else tests
    """
    pytester.makeini(INI)
    gives = GIVES_OF_ANOTHER_FILE.replace("GIVEN", 'Section.from_parent(module, name="TestK")')
    gives += module(section.replace("LISTED", listed), asks="")
    pytester.makepyfile(checks=module(class_k(TEST_1, method("test_2")), asks=""), test_n=functions("test_n"))

    pytester.makeconftest(gives.replace("NAMES", '["test_1"]'))
    key, command = "checks.py::TestK", "checks.py, which runs the other tests there as well"
    assert_error(run(), left_out(key, [f"{key}::test_2"], command))
    pytester.makeconftest(gives.replace("NAMES", '["test_1", "test_2"]'))
    assert_passed(run(), 3)


#: Sorts the tests of test_m.py into two sections, as a project does that shows the slow ones apart: test_2 is slow.
SORTS = """
class Section(pytest.Collector):
    def of(self, made):
        self.made = made
        return self

    def collect(self):
        return self.made


class SectionFile(Section, pytest.File):
    @classmethod
    def of_file(cls, module, section):
        return cls.from_parent(module, path=module.path, name="slow", nodeid=f"{module.nodeid}::slow").of(section.made)


class Sorted(BASE):
    def collect(self):
        tests = [test for one in MADE.collect() for test in (one.collect() if isinstance(one, pytest.Class) else [one])]
        fast = Section.from_parent(self, name="fast").of([test for test in tests if test.name != "test_2"])
        slow = Section.from_parent(self, name="slow").of([test for test in tests if test.name == "test_2"])
        empty = Section.from_parent(self, name="slow").of([])
        return SECTIONS


@pytest.hookimpl(wrapper=True)
def pytest_collect_file(file_path, parent):
    collectors = yield
    return [Sorted.from_parent(parent, path=file_path) if type(one) is pytest.Module else one for one in collectors]
"""


@BOTH
@pytest.mark.parametrize(
    ("base", "made", "sections", "argument", "by"),
    [
        ("pytest.Module", "super()", "[fast, slow]", "fast", "class"),
        ("pytest.Module", "MODULE", "[fast, slow]", "fast", "class"),
        ("pytest.Module", "MODULE", "[fast, slow]", "fast", "module"),
        ("pytest.File", "MODULE", "[fast, slow]", "fast", "module"),
        ("pytest.Module", "MODULE", '[Section.from_parent(self, name="all").of([fast, slow])]', "all::fast", "class"),
        ("pytest.Module", "MODULE", '[fast, Section.from_parent(self, name="others").of([slow])]', "fast", "class"),
        ("pytest.Module", "MODULE", '[Section.from_parent(self, name="all").of([fast, empty, slow])]', "all::fast", "class"),
        ("pytest.Module", "MODULE", "[*fast.made, slow]", "test_1", "class"),
        ("pytest.Module", "super()", "[fast, SectionFile.of_file(self, slow)]", "fast", "class"),
        ("pytest.Module", "super()", '[fast, Section.from_parent(self.parent, name="slow").of(slow.made)]', "fast", "class"),
    ],
    ids=[
        "its own",
        "of the module",
        "by module",
        "in a file",
        "in a collector",
        "one in a collector",
        "two of one name",
        "one of them",
        "one a file",
        "one of the directory",
    ],
)
def test_tests_that_a_project_sorts_into_sections_are_those_of_all_sections(pytester, run, base, made, sections, argument, by):
    hook = SORTS.replace("BASE", base).replace("MADE", made).replace("SECTIONS", sections)
    source = module(functions("test_1", "test_2"))
    key, command = "test_m.py", "test_m.py"
    if by == "class":
        source = module(class_k(TEST_1, method("test_2")), asks="")
        key, command = KEY, "test_m.py, which runs the other tests there as well"
    pytester.makeini(INI)
    pytester.makeconftest(module(hook.replace("MODULE", "pytest.Module.from_parent(self.parent, path=self.path)"), asks=""))
    pytester.makepyfile(test_m=source)

    # The arguments name one section, or a test, so pytest does not collect the other section.
    assert_error(run(f"test_m.py::{argument}"), left_out(key, [f"{key}::test_2"], command))
    assert_passed(run("test_m.py"), 2)


#: A module class of a project that sorts what is in a module into two sections, each of which has what TESTS gives.
IN_SECTIONS = """
class Section(pytest.Collector):
    obj = property(lambda self: self.parent.obj)

    def collect(self):
        TESTS


class Sorted(pytest.Module):
    def collect(self):
        self.made = super().collect()
        return [Section.from_parent(self, name=name) for name in ("fast", "slow")]


def pytest_pycollect_makemodule(module_path, parent):
    return Sorted.from_parent(parent, path=module_path)
"""


@BOTH
def test_sections_are_not_collected_for_a_class_of_which_nothing_stands_outside_of_its_own_report(pytester, run):
    tests = 'assert self.name == "fast", "the slow ones cannot be collected"\n        return self.parent.made[:1]'
    pytester.makeini(INI)
    pytester.makeconftest(module(IN_SECTIONS.replace("TESTS", tests), asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), functions("test_3"), asks=""))

    # The class stands whole in its section, so the check does not look for its tests in the other one, which fails to collect.
    assert_passed(run("test_m.py::fast::TestK"), 2)
    assert run("test_m.py").ret == pytest.ExitCode.INTERRUPTED


@BOTH
def test_tests_of_a_class_that_each_section_of_a_file_makes_itself_are_those_of_all_sections(pytester, run):
    tests = 'made = pytest.Class.from_parent(self, name="TestK", nodeid=f"{self.parent.nodeid}::TestK").collect()\n'
    tests += '        return [test for test in made if (test.name == "test_2") == (self.name == "slow")]'
    pytester.makeini(INI)
    pytester.makeconftest(module(IN_SECTIONS.replace("TESTS", tests), asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), asks=""))

    # The class of a test is in its section, with the node id that it has in the module.
    error = left_out(KEY, [f"{KEY}::test_2"], "test_m.py, which runs the other tests there as well")
    assert_error(run("test_m.py::fast"), error)
    assert_passed(run("test_m.py"), 2)


@BOTH
@pytest.mark.parametrize("beside", ["doctests", "other sections"])
def test_tests_in_sections_beside_another_collector_of_the_file_are_those_of_all_sections(pytester, run, beside):
    quick = """
    class Quick(pytest.File):
        def collect(self):
            tests = pytest.Module.from_parent(self.parent, path=self.path).collect()
            return [Section.from_parent(self, name="quick").of(tests[:1])]
    """
    hook = SORTS.replace("BASE", "pytest.File").replace("SECTIONS", "[fast, slow]")
    hook = hook.replace("MADE", "pytest.Module.from_parent(self.parent, path=self.path)")
    options, other = ["--doctest-modules"], "test_m"
    if beside == "other sections":
        options, other = [], "quick"
        both = "for one in collectors] + [Quick.from_parent(parent, path=file_path) for _ in collectors]"
        hook = hook.replace("for one in collectors]", both)
    docstring = '"""The module.\n\n>>> 1 + 1\n2\n"""\n\n'
    pytester.makeini(INI)
    pytester.makeconftest(module(quick, hook, asks=""))
    pytester.makepyfile(test_m=docstring + module(functions("test_1", "test_2")))

    # Each of the two collectors has a selected test, and the sections of one of them have the test that is left out.
    error = left_out("test_m.py", ["test_m.py::test_2"], "test_m.py")
    for first, second in ("fast", other), (other, "fast"):
        assert_error(run(*options, f"test_m.py::{first}", f"test_m.py::{second}"), error)
    assert_all_passed(run(*options, "test_m.py"), 3)


@BOTH
@pytest.mark.parametrize("where", ["in the module", "in a class in a class"])
def test_module_that_a_hook_gives_in_its_own_report_or_in_that_of_a_class_in_it_is_read_once(pytester, run, where):
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        made = collector.getparent(pytest.Module)
        if name == "twice" and not hasattr(made, "again"):
            made.again = True
            return made
    """
    twice = "twice = True\n"
    for name in ["TestIn", "TestTwice"] if where == "in a class in a class" else []:
        twice = f"class {name}:\n{textwrap.indent(twice, '    ')}"
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(twice, functions("test_1", "test_2")))

    # pytest collects the module once more, as every file to which it comes again, and each test runs twice.
    assert_all_passed(run(), 4)
    for arguments in ("-k", "test_1"), ("test_m.py::test_1",):
        assert_error(run(*arguments), left_out("test_m.py", ["test_m.py::test_2"]))


@BOTH
def test_tests_of_the_last_report_of_a_module_that_gives_itself_are_tests_of_the_module(pytester, run):
    hook = """
    BACKENDS = ["a", "b"]


    class Backends(pytest.Module):
        def collect(self):
            made = [*super().collect()]
            for one in made:
                one.add_marker(BACKENDS[0])
            del BACKENDS[0]
            return [*made, self] if BACKENDS else made


    def pytest_pycollect_makemodule(module_path, parent):
        return Backends.from_parent(parent, path=module_path)
    """
    pytester.makeini(INI + "markers =\n    a\n    b\n")
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1", "test_2")))

    # The module has its place in the report that gave it last, its own, and so have its tests for the second backend.
    assert_all_passed(run(), 4)
    assert_error(run("-m", "a"), left_out("test_m.py", ["test_m.py::test_1", "test_m.py::test_2"]))


@BOTH
def test_modules_that_a_hook_gives_each_in_the_reports_of_the_others_are_each_read_once(pytester, run):
    hook = """
    MODULES = []


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        made = yield
        MODULES.extend(made)
        return made


    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "others" and not hasattr(collector, "gave"):
            collector.gave = True
            return [one for one in MODULES if one is not collector]
    """
    source = module("others = True\n", functions("test_1", "test_2"))
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_a=source, test_b=source, test_c=source)

    # None is around another: pytest comes from each to the others, and to each of the three as often.
    assert_all_passed(run(), 18)
    for arguments in ("-k", "test_1"), ("test_a.py::test_1", "test_b.py::test_1", "test_c.py::test_1"):
        assert_error(run(*arguments), left_out("test_a.py", ["test_a.py::test_2"]))
    assert_error(run("-k", "not test_c or test_1"), left_out("test_c.py", ["test_c.py::test_2"]))


@BOTH
def test_module_that_a_collector_made_in_it_gives_in_its_place_is_read_there(pytester, run):
    hook = """
    class Twice(pytest.Collector):
        def collect(self):
            return [self.parent] * 2


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        made = yield
        return [Twice.from_parent(one, name="twice") for one in made]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), functions("test_3"), asks=""))

    # The module is around the collector, but no report lists it there.  By the name of the class pytest does not find it.
    assert_all_passed(run(), 6)
    error = left_out(KEY, [f"{KEY}::test_2"], "test_m.py, which runs the other tests there as well")
    assert_error(run("-k", "TestK and test_1"), error)
    assert_all_passed(run("test_m.py"), 6)


#: A collector of the type of what it gives.
OF_ITS_TYPE = """
class Backends(BASE):
    steps, mark = STEPS, ""

    def collect(self):
        if not self.steps:
            return super().collect()
        made = [marked(mark, Backends.from_parent(self.parent, ARGUMENT)) for mark in self.mark or "ab"]
        for one in made:
            one.steps = self.steps - 1
        return made
"""

#: Collectors that a project puts in the place of a test, of a class or of a module, and that give it under its usual node id, once
#: for each of two backends, whose marks are a and b.
BACKENDS = {
    "a test": """
    class Backends(pytest.Collector):
        def collect(self):
            return [marked(mark, pytest.Function.from_parent(self.parent, name=self.name)) for mark in "ab"]
    """,
    "a class": """
    class Backends(pytest.Collector):
        def collect(self):
            return [marked(mark, pytest.Class.from_parent(self.parent, name=self.name)) for mark in "ab"]
    """,
    "a class, through a collector for each": """
    class Backend(pytest.Collector):
        def collect(self):
            return [marked(self.name, pytest.Class.from_parent(self.parent.parent, name=self.parent.name))]


    class Backends(pytest.Collector):
        def collect(self):
            return [Backend.from_parent(self, name=mark) for mark in "ab"]
    """,
    "a class, through a collector for each that has it collected first": """
    from _pytest.runner import collect_one_node


    class Backend(pytest.Collector):
        def collect(self):
            made = marked(self.name, pytest.Class.from_parent(self.parent.parent, name=self.parent.name))
            return [made] if collect_one_node(made).result else []


    class Backends(pytest.Collector):
        def collect(self):
            return [Backend.from_parent(self, name=mark) for mark in "ab"]
    """,
    "a class, through two collectors with its name for each": """
    class Second(pytest.Collector):
        def collect(self):
            return [marked(self.mark, pytest.Class.from_parent(self.parent, name=self.name))]


    class First(pytest.Collector):
        def collect(self):
            return [marked(self.mark, Second.from_parent(self.parent, name=self.name))]


    class Backends(pytest.Collector):
        def collect(self):
            return [marked(mark, First.from_parent(self.parent, name=self.name)) for mark in "ab"]
    """,
    "a class, as a copy of the collector": """
    import copy


    class Backends(pytest.Class):
        mark = ""

        def collect(self):
            if self.mark:
                return super().collect()
            made = [copy.copy(self) for mark in "ab"]
            for one in made:
                one.own_markers = []  # not the list of the collector
            return [marked(mark, one) for mark, one in zip("ab", made)]
    """,
    "a class, of the type of the collector": OF_ITS_TYPE.replace("BASE", "pytest.Class").replace("ARGUMENT", "name=self.name"),
    "a class, of the type of the collector, through another one for each": """
    class Backend(pytest.Collector):
        def collect(self):
            return [marked(self.name, Backends.from_parent(self.parent.parent, name=self.parent.name))]


    class Backends(pytest.Class):
        mark = ""

        def collect(self):
            return super().collect() if self.mark else [Backend.from_parent(self, name=mark) for mark in "ab"]
    """,
    "a module, of the type of the collector": OF_ITS_TYPE.replace("BASE", "pytest.Module").replace("ARGUMENT", "path=self.path"),
}


@BOTH
@pytest.mark.parametrize(
    ("place", "steps", "count"),
    [
        ("a test", 1, 4),
        ("a class", 1, 5),
        ("a class, through a collector for each", 1, 5),
        ("a class, through a collector for each that has it collected first", 1, 5),
        ("a class, through two collectors with its name for each", 1, 5),
        ("a class, as a copy of the collector", 1, 5),
        ("a class, of the type of the collector", 1, 5),
        ("a class, of the type of the collector", 2, 5),
        ("a class, of the type of the collector, through another one for each", 1, 5),
        ("a module, of the type of the collector", 1, 6),
    ],
)
def test_what_a_collector_gives_in_its_own_place_counts_each_time(pytester, run, place, steps, count):
    hook = """
    def marked(mark, made):
        made.mark = mark
        made.add_marker(mark)
        return made


    def pytest_pycollect_makeitem(collector, name):
        if name == "NAME":
            return Backends.from_parent(collector, name=name)


    def pytest_pycollect_makemodule(module_path, parent):
        if "MODULE":
            return Backends.from_parent(parent, path=module_path)
    """
    of_module = place.startswith("a module")
    name = "test_2" if place == "a test" else "none" if of_module else "TestK"
    hook = hook.replace("NAME", name).replace("MODULE", "it" if of_module else "")
    pytester.makeini(INI + "markers =\n    a\n    b\n")
    pytester.makeconftest(module(hook, BACKENDS[place].replace("STEPS", str(steps)), asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2"), marker=""), functions("test_3")))

    # Each has the node id, the name and the parent of the collector that gives it, but is another one.
    assert_all_passed(run(), count)
    tests = [f"{KEY}::test_1", f"{KEY}::test_2"]
    assert_error(run("-m", "a"), left_out("test_m.py", [*tests, "test_m.py::test_3"], "test_m.py"))
    for arguments in [("-k", "test_3"), *([] if of_module else [("test_m.py::test_3",)])]:  # pytest finds no name in the module here
        assert_error(run(*arguments), left_out("test_m.py", tests, "test_m.py"))


@BOTH
def test_module_that_a_hook_makes_anew_in_each_report_of_its_class_is_not_collected_without_end(pytester, run):
    hook = """
    def pytest_pycollect_makeitem(collector, name):
        if name == "anew":
            module = collector.getparent(pytest.Module)
            return pytest.Module.from_parent(module.parent, path=module.path)
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k("anew = True\n", TEST_1, method("test_2"), marker=""), functions("test_3")))

    # For this node id pytest does not collect the class, but the check does.
    tests = [f"{KEY}::test_1", f"{KEY}::test_2", "test_m.py::test_3"]
    assert_error(run("test_m.py::test_3"), left_out("test_m.py", tests, "test_m.py"))


@BOTH
@pytest.mark.parametrize(
    ("parts", "count"),
    [
        ("range(self.number + 1, 51)[:1]", 51),
        ("range(1, 60) if self.number == 0 else []", 60),
        ("range(1, 60) if self.number == 0 else [60] if self.number == 59 else []", 61),
    ],
    ids=["one in the other", "beside each other", "beside each other, and one in the last"],
)
def test_each_module_that_a_module_class_makes_for_a_test_of_its_file_counts(pytester, run, parts, count):
    hook = """
    class Part(pytest.Module):
        number = 0

        def collect(self):
            made = [one for one in super().collect() if one.name == f"test_{self.number}"]
            self.config.rootpath.joinpath("given").touch()
            for number in PARTS:
                made.append(Part.from_parent(self.parent, path=self.path, name=f"part_{number}"))
                made[-1].number = number
            return made


    def pytest_pycollect_makemodule(module_path, parent):
        return Part.from_parent(parent, path=module_path)
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook.replace("PARTS", parts), asks=""))
    names = [f"test_{number}" for number in range(count)]
    pytester.makepyfile(test_m=module(functions(*names)))

    # Each has the node id of the file.  For this node id pytest collects the first alone, and the check the others.
    assert_all_passed(run(), count)
    assert (pytester.path / "given").exists()
    assert_error(run("test_m.py::test_0"), left_out("test_m.py", [f"test_m.py::{name}" for name in names[1:]], "test_m.py"))


@BOTH
def test_class_in_a_class_counts_in_each_of_many_modules_that_a_module_class_makes_of_its_file(pytester, run):
    hook = """
    class Part(pytest.Module):
        number = 0

        def collect(self):
            made = of_its_part(self, super().collect())
            for number in range(1, 60) if self.number == 0 else []:
                made.append(Part.from_parent(self.parent, path=self.path, name=f"part_{number}"))
                made[-1].number = number
            return made


    class ClassOfItsPart(pytest.Class):
        def collect(self):
            return of_its_part(self, super().collect())


    def of_its_part(collector, made):
        name = f"test_{collector.getparent(Part).number}"
        return [one for one in made if isinstance(one, pytest.Class) or one.name == name]


    def pytest_pycollect_makemodule(module_path, parent):
        return Part.from_parent(parent, path=module_path)


    def pytest_pycollect_makeitem(collector, name):
        if name in ("TestK", "TestIn"):
            return ClassOfItsPart.from_parent(collector, name=name)
    """
    tests = [method(f"test_{number}") for number in range(1, 60)]
    inner = "class TestIn:\n" + textwrap.indent("\n".join(tests), "    ")
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_0"), class_k(inner, marker="")))

    # Each class has sixty objects with its node id, each in a module of its own: none of them is made without end.
    assert_all_passed(run(), 60)
    missing = [f"{KEY}::TestIn::test_{number}" for number in range(1, 60)]
    assert_error(run("test_m.py::test_0"), left_out("test_m.py", missing, "test_m.py"))


@BOTH
def test_class_in_a_class_that_each_around_it_has_collected_before_its_own_report_is_made_counts_in_the_module(pytester, run):
    hook = """
    from _pytest.runner import collect_one_node


    class Counts:
        def collect(self):
            made = super().collect()
            if not hasattr(self, "tests"):
                self.tests = 0
                self.tests = sum(len(collect_one_node(one).result) for one in made if isinstance(one, pytest.Class))
            return made


    class CountsInModule(Counts, pytest.Module):
        pass


    class CountsInClass(Counts, pytest.Class):
        pass


    def pytest_pycollect_makemodule(module_path, parent):
        return CountsInModule.from_parent(parent, path=module_path)


    def pytest_pycollect_makeitem(collector, name, obj):
        around = collector.getparent(pytest.Module)
        if name == "twice" and around.tests == 0:
            collector.config.rootpath.joinpath("given").touch()
            return around
        if name.startswith("Test"):
            return CountsInClass.from_parent(collector, name=name, obj=obj)
    """
    source = class_k("twice = True\n", TEST_1, method("test_2"), marker="")
    source, key = f"class TestAround:\n{textwrap.indent(source, '    ')}", "test_m.py::TestAround::TestK"
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(source, functions("test_3")))

    # The first report of the inner class, which the outer one asks for to count its tests, has the module in it.
    assert_passed(run(), 3)
    assert (pytester.path / "given").exists()
    for arguments in ("-k", "test_1 or test_3"), (f"{key}::test_1", "test_m.py::test_3"):
        assert_error(run(*arguments), left_out("test_m.py", [f"{key}::test_2"]))


#: Where a hook of a conftest has what is in a module collected before the module is, outside of its collect.
EARLY = {
    "in a wrapper": """
    @pytest.hookimpl(wrapper=True)
    def pytest_make_collect_report(collector):
        early(collector)
        return (yield)
    """,
    "at its start": """
    @pytest.hookimpl(tryfirst=True)
    def pytest_collectstart(collector):
        early(collector)
    """,
}


@BOTH
@pytest.mark.parametrize(
    ("where", "by", "given"),
    [
        ("in a wrapper", "collector.parent", "KEPT[name]"),  # the module lists the class that was collected
        ("at its start", 'Again.from_parent(collector, name="again")', "made"),  # pytest makes the class anew
    ],
    ids=["in a wrapper", "at its start"],
)
def test_class_that_a_hook_has_collected_before_its_module_counts_in_the_module(pytester, run, where, by, given):
    hook = """
    from _pytest.runner import collect_one_node

    KEPT = {}


    class Again(pytest.Collector):
        def collect(self):
            return [self.getparent(pytest.Module)]


    def early(collector):
        if isinstance(collector, pytest.Module) and not hasattr(collector, "again"):
            collector.again = True
            for one in collector.collect():
                if isinstance(one, pytest.Class):
                    KEPT[one.name] = one
                    for inner in collect_one_node(one).result:
                        if isinstance(inner, pytest.Collector) and not isinstance(inner, pytest.Module):
                            collect_one_node(inner)
            collector.again = False


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name == "twice" and collector.parent.again:
            collector.config.rootpath.joinpath("given").touch()
            return BY
        if name == "twice":
            return None
        return made if name != "TestK" or collector.again else GIVEN
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook.replace("BY", by).replace("GIVEN", given), EARLY[where], asks=""))
    source = class_k("twice = True\n", TEST_1, method("test_2"), marker="")
    pytester.makepyfile(test_m=module(source, functions("test_3")), test_o=functions("test_o"))

    # The first report of the class leads to the module, and no report lists the class yet.
    assert_passed(run(), 4)
    assert (pytester.path / "given").exists()
    for arguments in ("-k", "test_1 or test_3"), (f"{KEY}::test_1", "test_m.py::test_3"):
        assert_error(run(*arguments), left_out("test_m.py", [f"{KEY}::test_2"]))
    # The other file between them makes a second Module of the file, whose class has the place of the first.
    assert_passed(run(f"{KEY}::test_1", "test_o.py", f"{KEY}::test_2", "test_m.py::test_3"), 4)


@BOTH
@pytest.mark.parametrize(
    ("of", "times", "count"), [("a module", 1, 6), ("a class", 1, 5), ("a class", 2, 5)], ids=["a module", "a class", "a class, twice"]
)
def test_what_the_collector_made_in_it_gives_counts_for_each_backend_where_the_session_has_collected_it_before(
    pytester, run, of, times, count
):
    hook = """
    class Backend(pytest.Collector):
        def collect(self):
            return [self.parent] * TIMES


    def backends(session, make):
        made = []
        for mark in "ab":
            one = make()
            one.add_marker(mark)
            made.append(Backend.from_parent(one, name=mark))
        return [backend for backend in made if [*session.genitems(backend)]]  # those with a test


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        made = yield
        module = made and OF == "a module"
        return backends(parent.session, lambda: pytest.Module.from_parent(parent, path=file_path)) if module else made


    def pytest_pycollect_makeitem(collector, name):
        if name == "TestK" and OF == "a class":
            return backends(collector.session, lambda: pytest.Class.from_parent(collector, name=name))
    """
    asks = {"asks": ""} if of == "a class" else {}
    pytester.makeini(INI + "markers = \n  a\n  b\n")
    pytester.makeconftest(module(hook.replace("TIMES", str(times)).replace("OF", repr(of)), asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2"), **({} if asks else {"marker": ""})), functions("test_3"), **asks))

    # No report lists the collector for a backend when the session collects it, and the module or the class around it is no way to
    # it: pytest comes to that one from the collector alone, for each backend to one of its own.
    assert_all_passed(run(), count)
    key, tests = ("test_m.py", ["test_m.py::test_3"]) if of == "a module" else (KEY, [])
    for mark in "ab":
        assert_error(run("-m", mark), left_out(key, [f"{KEY}::test_1", f"{KEY}::test_2", *tests]))


@BOTH
@pytest.mark.parametrize("why", ["to leave out the classes without a test", "to count its tests"])
def test_module_that_a_class_gives_anew_counts_where_the_session_has_collected_the_class_before(pytester, run, why):
    hook = """
    class Again(pytest.Class):
        def collect(self):
            around = self.getparent(pytest.Module)
            module = type(around).from_parent(around.parent, path=around.path)
            module.again = True
            module.add_marker("again")
            return [module]


    def pytest_pycollect_makeitem(collector, name):
        if name == "TestK" and not hasattr(collector, "again"):
            return Again.from_parent(collector, name=name)
    """
    asks = {
        "to leave out the classes without a test": """
    class WithTests(pytest.Module):
        def collect(self):
            self.config.rootpath.joinpath("given").touch()
            return [one for one in super().collect() if not isinstance(one, pytest.Class) or [*self.session.genitems(one)]]


    def pytest_pycollect_makemodule(module_path, parent):
        return WithTests.from_parent(parent, path=module_path)
    """,
        "to count its tests": """
    ASKED = []


    @pytest.hookimpl(wrapper=True)
    def pytest_make_collect_report(collector):
        if isinstance(collector, pytest.Module) and not ASKED:
            ASKED.append(collector)
            collector.config.rootpath.joinpath("given").touch()
            classes = [one for one in collector.collect() if isinstance(one, pytest.Class)]
            collector.count = len([test for one in classes for test in collector.session.genitems(one)])
            ASKED.clear()
        return (yield)
    """,
    }
    pytester.makeini(INI + "markers = again\n")
    pytester.makeconftest(module(hook, asks[why], asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2"), marker=""), functions("test_3")))

    # No report lists the class yet when the session collects it, and the module in its report is not the one around it.
    assert_all_passed(run(), 4)
    assert (pytester.path / "given").exists()
    assert_error(run("-m", "again"), left_out("test_m.py", ["test_m.py::test_3"], "test_m.py"))
    tests = [f"{KEY}::test_1", f"{KEY}::test_2", "test_m.py::test_3"]
    assert_error(run("-m", "not again"), left_out("test_m.py", tests, "test_m.py"))


@BOTH
def test_class_in_the_report_that_a_hook_has_made_of_a_collector_in_its_place_counts(pytester, run):
    hook = """
    from _pytest.runner import collect_one_node


    @pytest.hookimpl(wrapper=True)
    def pytest_make_collect_report(collector):
        if isinstance(collector, pytest.Module):
            for backends in collector.collect():
                if isinstance(backends, Backends):
                    for backend in backends.collect():
                        collect_one_node(backend)
                        collector.config.rootpath.joinpath("given").touch()
        return (yield)


    def pytest_pycollect_makeitem(collector, name):
        if name == "TestK":
            return Backends.from_parent(collector, name=name)
    """
    backends = BACKENDS["a class, through a collector for each"].replace('"ab"', '"a"').replace("marked(self.name, ", "(")
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, backends, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2"), marker=""), functions("test_3")))

    # No report lists the inner collector when the hook has it collected, and the class has the node id and the name of the outer
    # one, which is around it.  For the node id pytest does not collect them again.
    assert_all_passed(run(), 3)
    assert (pytester.path / "given").exists()
    assert_error(run("test_m.py::test_3"), left_out("test_m.py", [f"{KEY}::test_1", f"{KEY}::test_2"], "test_m.py"))


@BOTH
@pytest.mark.parametrize(
    ("parent", "source"),
    [("self.parent", "twice = True\n"), ("OTHER[0]", "class TestIn:\n    twice = True\n")],
    ids=["made in the module", "made in another module, by one in a class"],
)
def test_module_that_is_given_by_a_collector_that_another_one_has_collected_is_read_once(pytester, run, parent, source):
    hook = """
    from _pytest.runner import collect_one_node

    OTHER = []


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path):
        made = yield
        if file_path.name == "test_o.py":
            OTHER.extend(made)
        return made


    class Again(pytest.Collector):
        def collect(self):
            return [self.module] * 2


    class Counts(pytest.Collector):
        def collect(self):
            again = Again.from_parent(PARENT, name="again")
            again.module = self.getparent(pytest.Module)
            self.count = len(collect_one_node(again).result)
            return [again]


    def pytest_pycollect_makeitem(collector, name, obj):
        module = collector.getparent(pytest.Module)
        if name == "twice" and not hasattr(module, "again"):
            module.again = True
            return Counts.from_parent(collector, name="counts")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook.replace("PARENT", parent), asks=""))
    pytester.makepyfile(test_m=module(source, functions("test_1", "test_2")), test_o=functions("test_o"))

    # Counts asks for the report of the other collector before its own report lists that one.
    assert_all_passed(run("test_m.py"), 6)
    for arguments in ("-k", "test_1"), ("test_m.py::test_1",):
        assert_error(run(*arguments), left_out("test_m.py", ["test_m.py::test_2"]))


@BOTH
def test_class_to_which_the_reports_lead_back_from_its_module_is_read_once(pytester, run):
    hook = """
    from _pytest.runner import collect_one_node

    FILES, CLASSES, STEPS = {}, [], ["first"]


    class Again(pytest.Collector):
        def collect(self):
            return [FILES["test_m.py"]]


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path):
        made = yield
        FILES.update({file_path.name: one for one in made})
        return made


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name == "TestK":
            CLASSES.append(made)
        if name == "again" and STEPS[-1] != "both":
            return Again.from_parent(collector, name="again")
        if name == "both" and STEPS[-1] == "both":
            return [FILES["test_m.py"], CLASSES[0]]
        return made


    def pytest_collectstart(collector):
        if isinstance(collector, Again) and STEPS[-1] == "first":
            STEPS.append("both")
            collect_one_node(FILES["test_n.py"])


    def pytest_collectreport(report):
        if report.nodeid.endswith("again") and STEPS[-1] == "both":
            STEPS.append("another")
            file = FILES["test_m.py"]
            for one in pytest.Module.from_parent(file.parent, path=file.path).collect():
                if isinstance(one, pytest.Class):
                    for inner in collect_one_node(one).result:
                        if isinstance(inner, pytest.Collector):
                            collect_one_node(inner)
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    source = class_k("again = True\n", TEST_1, method("test_2"), marker="")
    pytester.makepyfile(test_m=module(source, functions("test_3")), test_n="both = True\n" + functions("test_n"))

    # The other file gives the module and the class, and the collector in the class then the module.  So once the hook has another
    # object of the class collected, the class is in its module, that in the collector, and that in the class.
    assert_all_passed(run(), 7)
    assert_error(run(f"{KEY}::test_1"), left_out("test_m.py", [f"{KEY}::test_2", "test_m.py::test_3"], "test_m.py"))


@BOTH
def test_class_that_a_hook_gives_in_another_file_too_and_that_leads_back_to_its_module_is_read_once(pytester, run):
    hook = """
    KEPT = []


    class Again(pytest.Collector):
        def collect(self):
            return [self.getparent(pytest.Module)]


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name == "TestK":
            KEPT.append(made)
        if name == "again" and collector is KEPT[0]:
            return Again.from_parent(collector, name=name)
        if name == "other":
            return KEPT[:1]
        return made.collect() if name == "TestInPlace" else made
    """
    in_place = class_k(TEST_1, method("test_2"), marker="").replace("TestK", "TestInPlace")
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(
        test_a=module(class_k("again = True\n", method("test_3"), marker=""), functions("test_4"), asks=""),
        test_b=module("other = True\n", in_place),
    )

    # For these arguments it is the check that collects what is in the class, once the class stands in the report of test_b.py too,
    # and for the second ones the class itself as well: then nothing on the way to the collector in it leads to its module.
    assert_all_passed(run(), 8)
    error = left_out("test_b.py", ["test_b.py::TestInPlace::test_2"], "test_b.py")
    for argument in ("test_a.py::TestK::test_3", "test_a.py::test_4"):
        assert_error(run(argument, "test_b.py::test_1"), error)


@BOTH
def test_directories_that_a_hook_gives_in_the_reports_of_modules_and_that_lead_to_each_other_are_read_once(pytester, run):
    hook = """
    GIVEN = set()


    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "queries" and collector.nodeid not in GIVEN:
            GIVEN.add(collector.nodeid)
            return pytest.Dir.from_parent(collector, path=collector.config.rootpath / obj)
    """
    pytester.makeini(INI + "norecursedirs = one two\n")
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k("queries = 'one'\n", TEST_1, method("test_2")), asks=""))
    for path, queries in (("one/test_a.py", "two"), ("one/test_b.py", "two"), ("two/test_c.py", "one"), ("two/test_d.py", "two")):
        (pytester.path / path).parent.mkdir(exist_ok=True)
        (pytester.path / path).write_text(module(f"queries = {queries!r}\n", functions("test_q"), asks=""))

    # The place of a directory is its path alone, so for the check each of the two has one report.  Those of the modules in the
    # first one list the second, and one in the second lists the first.
    assert_all_passed(run(), 12)
    tests = [f"{path}::test_q" for path in ("two/test_c.py", "two/test_d.py", "one/test_a.py", "one/test_b.py")]
    assert_error(run(f"{KEY}::test_1"), left_out(KEY, [*tests, f"{KEY}::test_2"], KEY))


@BOTH
@pytest.mark.parametrize("of", ["a module", "a class"])
def test_directory_that_a_hook_makes_in_a_module_or_in_place_of_a_class_does_not_end_the_run(pytester, run, of):
    hook = """
    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        return made if name != "TestK" else pytest.Dir.from_parent(made, path=collector.path.with_name("queries"))
    """
    source = module(class_k(TEST_1), asks="")
    if of == "a module":
        source = module(functions("test_1", "test_2"))
        hook = """
        @pytest.hookimpl(wrapper=True)
        def pytest_collect_file(file_path, parent):
            made = yield
            around = [pytest.Dir.from_parent(one, path=file_path.with_name("queries")) for one in made]
            return [*made, *around] if file_path.name == "test_m.py" else made
        """
    pytester.makeini(INI + "norecursedirs = queries\n")
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=source)
    (pytester.mkdir("queries") / "test_q.py").write_text(functions("test_q", "test_r"))

    # So the tests of a directory run with the fixtures of the module or of the class.  In the place of the class it is all that
    # pytest runs of that one: test_1 is in no run.
    assert_passed(run(), 4 if of == "a module" else 2)
    if of == "a module":
        assert_error(run("-k", "test_1 or test_q"), left_out("test_m.py", ["test_m.py::test_2"], "test_m.py"))
        assert_passed(run("test_m.py"), 2)


@BOTH
def test_directory_that_a_plugin_collects_as_a_file_says_which_tests_the_module_has_that_it_sorts_into_sections(pytester, run):
    hook = """
    class Section(pytest.Collector):
        def collect(self):
            tests = pytest.Module.from_parent(self.parent, path=self.path / "checks.py").collect()
            return [test for test in tests if test.name == self.name]


    class Scenario(pytest.File):
        def collect(self):
            return [Section.from_parent(self, name=name) for name in ("test_1", "test_2")]


    @pytest.hookimpl(tryfirst=True)
    def pytest_collect_directory(path, parent):
        return Scenario.from_parent(parent, path=path) if path.name == "scenario" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    (pytester.mkdir("scenario") / "checks.py").write_text(module(functions("test_1", "test_2", "test_3")))

    # The plugin leaves test_3 out of every run, so the other two are the whole group.
    assert_passed(run(), 2)
    left = "scenario/checks.py::test_2"  # the directory and the one above it run the whole group, so either command will do
    assert_error(run("--deselect", left), left_out("scenario/checks.py", [left]))


@BOTH
def test_tests_of_a_class_that_a_hook_gives_in_its_module_are_not_all_of_them_where_another_class_has_one(pytester, run):
    hook = """
    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name == "TestK":
            return [test for test in made.collect() if test.name == "test_1"]
        if name != "test_slow":
            return made
        return [*made, pytest.Function.from_parent(pytest.Class.from_parent(collector.parent, name="TestK"), name="test_2")]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    slow = "class TestSlow:\n    def test_slow(self):\n        pass\n"
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), slow, asks=""))

    # The arguments name test_1 in the module, so pytest does not collect TestSlow.
    error = left_out(KEY, [f"{KEY}::test_2"], "test_m.py, which runs the other tests there as well")
    assert_error(run("test_m.py::test_1"), error)
    assert_passed(run("test_m.py"), 3)


@BOTH
@pytest.mark.parametrize("base", ["pytest.Dir", "pytest.Collector"])
def test_directory_in_a_file_is_not_collected_for_the_tests_of_a_class_that_a_hook_gives_in_the_file(pytester, run, base):
    data = f"""
    class Data({base}):
        def collect(self):
            pytest.fail("no data")
    """
    name = "" if base == "pytest.Dir" else 'name="data", '
    sections = f'[fast, slow, Data.from_parent(self, {name}path=self.path.with_name("data"))]'
    hook = SORTS.replace("BASE", "pytest.Module").replace("MADE", "super()").replace("SECTIONS", sections)
    pytester.makeini(INI)
    pytester.makeconftest(module(data, hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), asks=""))
    pytester.mkdir("data")

    error = left_out(KEY, [f"{KEY}::test_2"], "test_m.py, which runs the other tests there as well")
    assert_error(run("test_m.py::fast"), error)
    assert_passed(run("test_m.py::fast", "test_m.py::slow"), 2)


@BOTH
@pytest.mark.parametrize("by", ["module", "class"])
def test_class_in_no_file_does_not_say_which_tests_a_file_has_that_a_hook_gives_in_another_one_there(pytester, run, by):
    files = """
    class Files(pytest.Class):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.path / "test_n.py")]

        def _getobj(self):
            return type("Files", (), {})


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        return [Files.from_parent(parent, name="Files")] if file_path.name == "test_n.py" else collectors
    """
    source, key, command = module(functions("test_1", "test_2")), "checks.py", "checks.py"
    tests = "test_1", "test_2"
    if by == "class":
        source = module(class_k(TEST_1, method("test_2")), asks="")
        key, command = "checks.py::TestK", "checks.py, which runs the other tests there as well"
        tests = "TestK::test_1", "TestK::test_2"
    pytester.makeini(INI)
    pytester.makepyfile(checks=source, test_n=functions("test_n"))

    # The class has the directory alone around it, and is around both files, of which its report lists one.
    pytester.makeconftest(of_another_file(tests[0]) + module(files, asks=""))
    assert_error(run(), left_out(key, [f"{key}::test_2"], command))
    pytester.makeconftest(of_another_file(*tests) + module(files, asks=""))
    assert_passed(run(), 3)


@BOTH
@pytest.mark.parametrize("path", ["file_path.parent", "str(file_path.parent)"], ids=["a Path", "a str"])
def test_class_in_no_file_does_not_say_which_tests_a_class_has_of_which_it_lists_one(pytester, run, path):
    hook = f"""
    class Smoke(pytest.Class):
        def collect(self):
            checks = pytest.Module.from_parent(self.parent, path=self.config.rootpath / "checks.py")
            return pytest.Class.from_parent(checks, name="TestK").collect()[:1]

        def _getobj(self):
            return type("Smoke", (), {{}})


    def pytest_collect_file(file_path, parent):
        return Smoke.from_parent(parent, name="Smoke", path={path}) if file_path.name == "run.suite" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(checks=module(class_k(TEST_1, method("test_2")), asks=""))
    (pytester.path / "run.suite").touch()

    # The class has the path of the directory, whose report would say it.
    key = "checks.py::TestK"
    assert_error(run(), left_out(key, [f"{key}::test_2"], "checks.py, which runs the other tests there as well"))


@BOTH
def test_class_with_the_node_id_of_its_module_does_not_say_which_tests_the_module_has(pytester, run):
    # The collector that a hook gives in the report of test_n.py has a test of such a class in its own report.
    rows = """
    class Rows(pytest.Collector):
        def collect(self):
            return [Check.from_parent(pytest.Class.from_parent(self, name="Row", nodeid=self.parent.nodeid), name="row")]
    """
    pytester.makeini(INI)
    pytester.makepyfile(checks=module(functions("test_1", "test_2")), test_n=functions("test_n"))
    given = 'Rows.from_parent(module, name="rows")]'
    pytester.makeconftest(of_another_file("test_1").replace('name="test_1")]', f'name="test_1"), {given}') + module(CHECK, rows, asks=""))
    # The path of the module, which is the command, leaves out the test in the collector (a limit, open item 28).
    assert_error(run(), left_out("checks.py", ["checks.py::test_2"]))
    pytester.makeconftest(
        of_another_file("test_1", "test_2").replace('name="test_2")]', f'name="test_2"), {given}') + module(CHECK, rows, asks="")
    )
    assert_all_passed(run(), 4)


@BOTH
def test_error_names_the_file_of_a_test_that_a_hook_adds_in_the_module_of_another(pytester, run):
    hook = """
    def pytest_collection_modifyitems(items):
        module = pytest.Module.from_parent(items[0].getparent(pytest.Module), path=items[0].path.with_name("checks.py"))
        items.append(pytest.Function.from_parent(pytest.Class.from_parent(module, name="TestK"), name="test_1"))
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_n=functions("test_n"), checks=module(class_k(TEST_1, method("test_2")), asks=""))

    # pytest finds no checks.py in test_n.py, so the path of that one runs no more than this run.
    key, command = "checks.py::TestK", "checks.py, which runs the other tests there as well"
    assert_error(run("test_n.py"), left_out(key, [f"{key}::test_2"], command))
    assert_all_passed(run("checks.py"), 3)


@BOTH
@pytest.mark.parametrize(
    "added, name, key, command",
    [("Suites", "all.suite", "all.suite::Suite", "all.suite::Suite"), ("pytest.Module", "checks.py", KEY, f"checks.py::{KEY}")],
    ids=["of a plugin", "that includes another"],
)
def test_error_names_the_file_that_a_hook_adds_in_the_module_of_another(pytester, run, added, name, key, command):
    hook = f"""
    class Suites(pytest.File):
        def collect(self):
            return [Suite.from_parent(self)]


    def pytest_collect_file(file_path, parent):
        return Suites.from_parent(parent, path=file_path) if file_path.suffix == ".suite" else None


    def pytest_collection_modifyitems(session, items):
        if items[0].name == "test_n":
            items += session.genitems({added}.from_parent(items[0].parent, path=items[0].path.with_name("{name}")))
    """
    pytester.makeini(INI)
    pytester.makeconftest(INCLUDES + module(SUITE, hook, asks=""))
    pytester.makepyfile(test_n=functions("test_n"), checks='included = "test_m.py"\n')
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), asks=""))
    (pytester.path / "all.suite").touch()

    # No report lists the file in test_n.py, by whose path pytest does not find it, but its own lists what is in it.
    assert_error(run("test_n.py", "--deselect", f"{key}::test_2"), left_out(key, [f"{key}::test_2"], command))
    assert_passed(run(command), 2)


@BOTH
@pytest.mark.parametrize("directory", [".", "cases"])
def test_error_names_the_file_of_a_module_in_one_that_pytest_does_not_collect(pytester, run, directory):
    hook = """
    class Suites(pytest.File):
        def collect(self):
            return [Section.from_parent(self, name="python")]


    class Section(pytest.Collector):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.config.rootpath / "checks.py")]


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name != "test_n":
            return made
        return [*made, *Suites.from_parent(collector.parent, path=collector.path.with_name("all.suite")).collect()]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(**{f"{directory}/test_n": functions("test_n"), "checks": module(functions("test_1", "test_2"))})
    (pytester.path / directory / "all.suite").touch()

    # The report of a section of all.suite lists the module, but the hook gives that section in the report of test_n.py: with the
    # path of all.suite, pytest finds nothing.
    left = "checks.py::test_2"
    assert_error(run(f"{directory}/test_n.py", "--deselect", left), left_out("checks.py", [left], "checks.py"))
    assert_passed(run("checks.py"), 2)


#: Hooks that include a file as INCLUDES does, but its copy stands in the report of another collector than the one around it.
MISPLACED = {
    "in place of the class around it": """
    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name == "included":
            return pytest.Module.from_parent(collector, path=collector.path.with_name(obj))
        return list(made.collect()) if name == "TestIncludes" else made
    """,
    "in a class around which the module is": """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "included":
            return pytest.Module.from_parent(collector.parent, path=collector.path.with_name(obj))
    """,
}


@BOTH
@pytest.mark.parametrize("copy", list(MISPLACED))
def test_error_names_the_file_in_which_a_report_lists_the_copy_of_another(pytester, run, copy):
    pytester.makeini(INI)
    pytester.makeconftest(module(MISPLACED[copy], asks=""))
    source = module(class_k(TEST_1, method("test_2")), asks="")
    pytester.makepyfile(test_a=module(functions("test_own"), INCLUDED["in a class"], asks=""), test_b=source)

    # pytest finds the copy in test_a.py, though not by the names of the collectors around it.  The path of test_b.py would run the
    # file itself, which is not what the run left a test out of.
    error = left_out("test_b.py::TestK", ["test_b.py::TestK::test_2"], "test_a.py, which runs the other tests there as well")
    assert_error(run("test_a.py", "-k", "test_own or test_1"), error)
    assert_passed(run("test_a.py"), 3)


@BOTH
def test_error_names_the_file_around_a_module_that_a_hook_adds_and_of_which_there_is_no_file(pytester, run):
    hook = """
    class Document(pytest.File):
        def collect(self):
            return [Check.from_parent(self, name="first")]


    class Made(pytest.Module):
        def collect(self):
            return [Check.from_parent(self, name=name) for name in ("check_1", "check_2")]


    def pytest_collect_file(file_path, parent):
        if file_path.suffix == ".doc":
            return Document.from_parent(parent, path=file_path)


    def pytest_collection_modifyitems(items):
        made = Made.from_parent(items[0].parent, path=items[0].path.with_name("made.py"))
        made.add_marker(pytest.mark.wave_group(by="module", no_partial_selection=True))
        items += [Check.from_parent(made, name=name) for name in ("check_1", "check_2")]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, hook, asks=""))
    (pytester.path / "test_x.doc").touch()

    # pytest would find no made.py.
    error = left_out("made.py", ["made.py::check_2"], "test_x.doc, which runs the other tests there as well")
    assert_error(run("--deselect", "made.py::check_2"), error)
    assert_passed(run("test_x.doc"), 3)


@BOTH
@pytest.mark.parametrize("made", ["pytest.Module", "pytest.File"])
def test_error_names_the_directory_around_a_file_that_a_hook_adds_and_of_which_there_is_none(pytester, run, made):
    hook = f"""
    class Made({made}):
        def collect(self):
            return TESTS


    def pytest_collection_modifyitems(session, items):
        made = Made.from_parent(items[0].getparent(pytest.Directory), path=items[0].path.with_name("made.py"))
        made.add_marker(pytest.mark.wave_group(by="module", no_partial_selection=True))
        items += session.genitems(made)
    """
    checks, key = '[Check.from_parent(self, name=name) for name in ("test_1", "test_2")]', "made.py"
    if made == "pytest.File":
        checks, key = "[Suite.from_parent(self)]", "made.py::Suite"
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, SUITE, hook.replace("TESTS", checks), asks=""))
    pytester.makepyfile(test_n=functions("test_n"))

    # pytest takes no made.py: "file or directory not found".
    command = "., which runs the other tests there as well"
    assert_error(run("--deselect", f"{key}::test_2"), left_out(key, [f"{key}::test_2"], command))
    assert_all_passed(run("."), 3)


@BOTH
@pytest.mark.parametrize("by", ["module", "class"])
def test_error_names_a_directory_that_a_plugin_collects_as_a_file(pytester, run, by):
    hook = """
    class Scenario(pytest.Module):
        def collect(self):
            return TESTS


    @pytest.hookimpl(tryfirst=True)
    def pytest_collect_directory(path, parent):
        if path.name == "scenario":
            made = Scenario.from_parent(parent, path=path)
            made.add_marker(pytest.mark.wave_group(by="module", no_partial_selection=True))
            return made
    """
    checks = '[Check.from_parent(self, name=name) for name in ("test_1", "test_2")]'
    hook = hook.replace("TESTS", checks if by == "module" else "[Suite.from_parent(self)]")
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, SUITE, hook, asks=""))
    pytester.makepyfile(test_n=functions("test_n"))
    pytester.mkdir("scenario")

    # pytest takes no names after the path of a directory: "directory argument cannot contain :: selection parts".
    key, note = ("scenario", "") if by == "module" else ("scenario::Suite", ", which runs the other tests there as well")
    assert_error(run("--deselect", f"{key}::test_2"), left_out(key, [f"{key}::test_2"], f"scenario{note}"))
    assert_passed(run("scenario"), 2)


@BOTH
def test_error_names_the_directory_that_a_plugin_collects_as_a_file_for_a_module_in_it(pytester, run):
    hook = """
    class Scenario(pytest.File):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.path / "test_s.py")]


    @pytest.hookimpl(tryfirst=True)
    def pytest_collect_directory(path, parent):
        return Scenario.from_parent(parent, path=path) if path.name == "scenario" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    (pytester.mkdir("scenario") / "test_s.py").write_text(module(functions("test_1", "test_2")))

    # Here as well pytest takes no names after the path of the directory.
    left, command = "scenario/test_s.py::test_2", "scenario, which runs the other tests there as well"
    assert_error(run("--deselect", left), left_out("scenario/test_s.py", [left], command))
    assert_passed(run("scenario"), 2)


@BOTH
@pytest.mark.parametrize("by", ["module", "class"])
@pytest.mark.parametrize(
    ("listed", "parent"),
    [("around", "self"), ("around", "self.parent"), ("around.collect()", "self")],
    ids=["in it", "in it, with the directory as the parent", "beside others, with it as the parent"],
)
def test_error_names_the_file_alone_where_it_is_in_another_collector_with_its_path(pytester, run, by, listed, parent):
    hook = """
    class Around(pytest.Collector):
        def collect(self):
            self.path.with_name("collected").touch()
            return [pytest.Module.from_parent(PARENT, path=self.path)]


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        made = yield
        around = Around.from_parent(parent, name=file_path.name, path=file_path)
        return made and LISTED
    """
    hook = hook.replace("PARENT", parent).replace("LISTED", listed if listed.endswith("()") else f"[{listed}]")
    methods = "class TestK:\n    def test_1(self):\n        pass\n\n    def test_2(self):\n        pass\n"
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_f"), methods, asks=ASKS.replace("module", by)))

    # pytest takes the path for the collector around the module, in which it finds no TestK: "not found".  The reports count, not
    # the parent.
    key, command, passed = "test_m.py", "test_m.py", 3
    if by == "class":
        key = "test_m.py::TestK"
        command, passed = (key, 2) if listed.endswith("()") else ("test_m.py, which runs the other tests there as well", 3)
    left = "test_m.py::TestK::test_2"
    assert_error(run("--deselect", left), left_out(key, [left], command))
    assert (pytester.path / "collected").exists()
    assert_passed(run(command.partition(",")[0]), passed)


@BOTH
def test_error_names_the_file_where_no_path_is_around_the_directories_in_whose_reports_the_group_is(pytester, run):
    hook = """
    from pathlib import Path


    class Smoke(pytest.Collector):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.config.rootpath / "test_m.py")]


    @pytest.hookimpl(tryfirst=True)
    def pytest_collect_directory(path, parent):
        if path.name == "smoke":
            return Smoke.from_parent(parent, name="smoke", path=Path("smoke"))
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_1", "test_2")))
    pytester.mkdir("smoke")

    # As on Windows for two drives: here one of the two directories has a path from the directory of the run.  No path is around
    # both, so the command has that of the file all the same.
    assert_error(run("--deselect", "test_m.py::test_2"), left_out("test_m.py", ["test_m.py::test_2"], "test_m.py"))
    assert_all_passed(run(), 4)


@BOTH
def test_error_names_the_file_of_a_module_that_a_hook_gives_in_place_of_the_file_around_it(pytester, run):
    hook = """
    class SuiteFile(pytest.File):
        def collect(self):
            return []


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        if file_path.suffix != ".suite":
            return collectors
        suite = SuiteFile.from_parent(parent, path=file_path)
        return [pytest.Module.from_parent(suite, path=file_path.with_name(name)) for name in file_path.read_text().split()]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_2")))
    (pytester.path / "all.suite").write_text("checks.py")

    # The report of the directory lists the module, so pytest finds it there by its own path, and nothing by that of the suite.
    assert_error(run("--deselect", "checks.py::test_2"), left_out("checks.py", ["checks.py::test_2"], "checks.py"))
    # For this argument pytest collects the file itself as well.
    assert_all_passed(run("checks.py"), 4)


@BOTH
def test_error_names_the_file_around_a_collector_that_a_hook_gives_in_its_place(pytester, run):
    hook = """
    class SuiteFile(pytest.File):
        def collect(self):
            return [Section.from_parent(self, name="python")]


    class Section(pytest.Collector):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.path.with_name(name)) for name in self.path.read_text().split()]


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        collectors = yield
        return SuiteFile.from_parent(parent, path=file_path).collect() if file_path.suffix == ".suite" else collectors
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_2")))
    (pytester.path / "all.suite").write_text("checks.py")

    # The report of the directory lists the collector, which has the path of the suite, so pytest finds the module by that.
    command = "all.suite, which runs the other tests there as well"
    assert_error(run("--deselect", "checks.py::test_2"), left_out("checks.py", ["checks.py::test_2"], command))
    assert_all_passed(run("all.suite"), 2)


@BOTH
def test_error_names_a_class_of_a_file_whose_module_a_hook_adds_in_that_of_another(pytester, run):
    hook = """
    def pytest_collection_modifyitems(session, items):
        if items[0].name == "test_n":
            checks = pytest.Module.from_parent(items[0].getparent(pytest.Module), path=items[0].path.with_name("checks.py"))
            items += session.genitems(checks)
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_n=functions("test_n"), checks=module(class_k(TEST_1, method("test_2")), asks=""))

    # The report of checks.py lists the class, though none lists checks.py: the names in the error begin below it.
    key = "checks.py::TestK"
    assert_error(run("test_n.py", "--deselect", f"{key}::test_2"), left_out(key, [f"{key}::test_2"], key))
    assert_passed(run(key), 2)


@BOTH
@pytest.mark.parametrize("by", ["class", "module"])
def test_what_the_collector_of_a_plugin_for_a_file_lists_of_a_module_that_it_makes_is_all_of_it(pytester, run, by):
    hook = """
    class Cells(pytest.File):
        def collect(self):
            cls = pytest.Class.from_parent(pytest.Module.from_parent(self.parent, path=self.path), name="TestK")
            return [pytest.Function.from_parent(cls, name=name) for name in ("test_1", "test_2")]


    def pytest_pycollect_makemodule(module_path, parent):
        return Cells.from_parent(parent, path=module_path)
    """
    tests = TEST_1, method("test_2"), method("test_3")
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k(*tests), asks="") if by == "class" else module(class_k(*tests, marker="")))

    # The collector has the node id of the module, so it gives the tests in place of the module, which is not collected for the check:
    # test_3, which the plugin leaves out, is no test of the run.
    assert_passed(run(), 2)
    key, hint = (KEY, "test_m.py, which runs the other tests there as well") if by == "class" else ("test_m.py", "test_m.py")
    assert_error(run("-k", "test_1"), left_out(key, [f"{KEY}::test_2"], hint))


@BOTH
def test_class_nested_in_one_of_which_a_hook_gives_the_tests_in_another_file_is_whole(pytester, run):
    nested = 'TestIn = pytest.Class.from_parent(TestK, name="TestIn")\n    '
    pytester.makeini(INI)
    pytester.makeconftest(of_another_file("TestK::test_1", "TestIn::test_2").replace("return [*made, ", f"{nested}return [*made, "))
    pytester.makepyfile(test_n=functions("test_n"), checks=module(class_k(TEST_1, inside("TestIn", method("test_2"))), asks=""))

    # TestIn has the marker of TestK, which is collected for the check and lists it, so test_2 is listed anew as well.
    assert_passed(run("test_n.py"), 3)


@BOTH
def test_class_in_a_file_and_in_the_copy_of_the_file_in_another_is_collected_once_in_each(pytester, run):
    hooks = """
    def suite(parent, path):
        return pytest.Class.from_parent(pytest.Module.from_parent(parent, path=path), name="TestSuite")


    def pytest_collect_file(file_path, parent):
        return suite(parent, file_path) if file_path.name == "all.py" else None


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name == "included":
            return pytest.Module.from_parent(collector, path=collector.path.with_name("test_a.py"))
        if name == "test_own" and isinstance(collector.parent, pytest.Directory):
            (copy,) = suite(collector.parent, collector.path.with_name("all.py")).collect()
            return [*made, pytest.Function.from_parent(pytest.Class.from_parent(copy, name="TestK"), name="test_1")]
        return made
    """
    pytester.makeini(INI)
    pytester.makeconftest(COLLECTSTART + module(hooks, asks="").removeprefix("import pytest\n"))
    source = module(class_k(TEST_1, method("test_2")), functions("test_own"), asks="")
    pytester.makepyfile(test_a=source, all="class TestSuite:\n    included = True\n")

    # The run collects test_a.py.  The hook gives a class in place of all.py, whose report lists the copy, and that of the copy the
    # class of the group.  The check finds it from there, before it would take the class of the test in the report of test_a.py.
    key = "test_a.py::TestK"
    error = f"group '{key}' of wave 'main' allows no partial selection", f"leaves out {key}::test_1, {key}::test_2: "
    assert_error(run("test_a.py"), *error)
    for process, lines in collected(pytester, run).items():
        assert lines.count(key) == 2, (process, lines)
    assert_all_passed(run(), 7)


@BOTH
def test_class_deep_in_a_file_is_collected_once_for_a_test_of_it_that_a_hook_gives_in_another_file(pytester, run):
    pytester.makeini(INI)
    hooks = """
    def below(parent, path, *names):
        node = pytest.Module.from_parent(parent, path=path)
        for name in names:
            node = pytest.Class.from_parent(node, name=name)
        return node


    def pytest_collect_file(file_path, parent):
        if file_path.name == "checks.py":
            return below(parent, file_path, "TestA")


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name != "test_n":
            return made
        cls = below(collector.parent, collector.path.with_name("checks.py"), "TestA", "TestB", "TestK")
        return [*made, pytest.Function.from_parent(cls, name="test_1")]
    """
    pytester.makeconftest(COLLECTSTART + module(hooks, asks="").removeprefix("import pytest\n"))
    inside = textwrap.indent(class_k(TEST_1, method("test_2")), "        ")
    pytester.makepyfile(checks=f"import pytest\n\n\nclass TestA:\n    class TestB:\n{inside}", test_n=functions("test_n"))

    # The hook gives a class in place of the file, so no report lists its module.  The check finds TestK from TestA on.  The
    # test in test_n.py is one of the class beside its own two.
    key, command = "checks.py::TestA::TestB::TestK", "checks.py, which runs the other tests there as well"
    assert_error(run("test_n.py"), left_out(key, [f"{key}::test_1", f"{key}::test_2"], command))
    for process, lines in collected(pytester, run).items():
        assert lines.count(key) == 1, (process, lines)
    assert_all_passed(run(), 4)


#: What a hook gives of checks.py in test_z.py, which includes it.
COPY = {"the copy": "copy", "the copy and its tests": "[copy, *copy.collect()]", "its tests in its place": "copy.collect()"}


@BOTH
@pytest.mark.parametrize("copy", list(COPY))
def test_copy_of_a_file_does_not_say_which_tests_the_file_itself_has(pytester, run, copy):
    def gives(*of_test_n: str) -> str:
        other = '\n    if name != "test_n":'
        makes = "copy = pytest.Module.from_parent(collector, path=collector.path.with_name(obj))"
        for_the_copy = f'\n    if name == "included":\n        {makes}\n        return {COPY[copy]}'
        return of_another_file(*of_test_n).replace(other, for_the_copy + other)

    pytester.makeini(INI)
    pytester.makepyfile(test_n=functions("test_n"), test_z=functions("test_own") + '\n\nincluded = "checks.py"\n')

    # The hook gives tests of checks.py in test_n.py, and a copy of it in test_z.py.  No report lists checks.py itself, and so the check
    # collects its module or its class, whether a test of the copy is selected or not, and whichever file comes first.
    pytester.makeconftest(gives("test_1"))
    pytester.makepyfile(checks=module(functions("test_1", "test_2")))
    for arguments in ("test_n.py", "test_z.py::test_own"), ("test_z.py::test_own", "test_n.py"):
        assert_error(run(*arguments), left_out("checks.py", ["checks.py::test_2"], "checks.py"))
    pytester.makeconftest(gives("TestK::test_2"))
    pytester.makepyfile(checks=module(class_k(TEST_1, method("test_2")), asks=""))
    key, others = "checks.py::TestK", ", which runs the other tests there as well"
    for arguments in ("test_n.py", "test_z.py::test_own"), ("test_n.py", "test_z.py"), ("test_z.py", "test_n.py"):
        assert_error(run(*arguments), left_out(key, [f"{key}::test_1"], f"checks.py{others}"))
    pytester.makeconftest(gives("TestK::test_1", "TestK::test_2"))
    assert_all_passed(run(), 8 if copy == "the copy and its tests" else 6)


#: Collects each file with the suffix .suite, in a collector of the class BASE: a test of its own, and checks.py after it.
SUITES = """
class Own(pytest.Item):
    def runtest(self):
        pass


class Suites(BASE):
    def collect(self):
        yield Own.from_parent(self, name="own")
        yield pytest.Module.from_parent(self, path=self.path.with_name("checks.py"))


def pytest_collect_file(file_path, parent):
    if file_path.suffix == ".suite":
        return Suites.from_parent(parent, name=file_path.name, path=file_path)
"""


@BOTH
@pytest.mark.parametrize("base", ["pytest.File", "pytest.Collector"])
def test_file_that_a_plugin_collects_in_a_file_of_its_own_as_well_is_a_copy_there(pytester, run, base):
    suites = SUITES.replace("BASE", base)
    pytester.makeini(INI)
    pytester.makepyfile(checks=module(functions("test_1", "test_2")), test_n=functions("test_n"))
    (pytester.path / "all.suite").touch()

    # The check does not collect the copy where no test of it is selected.
    pytester.makeconftest(module(suites, asks=""))
    for arguments in ("checks.py", "all.suite::own"), ("all.suite::own", "checks.py"):
        assert_passed(run(*arguments), 3)
    assert_error(run("all.suite::own", "checks.py::test_1"), left_out("checks.py", ["checks.py::test_2"], "checks.py"))
    # all.suite is no module, so there as well the pytestmark is a place of the keyword, and each of the two is checked.
    both = "checks.py", "all.suite"
    assert_all_passed(run(*both), 5)
    for one in "suite", "not suite":
        assert_error(run(*both, "-k", f"{one} or test_1"), "group 'checks.py' of wave 'main'", "leaves out checks.py::test_2: ")
    # Nor does the copy say which tests the file itself has, of which a hook gives one in test_n.py.
    pytester.makeconftest(of_another_file("TestK::test_1") + suites)
    pytester.makepyfile(checks=module(class_k(TEST_1, method("test_2")), asks=""))
    key, command = "checks.py::TestK", "checks.py, which runs the other tests there as well"
    assert_error(run("test_n.py", "all.suite"), left_out(key, [f"{key}::test_2"], command))


@BOTH
@pytest.mark.parametrize("by", ["module", "class"])
def test_test_in_another_object_of_a_copy_of_a_file_is_run_by_the_names_of_the_copy(pytester, run, by):
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name in ("test_moved", "TestK"):
            copy = pytest.Module.from_parent(collector.parent, path=collector.path)
            assert copy.obj
            return (Own if name == "test_moved" else pytest.Class).from_parent(copy, name=name.removeprefix("test_"))
    """
    of_class = module(class_k(TEST_1, method("test_2")), asks="")
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITES.replace("BASE", "pytest.File"), hook, asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_moved")) if by == "module" else of_class)
    (pytester.path / "all.suite").touch()

    # The report of the copy lists the test, or the class, whose module is another object of the copy.
    key, left = ("checks.py", "checks.py::moved") if by == "module" else ("checks.py::TestK", "checks.py::TestK::test_2")
    assert_error(run("all.suite", "-k", "test_1"), left_out(key, [left], f"all.suite::{key}"))
    assert_passed(run(f"all.suite::{key}"), 2)


@BOTH
@pytest.mark.parametrize(
    "suite",
    [
        'Smoke.from_parent(items[-1].getparent(pytest.Module), name="smoke")',
        'SmokeFile.from_parent(items[-1].getparent(pytest.Directory), path=session.config.rootpath / "smoke.txt")',
        'SmokeModule.from_parent(items[-1].getparent(pytest.Directory), path=session.config.rootpath / "smoke.txt")',
    ],
    ids=["in the module of another test", "of a file", "of a file, as a module"],
)
def test_error_names_a_file_itself_that_a_hook_adds_in_a_collector_that_no_report_lists(pytester, run, suite):
    hook = f"""
    class Smoke(pytest.Collector):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.config.rootpath / "checks.py")]


    class SmokeFile(Smoke, pytest.File):
        pass


    class SmokeModule(Smoke, pytest.Module):
        pass


    def pytest_collection_modifyitems(session, items):
        if not session.config.option.file_or_dir:
            items += session.genitems({suite})
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_n=functions("test_n"), checks=module(class_k(TEST_1, method("test_2")), asks=""))
    (pytester.path / "smoke.txt").touch()

    # As the smoke tests of a file that the run does not collect.  By the path of test_n.py, or of smoke.txt, pytest does not find them.
    key = "checks.py::TestK"
    assert_passed(run(), 3)
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], key))
    assert_passed(run(key), 2)


@BOTH
def test_error_names_a_file_that_includes_the_module_in_a_directory_with_a_collector_of_its_own(pytester, run):
    hook = """
    class Suites(pytest.File):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.path.with_name("checks.py"))]


    class Folder(pytest.Collector):
        def collect(self):
            return [Suites.from_parent(self, path=path) for path in sorted(self.path.glob("*.suite"))]


    @pytest.hookimpl(tryfirst=True)
    def pytest_collect_directory(path, parent):
        return Folder.from_parent(parent, name=path.name, path=path) if path.name == "inner" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    inner = pytester.mkdir("inner")
    (inner / "all.suite").touch()
    (inner / "checks.py").write_text(module(functions("test_1", "test_2")))

    key, command = "inner/checks.py", "inner/all.suite::checks.py"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], command))
    assert_passed(run(command), 2)


@BOTH
def test_error_names_a_file_of_a_plugin_in_the_first_of_two_that_include_it(pytester, run):
    hook = """
    class Part(pytest.File):
        def collect(self):
            return [Suite.from_parent(self)]


    class Suites(pytest.File):
        def collect(self):
            return [Part.from_parent(self, path=self.path.with_name("common.part"))]


    def pytest_collect_file(file_path, parent):
        return Suites.from_parent(parent, path=file_path) if file_path.suffix == ".suite" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE, hook, asks=""))
    for name in "a.suite", "b.suite", "common.part":
        (pytester.path / name).touch()

    # pytest collects no common.part by its path.
    key, command = "common.part::Suite", "a.suite::common.part::Suite"
    assert_error(run("--deselect", f"{key}::test_2"), left_out(key, [f"{key}::test_2"], command))
    second = "b.suite::common.part::Suite"
    assert_error(run(command, f"{second}::test_1"), left_out(key, [f"{key}::test_2"], second))
    assert_passed(run(command), 2)


@BOTH
@pytest.mark.parametrize("inside", ["the module", "a file of a plugin with the module"])
def test_error_names_the_file_alone_in_a_collector_with_its_path_and_a_name_of_its_own(pytester, run, inside):
    hook = """
    class Suites(pytest.File):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.path.with_name("checks.py"))]


    class Around(pytest.Collector):
        def collect(self):
            return [(Suites if self.path.suffix == ".suite" else pytest.Module).from_parent(self, path=self.path)]


    @pytest.hookimpl(wrapper=True)
    def pytest_collect_file(file_path, parent):
        made = yield
        return [Around.from_parent(parent, name="around", path=file_path)] if made or file_path.suffix == ".suite" else made
    """
    name, path = ("test_m.py", "test_m.py") if inside == "the module" else ("checks.py", "all.suite")
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    (pytester.path / path).touch()
    (pytester.path / name).write_text(module(functions("test_f"), class_k(TEST_1, method("test_2")), asks=""))

    # By the path pytest finds the collector around the file, and the names after it would be below that one.
    key, command = f"{name}::TestK", f"{path}, which runs the other tests there as well"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], command))
    assert_passed(run(path), 3)


@BOTH
def test_file_in_a_copy_of_another_is_run_by_the_names_below_the_file_around_both(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(INCLUDES + module(SUITES.replace("BASE", "pytest.File"), asks=""))
    pytester.makepyfile(checks='included = "more.py"', more=module(class_k(TEST_1, method("test_2")), asks=""))
    (pytester.path / "all.suite").touch()

    # The report of the copy of checks.py lists the class's file, and that of all.suite the copy.
    key, command = "more.py::TestK", "all.suite::checks.py::more.py::TestK"
    assert_error(run("all.suite", "-k", "test_1"), left_out(key, [f"{key}::test_2"], command))
    assert_passed(run(command), 2)


@BOTH
def test_files_in_a_directory_that_a_plugin_collects_with_a_collector_of_its_own_are_told_apart(pytester, run):
    hook = """
    class Folder(pytest.Collector):
        def collect(self):
            self.path.with_name("collected").touch()
            return [pytest.Module.from_parent(self, path=path) for path in sorted(self.path.glob("test_*.py"))]


    @pytest.hookimpl(tryfirst=True)
    def pytest_collect_directory(path, parent):
        return Folder.from_parent(parent, name=path.name, path=path) if path.name == "inner" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(INCLUDES.removeprefix("\nimport pytest\n"), hook, asks=""))
    inner = pytester.mkdir("inner")
    (inner / "test_a.py").write_text(module(functions("test_own"), INCLUDED["in the module"], asks=""))
    (inner / "test_b.py").write_text(module(functions("test_1", "test_2")))

    # pytest_collect_directory may give a collector that is no pytest.Directory.
    assert_passed(run("inner/test_a.py::test_own", "inner/test_b.py"), 3)
    assert (pytester.path / "collected").exists()
    # There is a copy of test_b.py in test_a.py.
    assert_passed(run("--no-waves", "inner/test_a.py"), 3)


@BOTH
def test_files_in_an_archive_that_a_plugin_collects_as_a_directory_are_told_apart(pytester, run):
    hook = """
    class Archive(pytest.Directory):
        def collect(self):
            return [pytest.Module.from_parent(self, path=self.path.with_name(name)) for name in ("own.py", "checks.py")]


    def pytest_collect_file(file_path, parent):
        return Archive.from_parent(parent, path=file_path) if file_path.suffix == ".archive" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(INCLUDES.removeprefix("\nimport pytest\n"), hook, asks=""))
    pytester.makepyfile(own=module(functions("test_own"), 'included = "checks.py"\n', asks=""))
    pytester.makepyfile(checks=module(functions("test_1", "test_2")))
    (pytester.path / "tests.archive").touch()

    # The path of a pytest.Directory need not be that of a directory.  No test is selected in the copy of checks.py in own.py.
    assert_passed(run("-k", "test_own or not own"), 3)


@BOTH
def test_what_a_hook_gives_in_a_copy_of_a_file_of_the_file_itself_counts_there(pytester, run):
    def gives(where: str, *what: str) -> str:
        return module(
            f"""
            @pytest.hookimpl(wrapper=True)
            def pytest_pycollect_makeitem(collector, name, obj):
                made = yield
                if name == "included":
                    return pytest.Module.from_parent(collector, path=collector.path.with_name(obj))
                around = collector.getparent(pytest.Module)
                if name == {where!r} and around.name == "checks.py" and around.parent.name == "test_z.py":
                    itself = pytest.Module.from_parent(collector.getparent(pytest.Directory), path=collector.path)
                    cls = pytest.Class.from_parent(itself, name="TestK")
                    cls.add_marker("given")
                    test_1, test_2 = (pytest.Function.from_parent(cls, name=name) for name in ("test_1", "test_2"))
                    return [{", ".join(what)}]
                return made
            """,
            asks="",
        )

    pytester.makeini(INI + "markers =\n    given\n")
    pytester.makepyfile(test_z=functions("test_own") + '\n\nincluded = "checks.py"\n')
    pytester.makepyfile(checks=module(class_k(TEST_1, method("test_2")), asks=""))
    key, command = "checks.py::TestK", "checks.py, which runs the other tests there as well"
    # In place of the class in the copy: that says nothing of the class in the file itself, which the check collects.
    pytester.makeconftest(gives("TestK", "test_1"))
    assert_error(run("test_z.py"), left_out(key, [f"{key}::test_2"], command))
    pytester.makeconftest(gives("TestK", "test_1", "test_2"))
    assert_passed(run("test_z.py"), 3)
    # In the report of the class in the copy: the test is one of the class in the file itself, also where none of the copy is selected.
    pytester.makeconftest(gives("test_2", "*made", "test_1"))
    assert_all_passed(run("test_z.py", "checks.py"), 6)
    itself = "test_z.py", "checks.py", "-k", "test_own or not test_z"
    assert_all_passed(run(*itself), 4)
    assert_error(run(*itself, "-m", "not given"), left_out(key, [f"{key}::test_1"], command))


@BOTH
def test_class_of_which_a_hook_adds_a_test_is_checked_beside_a_copy_of_its_file(pytester, run):
    hook = """
    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name == "included":
            return pytest.Module.from_parent(collector, path=collector.path.with_name(obj))
        if name == "TestK":
            return made.collect() if isinstance(collector.parent, pytest.Module) else []
        return made


    def pytest_collection_modifyitems(config, items):
        itself = pytest.Module.from_parent(items[0].getparent(pytest.Directory), path=items[0].path.with_name("checks.py"))
        cls = pytest.Class.from_parent(itself, name="TestK")
        names = ["test_1"] if config.getoption("keyword") else ["test_1", "test_2"]
        items += [pytest.Function.from_parent(cls, name=name) for name in names]
    """
    pytester.makeini(INI)
    pytester.makepyfile(test_z=functions("test_own") + '\n\nincluded = "checks.py"\n')
    pytester.makepyfile(checks=module(functions("test_f"), class_k(TEST_1, method("test_2")), asks=""))

    # The report of checks.py leaves the class out.  In the copy in test_z.py the hook gives the tests of the class in its place.
    # With -k, it adds only one of the two.
    pytester.makeconftest(module(hook, asks=""))
    error = left_out("checks.py::TestK", ["checks.py::TestK::test_2"], "checks.py, which runs the other tests there as well")
    for arguments in ("checks.py", "test_z.py"), ("test_z.py", "checks.py"):
        assert_error(run(*arguments, "-k", "test"), error)
    assert_all_passed(run("checks.py", "test_z.py"), 7)
    assert_passed(run("checks.py"), 3)


#: Hooks that add the tests of a module or of a class that no report lists.
ADDED = {
    "a module": """
    def pytest_collection_modifyitems(session, items):
        module = pytest.Module.from_parent(session, path=session.path / "checks.py")
        items += [pytest.Function.from_parent(module, name=name) for name in ("test_1", "test_2")]
    """,
    "a class of the module": """
    def pytest_collection_modifyitems(items):
        cls = pytest.Class.from_parent(items[0].getparent(pytest.Module), name="Added")
        items += [pytest.Function.from_parent(cls, name=name) for name in ("test_1", "test_2")]
    """,
}


@BOTH
@pytest.mark.parametrize("what", list(ADDED))
def test_tests_of_one_node_id_are_told_apart_beside_what_no_report_lists(pytester, run, what):
    pytester.makeini(INI + "markers =\n    out\n    x\n")
    pytester.makeconftest(module(ADDED[what], asks=""))
    parametrized = """
    @pytest.mark.parametrize("second", ["z", pytest.param("y-z", marks=pytest.mark.out)])
    @pytest.mark.parametrize("first", ["x-y", pytest.param("x", marks=pytest.mark.x)])
    def test_p(first, second):
        pass
    """
    added = inside("Added", TEST_1, method("test_2"), marker=CLASS_ASKS)
    pytester.makepyfile(checks=module(functions("test_1", "test_2")), test_p=module(parametrized, added))

    # The tests that the hook adds count by their node ids, since checks.py or the class is collected for the check.  The others of
    # test_p.py do not: x-y with z and x with y-z have one node id.
    assert_all_passed(run(), 6)
    assert_error(run("-m", "not (x and out)"), left_out("test_p.py", ["test_p.py::test_p[x-y-z]"], "test_p.py"))


@BOTH
def test_two_objects_of_a_test_that_a_hook_gives_in_another_file_count_for_one_with_its_node_id(pytester, run):
    hook = """
    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name != "test_n":
            return made
        tests = pytest.Module.from_parent(collector.parent, path=collector.path.with_name("checks.py")).collect()
        return [*made, *(test for test in tests if test.callspec.params not in LEAVES_OUT)]
    """
    parametrized = """
    @pytest.mark.parametrize("second", ["z", "y-z"])
    @pytest.mark.parametrize("first", ["x-y", "x"])
    def test_p(first, second):
        pass
    """
    pytester.makeini(INI)
    pytester.makepyfile(checks=module(parametrized), test_n=functions("test_n"))

    # Two cases have one node id, x-y with z, and x with y-z, which the hook leaves out.  With --keep-duplicates, the two
    # arguments make two objects of each test.
    twice = "--keep-duplicates", "test_n.py", "test_n.py"
    pytester.makeconftest(module(hook.replace("LEAVES_OUT", '[{"first": "x", "second": "y-z"}]'), asks=""))
    for arguments in ("test_n.py",), twice:
        assert_error(run(*arguments), left_out("checks.py", ["checks.py::test_p[x-y-z]"], "checks.py"))
    pytester.makeconftest(module(hook.replace("LEAVES_OUT", "[]"), asks=""))
    assert_all_passed(run(*twice), 10)


@BOTH
def test_class_that_a_hook_gives_in_another_file_is_whole_beside_the_module_that_is_collected_for_the_check(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(of_another_file("test_1", "TestK"))
    pytester.makepyfile(
        test_n=functions("test_n"), checks=module(f"@{ASKS}\n{functions('test_1')}", class_k(TEST_1, method("test_2")), asks="")
    )

    # The module and the class ask, each for its own group.  The report of the module lists the class anew.
    assert_passed(run(), 4)
    error = "group 'checks.py::TestK' of wave 'main'", "leaves out checks.py::TestK::test_2:"
    assert_error(run("--deselect", "checks.py::TestK::test_2"), *error)
    pytester.makeconftest(of_another_file("TestK"))
    pytester.makepyfile(checks=module(functions("test_1"), class_k(TEST_1, marker="")))
    assert_error(run(), left_out("checks.py", ["checks.py::test_1"], "checks.py"))


@BOTH
def test_class_that_its_module_does_not_list_has_the_tests_that_a_hook_gives_of_it_in_another_file(pytester, run):
    moves = '    made = yield\n    if name == "TestK":\n        return []\n'
    gives = of_another_file("TestK::test_1").replace("checks.py", "test_m.py").replace("    made = yield\n", moves)
    pytester.makeini(INI)
    pytester.makeconftest(gives + "\n\ndef pytest_collection_modifyitems(items):\n    items.reverse()\n")
    pytester.makepyfile(test_m=module(functions("test_f"), class_k(TEST_1, method("test_2")), asks=""), test_n=functions("test_n"))

    # The report of test_m.py leaves the class out, and pytest runs no other test of it, whether it collects test_m.py or not.  By
    # the names of the modules, no report lists test_m.py.
    assert_passed(run(), 3)
    assert_passed(run("--doctest-modules"), 3)
    assert_passed(run("test_n.py"), 2)
    assert_passed(run("-o", "pythonpath=.", "--pyargs", "test_m", "test_n"), 3)
    # Here the hook gives the test twice, each time with a class of its own, and the last selected test is the first of the two.
    assert_all_passed(run("--keep-duplicates", "test_m.py", "test_n.py", "test_n.py"), 5)


@BOTH
def test_class_that_its_module_does_not_list_has_the_tests_given_of_it_where_a_plugin_collects_the_file_after_the_module(pytester, run):
    moves = '    made = yield\n    if name == "TestK":\n        return []\n'
    gives = of_another_file("TestK::test_1").replace("checks.py", "test_m.py").replace("    made = yield\n", moves)
    notes = """
    class Notes(pytest.File):
        def collect(self):
            self.config.rootpath.joinpath("noted").touch()
            return []


    @pytest.hookimpl(trylast=True)
    def pytest_collect_file(file_path, parent):
        return Notes.from_parent(parent, path=file_path) if file_path.name == "test_m.py" else None
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(gives, notes, asks=""))
    pytester.makepyfile(test_m=module(functions("test_f"), class_k(TEST_1, method("test_2")), asks=""), test_n=functions("test_n"))

    # The collector of the plugin has the node id of the module and reports after it.  Doctests, above, report before it.
    assert_passed(run(), 3)
    assert (pytester.path / "noted").exists()


@BOTH
def test_class_that_its_module_does_not_list_has_the_tests_that_a_hook_gives_of_it_beside_a_copy_of_the_file(pytester, run):
    moves = """
    made = yield
    if name == "included":
        return pytest.Module.from_parent(collector, path=collector.path.with_name(obj))
    if name == "TestK":
        return made.collect() if isinstance(collector.parent, pytest.Module) else []
"""
    pytester.makeini(INI)
    pytester.makeconftest(of_another_file("TestK::test_1").replace("\n    made = yield\n", moves))
    pytester.makepyfile(checks=module(functions("test_f"), class_k(TEST_1, method("test_2")), asks=""), test_n=functions("test_n"))
    pytester.makepyfile(test_z=functions("test_own") + '\n\nincluded = "checks.py"\n')

    # The report of checks.py leaves the class out, and that of its copy in test_z.py has both tests of the class in its place.
    assert_all_passed(run("checks.py", "test_n.py", "test_z.py"), 7)
    assert_all_passed(run("test_z.py", "checks.py", "test_n.py"), 7)


@BOTH
def test_class_that_its_module_in_another_directory_does_not_list_has_the_tests_that_a_hook_gives_of_it(pytester, run):
    hook = """
    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name == "TestK":
            return []
        if name != "test_n":
            return made
        module = pytest.Module.from_parent(collector.parent, path=collector.path.parent / "sub" / "test_m.py")
        return [*made, pytest.Function.from_parent(pytest.Class.from_parent(module, name="TestK"), name="test_1")]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_n=functions("test_n"))
    (pytester.mkdir("sub") / "test_m.py").write_text(module(functions("test_f"), class_k(TEST_1, method("test_2")), asks=""))

    # The hook makes the module below its own directory, and the report of the directory sub lists the other object of it, whose own
    # report leaves the class out.
    assert_passed(run(), 3)


@BOTH
def test_class_in_a_block_that_its_module_leaves_out_has_the_tests_that_a_hook_gives_of_it_in_another_file(pytester, run):
    hook = """
    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name == "describe_x":
            return []
        if name != "test_n":
            return made
        module = pytest.Module.from_parent(collector.parent, path=collector.path.with_name("test_m.py"))
        TestK = pytest.Class.from_parent(Block.from_parent(module, module.obj.describe_x), name="TestK")
        return [*made, pytest.Function.from_parent(TestK, name="test_1")]
    """
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE.replace("def pytest_pycollect_makeitem", "def blocks") + module(hook, asks=""))
    source = module(functions("test_f"), block("describe_x", class_k(TEST_1, method("test_2"))), asks="")
    pytester.makepyfile(test_m=source, test_n=functions("test_n"))

    # The report of test_m.py leaves the block out, so the test that the hook gives is all of the class.  The block is a pytest.File,
    # but not the file of the class.
    assert_passed(run(), 3)


@BOTH
def test_module_of_a_type_that_a_hook_makes_at_each_call_is_told_by_the_names_of_the_type(pytester, run):
    hook = """
    def pytest_pycollect_makemodule(module_path, parent):
        class Module(pytest.Module):
            pass

        return Module.from_parent(parent, path=module_path)


    @pytest.hookimpl(wrapper=True)
    def pytest_pycollect_makeitem(collector, name, obj):
        made = yield
        if name == "TestK":
            return []
        if name != "test_n":
            return made
        checks = pytest_pycollect_makemodule(collector.path.with_name("test_m.py"), collector.parent)
        return [*made, pytest.Function.from_parent(pytest.Class.from_parent(checks, name="TestK"), name="test_1")]
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(functions("test_f"), class_k(TEST_1, method("test_2")), asks=""), test_n=functions("test_n"))

    # The report of test_m.py leaves the class out, so the test that the hook gives is all of it.
    assert_passed(run(), 3)


@BOTH
def test_test_that_a_hook_leaves_out_of_a_class_with_the_node_id_of_another_counts(pytester, run):
    pytester.makeini(INI)
    # With -k, the hook leaves out one test of the other class.
    leaves_out = 'extend(AGAIN[1:] if config.getoption("keyword") else AGAIN)'
    hook = BACKEND_BEFORE_THE_END.replace("(items):", "(config, items):").replace("extend(AGAIN)", leaves_out)
    pytester.makeconftest(hook)
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("test_2")), asks=""))

    # pytest is not told of it, but the other test of that class is in the run.
    error = left_out(KEY, [f"{KEY}::test_1"], "test_m.py, which runs the other tests there as well")
    assert_error(run("-k", "test_1 or test_2"), error)
    assert_all_passed(run("test_m.py"), 4)


#: Drops the doctests without telling pytest of it, and gives a module that exits a report.
DROPS_THE_DOCTESTS = """
import pytest


class Reports:
    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_make_collect_report(self, collector):
        try:
            return (yield)
        except SystemExit:
            return pytest.CollectReport(collector.nodeid, "skipped", (__file__, 1, "it exits"), [])


def pytest_configure(config):
    config.pluginmanager.register(Reports())


def pytest_collection_modifyitems(config, items):
    if not config.getoption("keyword"):
        items[:] = [item for item in items if isinstance(item, pytest.Function)]
"""


@BOTH
def test_doctests_of_a_module_that_no_report_lists_count_where_none_of_them_is_selected(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DROPS_THE_DOCTESTS)
    lib = pytester.mkdir("lib")
    (lib / "checks.py").write_text('"""The checks.\n\n>>> 1 + 1\n2\n"""\n\n' + module(functions("test_1", "test_2")))
    (lib / "exits.py").write_text("raise SystemExit(1)\n")
    arguments = "-o", "pythonpath=lib", "--doctest-modules", "--pyargs"

    # Two files with one node id.  The arguments leave the doctest out, so it is not among the deselected tests.
    key = "lib/checks.py"
    assert_all_passed(run(*arguments, "checks", "-k", "checks"), 3)
    error = left_out(key, [f"{key}::checks"])
    assert_error(run(*arguments, "checks::test_1", "checks::test_2"), error)
    # Nor is it where the hook drops it, also after a module whose collection ended with an exception.
    assert_error(run(*arguments, "checks"), error)
    assert_error(run(*arguments, "exits", "checks"), error)


def test_doctests_of_a_module_that_no_report_lists_count_in_a_later_collection_of_the_session(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DROPS_THE_DOCTESTS + MODULE_THEN_ARGUMENTS.replace("test_m.py", "other"))
    lib = pytester.mkdir("lib")
    (lib / "other.py").write_text(functions("test_other"))
    (lib / "checks.py").write_text('"""The checks.\n\n>>> 1 + 1\n2\n"""\n\n' + module(functions("test_1")))

    # Sequentially: a worker that ends a collection more than once sends its test list again (open item 26).
    result = run("-o", "pythonpath=lib", "--doctest-modules", "--pyargs", "checks")
    assert_error(result, left_out("lib/checks.py", ["lib/checks.py::checks"]))
    assert (pytester.path / "again").exists()


@BOTH
def test_doctest_that_is_left_out_beside_a_test_with_its_node_id_counts(pytester, run):
    pytester.makeini("[pytest]\nwaves = main other\nwaves_default = main\nmarkers = out\n")
    docstring = '"""The login.\n\n>>> 1 + 1\n2\n"""\n\n'
    pytester.makepyfile(
        test_login=docstring + module(OUT + functions("test_login")),
        test_later=docstring + module('@pytest.mark.wave("other")\n' + OUT + functions("test_later")),
    )

    # The doctest of the docstring has the name of the module, and so has the function.
    test = "test_login.py::test_login"
    out = ("-m", "out")
    assert_error(run("--doctest-modules", "test_login.py", *out), left_out("test_login.py", [test], "test_login.py"))
    # So it is where no report lists the module and its doctests, two files with one node id.
    result = run("--doctest-modules", "--pyargs", "test_login::test_login", *out, "-o", "pythonpath=.")
    assert_error(result, left_out("test_login.py", [test], "test_login.py"))
    result = run("--doctest-modules", "test_login.py")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert ", ".join(result.outcomes.values()) == "passed, passed", result.outcomes
    # In another wave than the doctest, the function is the whole of its group.
    assert_passed(run("--doctest-modules", "test_later.py", *out), 1)


@BOTH
def test_class_with_the_node_id_of_a_doctest_is_checked_with_its_own_tests(pytester, run):
    pytester.makeini(INI + "python_classes = test_*\n")
    docstring = '"""The module.\n\n>>> 1 + 1\n2\n"""\n\n'
    pytester.makepyfile(test_m=docstring + module(class_k(TEST_1, method("test_2")).replace("TestK", "test_m"), asks=""))

    # The doctest of the docstring has the name of the module, and so has the class.
    key = "test_m.py::test_m"
    assert_all_passed(run("--doctest-modules"), 3)
    assert_error(run("--doctest-modules", "--deselect", f"{key}::test_2"), left_out(key, [f"{key}::test_2"], key))
    assert_all_passed(run("--doctest-modules", key), 3)


@BOTH
def test_module_that_one_report_lists_after_its_doctests_and_one_alone_is_one(pytester, run):
    pytester.makeini(INI)
    docstring = '"""The module.\n\n>>> 1 + 1\n2\n"""\n\n'
    pytester.makepyfile(test_m=docstring + module(functions("test_a", "test_b")))

    # The name of the module makes one object of it, and its path another.  The report of the directory lists that one after the
    # doctests of the module, which have the node id of the module.
    by_name = "--doctest-modules", "--pyargs", "-o", "pythonpath=.", "test_m::test_m", "test_m::test_a"
    assert_passed(run(*by_name, "test_m.py::test_b"), 3)
    assert_error(run(*by_name), left_out("test_m.py", ["test_m.py::test_b"], "test_m.py"))


@pytest.mark.parametrize("run", ["parallel"], indirect=True)
def test_tests_whose_node_ids_pytest_xdist_changes_are_told_apart_as_well(pytester, run):
    pytester.makeini(INI + "markers =\n    out\n    x\n")
    parametrized = """
    @pytest.mark.xdist_group("g")
    @pytest.mark.parametrize("second", [pytest.param("z", marks=pytest.mark.out), "y-z"])
    @pytest.mark.parametrize("first", [pytest.param("x-y", marks=pytest.mark.x), "x"])
    def test_p(first, second):
        pass
    """
    grouped = '@pytest.mark.xdist_group("g")\n'
    pytester.makepyfile(test_m=module(grouped + functions("test_a"), grouped + functions("test_b")), test_p=module(parametrized))

    # With --dist loadgroup and a pytest before 9.2, pytest-xdist 3.8.0 adds "@g" to the node ids of the tests that the arguments
    # name (open item 9).  With --keep-duplicates, the two arguments make two objects of the module, and the test_b of the first,
    # which none of them names, keeps its node id, while that of the second is selected: the selection is whole.
    result = run("--dist", "loadgroup", "--keep-duplicates", "test_m.py::test_a", "test_m.py")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert ", ".join(result.outcomes.values()) == "passed, passed, passed", result.outcomes
    # Two cases of one function with one node id: x with y-z, and x-y with z, which is left out.
    result = run("--dist", "loadgroup", "-m", "not (x and out)", "test_p.py")
    assert_error(result, "group 'test_p.py' of wave 'main' allows no partial selection", "leaves out test_p.py::test_p[x-y-z]")


def in_a_block(*tests: str, marker: str = CLASS_ASKS) -> str:
    """A block describe_x with a class TestK, which pytest collects there for its __test__."""
    return block("describe_x", class_k("__test__ = True", *tests, marker=marker))


@BOTH
def test_classes_of_one_name_in_blocks_of_one_name_are_one_group(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    pytester.makepyfile(
        test_m=module(of_one_name(in_a_block(method("test_1")), in_a_block(method("test_2"))), asks=""),
        test_n=module(of_one_name(in_a_block(method("test_1"), marker=BY_CLASS), in_a_block(method("test_2"))), asks=""),
        test_o=module(of_one_name(in_a_block(method("test_1")), in_a_block(method("test_2"), marker=BY_CLASS)), asks=""),
    )

    key = "test_m.py::describe_x::TestK"
    for selection in ("test_m.py", "-k", "test_1"), (f"{key}::test_1",):
        assert_error(run(*selection), left_out(key, [f"{key}::test_2"], key))
    assert_error(run("test_m.py", "-k", "test_2"), left_out(key, [f"{key}::test_1"], key))
    assert_passed(run(key), 2)
    # Only the class with the test that is not selected asks, the second of the two and the first.
    key = "test_n.py::describe_x::TestK"
    assert_error(run("test_n.py", "-k", "test_1"), disagree(f"{key}::test_2", f"{key}::test_1", key))
    key = "test_o.py::describe_x::TestK"
    assert_error(run("test_o.py", "-k", "test_2"), disagree(f"{key}::test_1", f"{key}::test_2", key))


@BOTH
def test_every_one_of_several_classes_that_are_one_group_counts(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    tests = [(method("test_1"), method("test_2")), (method("test_3"), method("test_4")), (method("test_5"),)]
    only_the_second = zip(tests, (BY_CLASS, CLASS_ASKS, BY_CLASS))
    pytester.makepyfile(
        test_m=module(of_one_name(*(in_a_block(*methods) for methods in tests)), asks=""),
        test_n=module(of_one_name(*(in_a_block(*methods, marker=marker) for methods, marker in only_the_second)), asks=""),
    )

    # The tests left out are those of each class, in the order of the collection, wherever the selected one stands.
    key = "test_m.py::describe_x::TestK"
    for number in 1, 3, 5:
        others = [f"{key}::test_{n}" for n in range(1, 6) if n != number]
        assert_error(run("test_m.py", "-k", f"test_{number}"), left_out(key, others, key))
    # What asks is looked for in each.
    key = "test_n.py::describe_x::TestK"
    for number, without in (1, 1), (3, 1), (5, 5):
        assert_error(run("test_n.py", "-k", f"test_{number}"), disagree(f"{key}::test_3", f"{key}::test_{without}", key))


@BOTH
def test_class_in_a_block_of_one_name_that_only_the_later_object_of_its_module_lists_is_read_for_what_asks(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    first = block("describe_x", IT_WORKS, class_k("__test__ = True", method("test_1"), marker=BY_CLASS))
    pytester.makepyfile(test_m=module(of_one_name(first, in_a_block(method("test_2"))), asks=""), test_n=functions("test_n"))

    # pytest makes two objects of test_m.py, and of the second it collects the classes of neither block.
    key = "test_m.py::describe_x::TestK"
    result = run(f"{key}::test_1", "test_n.py", "test_m.py::describe_x::it_works")
    assert_error(result, disagree(f"{key}::test_2", f"{key}::test_1", key))


@BOTH
def test_classes_of_two_types_in_blocks_of_one_name_are_one_group(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    unit = class_k(method("test_1")).replace("class TestK:", "class TestK(unittest.TestCase):")
    pytester.makepyfile(test_m="import unittest\n" + module(of_one_name(block("describe_x", unit), in_a_block(method("test_2"))), asks=""))

    # pytest makes a pytest.Class of a type of its own for a unittest.TestCase.
    key = "test_m.py::describe_x::TestK"
    for name, other in ("test_1", "test_2"), ("test_2", "test_1"):
        assert_error(run("-k", name), left_out(key, [f"{key}::{other}"], key))


def test_classes_of_one_group_are_checked_with_their_last_objects(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE + NUMBERED + MODULE_THEN_ARGUMENTS)
    numbered = (in_a_block(f"def {name}(self, number):\n    pass\n") for name in ("test_1", "test_2"))
    pytester.makepyfile(test_m=module(of_one_name(*numbered), asks=""))

    # As test_class_is_checked_with_the_object_that_holds_the_selected_test: the objects of the first collection, whose tests have
    # other node ids, do not count, that of the class with the selected test and that of the other class.
    key = "test_m.py::describe_x::TestK"
    result = run("test_m.py")
    assert_passed(result, 2)
    assert set(result.outcomes) == {f"{key}::test_1[2]", f"{key}::test_2[2]"}
    # Of the class that has no selected test, the test left out is that of its last object.
    assert_error(run(f"{key}::test_1[2]"), left_out(key, [f"{key}::test_2[2]"], key))


@BOTH
def test_classes_with_one_node_id_and_two_names_are_one_group_where_a_run_names_one_of_them(pytester, run):
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        if name.startswith("Test"):
            return pytest.Class.from_parent(collector, name=name, nodeid=f"{collector.nodeid}::Both")
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    last = class_k(method("test_2")).replace("TestK", "TestLast")
    pytester.makepyfile(test_m=module(class_k(TEST_1), last, asks=""))

    # pytest collects the class that the run names.  The path alone runs both.
    key, command = "test_m.py::Both", "test_m.py, which runs the other tests there as well"
    assert_error(run("test_m.py::TestK"), left_out(key, [f"{key}::test_2"], command))
    assert_error(run("test_m.py::TestLast"), left_out(key, [f"{key}::test_1"], command))
    assert_passed(run("test_m.py"), 2)


@BOTH
@pytest.mark.parametrize(
    "where", ["directly in it", "in three such collectors in it", "in three in a collector with the node id of the class"]
)
def test_class_in_a_collector_with_the_node_id_of_the_one_around_it_that_a_run_does_not_name(pytester, run, where):
    source, _, key, _, command = SHARED["a class in each of two collectors with the node id of the class around them"]
    conftest = SHARES_A_NODE_ID
    if where != "directly in it":
        inner = 'Block.from_parent(self, name="inner", nodeid=self.parent.nodeid) if len(self.listchain()) < 8 else Suite.from_parent(self)'
        conftest = conftest.replace("yield Suite.from_parent(self)", f"yield {inner}")
    if where.endswith("of the class"):
        conftest = conftest.replace("name=name, nodeid=collector.nodeid)", 'name=name, nodeid=f"{collector.nodeid}::Suite")')
    pytester.makeini(INI)
    pytester.makeconftest(module(conftest, asks=""))
    pytester.makepyfile(test_m=module(source, asks=""))

    # pytest collects the block that the run names.  The other one has the node id of a collector around the class of the selected
    # tests, or that of the class, and holds a class of the group, or another such collector, which is collected as well.
    error = left_out(key, [f"{key}::test_1", f"{key}::test_2"], command)
    for name in "block_1", "block_2":
        assert_error(run(f"test_m.py::TestOuter::{name}"), error)


@BOTH
@pytest.mark.parametrize("files", [("test_m.py", "test_m.py"), ("test_m.py", "test_n.py")], ids=["one file", "two files"])
def test_what_is_around_each_of_two_selected_classes_is_collected_for_the_check(pytester, run, files):
    # Each of the four blocks holds a class of the one group, whose test has the name of what is around the class.
    suite = SUITE.replace('name="Suite",', 'name="Suite", nodeid="suite",')
    suite = suite.replace('("test_1", "test_2")', '[f"{self.parent.parent.name}_{self.parent.name}"]')
    blocks = "    def block_1(self):\n        pass\n\n    def block_2(self):\n        pass\n"
    pytester.makeini(INI)
    pytester.makeconftest(module(suite + SHARES_A_NODE_ID.removeprefix(SUITE), asks=""))
    classes = f"class TestA:\n{blocks}", f"class TestB:\n{blocks}"
    for file in files:
        (pytester.path / file).write_text(module(*(cls for name, cls in zip(files, classes) if name == file), asks=""))

    # The command, for one file, is a recorded limit where they are in two.
    error = "group 'suite' of wave 'main' allows no partial selection", "leaves out suite::TestA_block_2, suite::TestB_block_2:"
    assert_error(run(f"{files[0]}::TestA::block_1", f"{files[1]}::TestB::block_1"), *error)
    # Where pytest collects both, those of the other class count in whatever file they are.
    assert_error(run("-k", "TestA"), error[0], "leaves out suite::TestB_block_1, suite::TestB_block_2:")


@BOTH
def test_what_is_around_each_of_two_selected_modules_is_collected_for_the_check(pytester, run):
    # The first two chapters have one node id, and the others another one.  Each holds a module of the one group.
    four = 'yield from (Chapter.from_parent(self, name=f"part_{n}", nodeid=f"half_{n // 2}") for n in range(4))'
    conftest = MODULES_IN_A_FILE.replace('yield Chapter.from_parent(self, name="chapter")', four)
    conftest = conftest.replace("NAMES", '["first"]').replace("NODEID", '"document"').replace('"cells"', "self.parent.name")
    pytester.makeini(INI)
    pytester.makeconftest(conftest)
    pytester.makepyfile(**{f"part_{n}": module(functions(f"test_{n}")) for n in range(4)})
    (pytester.path / "test_x.doc").touch()

    error = left_out("document", ["document::test_1", "document::test_3"], "test_x.doc, which runs the other tests there as well")
    assert_error(run("test_x.doc::part_0::first", "test_x.doc::part_2::first"), error)


@BOTH
def test_functions_ask_in_a_module_with_the_node_id_of_the_collector_around_it(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(MODULES_IN_A_FILE.replace("NAMES", '["first"]').replace("NODEID", "self.nodeid"))
    pytester.makepyfile(cells=module(functions("test_1"), f"@{ASKS}\n" + functions("test_2"), asks=""))
    (pytester.path / "test_x.doc").touch()

    # The function is directly in the module, and not in the chapter.
    key = "test_x.doc::chapter"
    assert_error(run("-k", "test_1"), disagree(f"{key}::test_2", f"{key}::test_1", key))


def assert_error_of_the_block_that_fails(pytester, run, conftest: str = "") -> None:
    """Two blocks with the node id of the class around them, each with a class, of which the second fails to collect."""
    fails = '        if self.name == "block_2":\n            raise ValueError("the block fails")\n'
    makes = "        yield Suite.from_parent(self)\n"
    pytester.makeini(INI)
    pytester.makeconftest(module(SHARES_A_NODE_ID.replace(makes, fails + makes), asks="") + conftest)
    blocks = "    def block_1(self):\n        pass\n\n    def block_2(self):\n        pass\n"
    pytester.makepyfile(test_m=module(f"class TestOuter:\n{blocks}", asks=""))

    # The block that the run does not name could hold a class of the group.
    assert_error(run("test_m.py::TestOuter::block_1"), f"ERROR: test_m.py::TestOuter: {FAILED}: E   ValueError: the block fails")


@BOTH
def test_collector_around_a_class_that_fails_for_the_check_is_the_error(pytester, run):
    assert_error_of_the_block_that_fails(pytester, run)


@pytest.mark.parametrize("conftest", [COLLECTS_AGAIN, ENDS_AGAIN], ids=["collects again", "ends the collection again"])
def test_collector_around_a_class_that_failed_for_the_check_stays_failed(pytester, run, conftest):
    assert_error_of_the_block_that_fails(pytester, run, conftest)
    assert (pytester.path / "again").exists()


@BOTH
def test_class_to_which_only_a_collector_in_the_class_leads(pytester, run):
    # A collector in the class lists a class with the node id of the module, which lists one with the node id of the first.
    conftest = """
    class Part(pytest.Collector):
        def collect(self):
            yield Around.from_parent(self, name="Around", nodeid=self.getparent(pytest.Module).nodeid)


    class Around(pytest.Class):
        def collect(self):
            yield Last.from_parent(self, name="TestK")


    class Last(pytest.Class):
        def collect(self):
            yield Check.from_parent(self, name="test_2")


    def pytest_pycollect_makeitem(collector, name, obj):
        if name == "part":
            return Part.from_parent(collector, name=name)
    """
    pytester.makeini(INI)
    pytester.makeconftest(module(CHECK, conftest, asks=""))
    pytester.makepyfile(test_m=module(class_k(TEST_1, method("part")), asks=""))

    # Under -k pytest collects the three, and under the node id of the method the check does.
    for arguments in ("-k", "test_1"), (f"{KEY}::test_1",):
        assert_error(run(*arguments), left_out(KEY, [f"{KEY}::test_2"], KEY))
    assert_passed(run("test_m.py"), 2)


@BOTH
def test_class_inside_a_collector_inside_a_class_is_a_group_of_its_own(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    inner = """
        class TestInner:
            __test__ = True

            {method}def test_x(self):
                pass

            {method}def test_y(self):
                pass
    """
    here = "@pytest.mark.wave_group(by='class', no_partial_selection=True)\n"
    key = f"{KEY}::describe_block::TestInner"
    # The class around the block asks for its own group, whose tests are not those of the class in the block.
    source = textwrap.dedent(inner).format(method='@pytest.mark.wave("mian")\n    ')
    pytester.makepyfile(test_m=module(class_k(TEST_1, block("describe_block", source)), asks=""))
    assert_passed(run(f"{KEY}::test_1"), 1)
    # The keyword of the class in the block may stand on that class, on its methods and above it, as on the block.
    plain = textwrap.dedent(inner).format(method="").strip("\n") + "\n"
    for source in (
        block("describe_block", here + plain),
        block("describe_block", textwrap.dedent(inner).format(method=here + "    ")),
        block("describe_block", plain, marker=here),
    ):
        pytester.makepyfile(test_m=module(class_k(TEST_1, source, marker=BY_CLASS), asks=""))
        assert_passed(run("test_m.py"), 3)
        assert_error(run(f"{key}::test_x"), left_out(key, [f"{key}::test_y"], key))


#: Places of the keyword in a class where a plugin collects: the block of TestK, with VALUE for the value, and the node that
#: has the keyword and the test of the error, both below TestK.
MARKED = '@pytest.mark.wave_group(by="class", no_partial_selection=VALUE)\n'
ON_WHAT_A_PLUGIN_COLLECTS = {
    "on the block": (block("describe_block", IT_WORKS, marker=MARKED), "describe_block", "describe_block::it_works"),
    "on a test in the block": (
        block("describe_block", MARKED + IT_WORKS),
        "describe_block::it_works",
        "describe_block::it_works",
    ),
    "on a block in the block": (
        block("describe_block", block("describe_more", IT_WORKS, marker=MARKED)),
        "describe_block::describe_more",
        "describe_block::describe_more::it_works",
    ),
    "on a test of a block in the block": (
        block("describe_block", block("describe_more", MARKED + IT_WORKS)),
        "describe_block::describe_more::it_works",
        "describe_block::describe_more::it_works",
    ),
}


@BOTH
@pytest.mark.parametrize("value", ["True", "False"])
@pytest.mark.parametrize("place", list(ON_WHAT_A_PLUGIN_COLLECTS))
def test_keyword_of_a_group_by_class_on_what_a_plugin_collects_inside_the_class(pytester, run, place, value):
    source, holder, test = ON_WHAT_A_PLUGIN_COLLECTS[place]
    source = source.replace("VALUE", value)
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    pytester.makepyfile(
        test_m=module(class_k(TEST_1, source, marker=BY_CLASS), asks=""),
        test_n=module(functions("test_f"), class_k(TEST_1, source, marker=BY_CLASS)),
        test_o=module(class_k(TEST_1, source), asks=""),
    )

    def error(path: str) -> str:
        return (
            f"{path}::TestK::{test}: no_partial_selection of a group by class does not go on what a plugin "
            f"collects inside the class: write it on the class, {path}::TestK, not on {path}::TestK::{holder}: "
            f"wave_group(by='class', no_partial_selection={value})"
        )

    # Whatever its value, the keyword is an error there: the check could not read it without collecting the block.
    assert_error(run("test_m.py"), error("test_m.py"))
    assert_error(run("-k", "it_works", "test_m.py"), error("test_m.py"))
    # It does not ask there either, so a run that selects another test of the class alone goes on, also where pytest has
    # collected the block, as under -k.
    assert_passed(run("test_m.py::TestK::test_1"), 1)
    assert_passed(run("-k", "test_1", "test_m.py"), 1)
    # A test that is not selected counts with this error as with any of its own markers, where its module or its class is checked.
    assert_error(run("test_n.py::test_f"), error("test_n.py"))
    assert_error(run("test_o.py::TestK::test_1"), error("test_o.py"))


#: Collectors of PLAIN_COLLECTOR, of which one has the keyword and one has it on its test.
MARKED_PLAIN_COLLECTOR = PLAIN_COLLECTOR + """

KEYWORD = pytest.mark.wave_group(by="class", no_partial_selection=True)


class Marked(Plain):
    def collect(self):
        for item in super().collect():
            if self.name == "plain_test":
                item.add_marker(KEYWORD)
            yield item


def pytest_pycollect_makeitem(collector, name, obj):
    if name.startswith("plain_"):
        node = Marked.from_parent(collector, name=name)
        if name == "plain_collector":
            node.add_marker(KEYWORD)
        return node
"""


@BOTH
@pytest.mark.parametrize("place, holder", [("plain_collector", "plain_collector"), ("plain_test", "plain_test::inside")])
def test_keyword_of_a_group_by_class_on_any_collector_inside_the_class_or_on_its_test(pytester, run, place, holder):
    pytester.makeini(INI)
    pytester.makeconftest(MARKED_PLAIN_COLLECTOR)
    pytester.makepyfile(test_m=module(class_k(TEST_1, f"def {place}(self):\n    pass\n", marker=BY_CLASS), asks=""))

    # Whatever the class of the collector and of its test.
    assert_error(
        run("test_m.py"),
        f"{KEY}::{place}::inside: no_partial_selection of a group by class does not go on what a plugin collects inside the "
        f"class: write it on the class, {KEY}, not on {KEY}::{holder}: ",
    )


# ------------------------------------------------------------------------------------------------ both keywords, options, reports


@BOTH
def test_both_keywords_on_one_marker(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m=module(
            "def test_1():\n    assert False\n",
            functions("test_2"),
            asks='pytest.mark.wave_group(by="module", stop_on_failure=True, no_partial_selection=True)',
        ),
        test_p=module(
            functions("test_a", "test_b"),
            """
            @pytest.mark.wave_group(by="class", stop_on_failure=True, no_partial_selection=True)
            class TestK:
                def test_1(self):
                    pass
            """,
        ),
    )

    # Each works as it does alone, and the plan shows both, of a group by class as of a group by module.
    result = run("test_m.py")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_m.py::test_1": "failed", "test_m.py::test_2": "skipped"}
    assert_error(run("test_m.py::test_1"), left_out("test_m.py", ["test_m.py::test_2"], "test_m.py"))
    assert run("--waves-plan").plan == {
        "main": [
            ("test_m.py (stop on failure, no partial selection)", ["test_m.py::test_1", "test_m.py::test_2"]),
            ("test_p.py (no partial selection)", ["test_p.py::test_a", "test_p.py::test_b"]),
            ("test_p.py::TestK (stop on failure, no partial selection)", ["test_p.py::TestK::test_1"]),
        ]
    }


@BOTH
def test_collect_only_and_the_plan_check_the_selection_and_no_waves_does_not(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    error = left_out("test_m.py", ["test_m.py::test_b"], "test_m.py")
    assert_error(run("--collect-only", "test_m.py::test_a"), error)
    assert_error(run("--waves-plan", "test_m.py::test_a"), error)
    assert_passed(run("--no-waves", "test_m.py::test_a"), 1)


@BOTH
def test_reports_carry_the_same_attribute_with_the_keyword(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # report.waves gains no key for the keyword (decision 7).
    result = run()
    assert result.attributes
    for (nodeid, when), attribute in result.attributes.items():
        assert attribute == {"wave": "main", "group": {"kind": "module", "key": "test_m.py"}, "skip": None}, (nodeid, when)


# ------------------------------------------------------------------------------------------------ a collection that is not whole

@BOTH
def test_collection_that_x_stops_is_not_checked(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(COLLECTSTART)
    pytester.makepyfile(
        test_bad="import a_module_that_does_not_exist\n",
        test_worse="import a_module_that_does_not_exist\n",
        test_g=module(functions("test_a", "test_b"), "class TestC:\n    def test_c(self):\n        pass\n"),
    )
    arguments = ("test_bad.py", "test_g.py::test_a")
    error = left_out("test_g.py", ["test_g.py::test_b", "test_g.py::TestC::test_c"], "test_g.py")

    # -x after a collection error in another file: pytest ends the run (exit code 2), and no class is
    # collected for the check.  Without -x, the collection is whole, and the partial selection ends it.
    result = run("-x", *arguments)
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert no_partial_selection_reported(result)
    assert all("test_g.py::TestC" not in lines for lines in collected(pytester, run).values())
    assert_error(run(*arguments), error)
    # One error is below the limit of --maxfail=2, so the collection is whole as well; a second one reaches the limit.
    assert_error(run("--maxfail=2", *arguments), error)
    result = run("--maxfail=2", "test_worse.py", *arguments)
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert no_partial_selection_reported(result)
    stopped = {options: run(*options, "-x", *arguments) for options in [("--collect-only",), ("--waves-plan",)]}

    # The same runs without the keyword end the same way.
    pytester.makepyfile(test_g=module(functions("test_a", "test_b"), "class TestC:\n    def test_c(self):\n        pass\n", asks=""))
    for options, result in stopped.items():
        assert no_partial_selection_reported(result)
        assert result.ret == run(*options, "-x", *arguments).ret, options


@BOTH
def test_collection_that_x_stops_in_the_middle_of_the_module_is_not_checked(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(COLLECTSTART)
    pytester.makepyfile(test_g=module(functions("test_a", "test_b"), INIT, "class TestC:\n    def test_c(self):\n        pass\n"))

    # The class with __init__ fails to collect, and -x stops the collection at the next collector:
    # pytest ends the run as it ends it, sequentially with exit code 1, and pytest-xdist with 2.
    result = run("-x", *STRICT, "test_g.py")
    assert result.ret == (pytest.ExitCode.INTERRUPTED if run.parallel else pytest.ExitCode.TESTS_FAILED)
    assert no_partial_selection_reported(result)
    # That collector is TestC.  The check would begin with it once more.
    assert {lines.count("test_g.py::TestC") for lines in collected(pytester, run).values()} == {1}


#: Stands in for Ctrl-C while pytest collects the class TestC, once in each process, and leaves a file then.
CTRL_C = """
import pathlib

FIRED = []


def pytest_collectstart(collector):
    if collector.name == "TestC" and not FIRED:
        FIRED.append(collector.nodeid)
        pathlib.Path(__file__).with_name("interrupted").touch()
        raise KeyboardInterrupt
"""


@BOTH
def test_collection_that_ctrl_c_ends_is_not_checked(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(CTRL_C)
    classes = (f"class {name}:\n    def test_1(self):\n        pass\n" for name in ("TestC", "TestD"))
    source = module(functions("test_a", "test_b"), *classes)
    pytester.makepyfile(test_g=source)

    # The tests that the collection had reached are not the selection: no partial selection is reported.  Pytest had begun with
    # TestC, which counts as a class without tests then, but not with TestD.
    result = run("test_g.py", no_reraise_ctrlc=True)
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert no_partial_selection_reported(result)
    # The same run without the keyword ends the same way, pytest-xdist's in a parallel run.
    pytester.makepyfile(test_g=source.replace(f"pytestmark = {ASKS}\n", ""))
    assert run("test_g.py", no_reraise_ctrlc=True).ret == result.ret


def test_other_configuration_error_keeps_its_priority_in_a_collection_that_is_not_whole(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_g=module(
            """
            @pytest.mark.wave("mian")
            def test_typo():
                pass
            """,
            functions("test_a"),
            INIT,
            "class TestC:\n    def test_c(self):\n        pass\n",
        )
    )
    error = "test_g.py::test_typo: wave 'mian' is not declared in the waves setting"

    # The undeclared wave of a test collected before the stop ends the run, after -x stopped the
    # collection at the class with __init__, and after Ctrl-C.
    result = run("-x", *STRICT, "test_g.py")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert len(result.errors) == 1 and error in result.errors[0]
    assert no_partial_selection_reported(result)
    pytester.makeconftest(CTRL_C)
    result = run("test_g.py", no_reraise_ctrlc=True)
    assert (pytester.path / "interrupted").exists()
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert len(result.errors) == 1 and error in result.errors[0]
    assert no_partial_selection_reported(result)


@BOTH
def test_collection_that_a_plugin_stops_is_not_checked(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        def pytest_collection_modifyitems(session):
            session.shouldstop = "stopped by a plugin during the collection"
        """
    )
    source = module(functions("test_a", "test_b"))
    pytester.makepyfile(test_m=source)

    # pytest is stopping the run, so the check is not made: the run ends as it ends without the keyword.
    result = run("test_m.py::test_a")
    assert no_partial_selection_reported(result)
    pytester.makepyfile(test_m=source.replace(f"pytestmark = {ASKS}\n", ""))
    expected = run("test_m.py::test_a")
    assert (result.ret, result.outcomes) == (expected.ret, expected.outcomes)


@BOTH
def test_hook_that_raises_after_its_yield_leaves_the_ending_to_pytest(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        import pytest


        @pytest.hookimpl(wrapper=True, tryfirst=True)
        def pytest_collection_modifyitems():
            yield
            raise RuntimeError("an error in a hook, after the other implementations")
        """
    )
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # The collection did not complete: pytest ends the run with an internal error, not the check.
    result = run("test_m.py::test_a", internal_error=True)
    assert result.ret == pytest.ExitCode.INTERNAL_ERROR
    assert no_partial_selection_reported(result)


#: A tryfirst wrapper of pytest_collection_modifyitems that catches the error of an implementation inside it, and leaves a file then.
CATCHES_AN_IMPLEMENTATION = """
import pathlib

import pytest


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems():
    try:
        return (yield)
    except ValueError:
        pathlib.Path(__file__).with_name("caught").touch()
        return None


class Failing:
    def pytest_collection_modifyitems(self, items):
        raise ValueError("an implementation that fails, whose error the wrapper catches")


def pytest_configure(config):
    config.pluginmanager.register(Failing(), "failing-modifyitems")
"""

#: A script that calls pytest.main() with its arguments while it handles a KeyError.
MAIN_IN_EXCEPT = """
import sys

import pytest

try:
    raise KeyError("handled by the caller of pytest.main()")
except KeyError:
    code = pytest.main(["-p", "no:cacheprovider", *sys.argv[1:]])
sys.exit(int(code))
"""


def main_in_except(pytester, *arguments: str):
    """Run pytest with these arguments from a script that calls pytest.main() while it handles a KeyError."""
    script = pytester.makepyfile(main_in_except=MAIN_IN_EXCEPT)
    return pytester.run(sys.executable, str(script), *arguments)


@BOTH
def test_hook_that_catches_what_an_implementation_inside_it_raised_leaves_a_whole_collection(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(CATCHES_AN_IMPLEMENTATION)
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # The wrapper catches the error, so the collection is whole, and the partial selection ends the run.
    assert_error(run("test_m.py::test_a"), left_out("test_m.py", ["test_m.py::test_b"], "test_m.py"))
    assert (pytester.path / "caught").exists()


def test_pytest_main_called_while_an_exception_is_handled_checks_a_whole_collection(pytester):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # The exception that the caller handles is no sign of a collection that did not complete.
    result = main_in_except(pytester, "test_m.py::test_a")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert left_out("test_m.py", ["test_m.py::test_b"], "test_m.py") in result.errlines, result.errlines


def test_pytest_main_called_while_an_exception_is_handled_with_a_hook_that_catches(pytester):
    pytester.makeini(INI)
    pytester.makeconftest(CATCHES_AN_IMPLEMENTATION)
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # The two together: the wrapper of pytest-waves is entered while the caller's exception is handled, and
    # the error of the implementation passes through it, so it does not complete.  The exception pending
    # at the end is the one noted on entry: the collection is whole.  A note made when the wrapper
    # completes would not have been made.
    result = main_in_except(pytester, "test_m.py::test_a")
    assert (pytester.path / "caught").exists()
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert left_out("test_m.py", ["test_m.py::test_b"], "test_m.py") in result.errlines, result.errlines


#: Re-raises, for test_other.py, the exception that the caller of pytest.main() handles: once SECOND is
#: set, which a conftest that collects twice sets before its second collection, or from the start.
RERAISES = """
SECOND = [START]


def pytest_collectstart(collector):
    if SECOND and collector.name == "test_other.py":
        raise  # the exception that the caller of pytest.main() handles
"""

#: A plugin that collects twice: first the whole module, then the arguments of the run.
COLLECTS_TWICE = """

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    if session.perform_collect(["test_m.py"]):
        (session.config.rootpath / "again").touch()
    SECOND.append(True)
    session.perform_collect()
    return True
"""


def test_hook_that_raises_again_what_the_caller_of_pytest_main_handles_ends_the_collection(pytester):
    pytester.makeini(INI)
    pytester.makeconftest(RERAISES.replace("START", "True"))
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")), test_other=functions("test_o"))

    # The exception that ends the collection is the one that the caller handles, but the wrapper of
    # pytest-waves was never entered and noted none: the collection did not complete, and pytest ends the
    # run with its internal error.  A note made at session start would be that exception.
    result = main_in_except(pytester, "test_m.py::test_a", "test_other.py")
    assert result.ret == pytest.ExitCode.INTERNAL_ERROR
    assert no_partial_selection_reported(result)


def test_note_of_a_whole_collection_is_not_kept_for_a_later_collection_of_the_session(pytester):
    pytester.makeini(INI)
    pytester.makeconftest(RERAISES.replace("START", "") + COLLECTS_TWICE)
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")), test_other=functions("test_o"))

    # The first collection, of the whole module, is whole, and the wrapper notes the exception that the
    # caller handles.  The second, of the arguments, is ended by that exception, raised again: the wrapper
    # is not entered, and the note of the first collection must be gone, or the collection would be taken
    # as whole and the partial selection reported.  pytest ends the run with its internal error.
    result = main_in_except(pytester, "test_m.py::test_a", "test_other.py")
    assert result.ret == pytest.ExitCode.INTERNAL_ERROR
    assert no_partial_selection_reported(result)
    assert (pytester.path / "again").exists()


#: The first collection of a conftest that collects twice is not whole: a hook raises after the wrapper
#: of pytest-waves has completed, in the first collection only, and the conftest catches the error.
FIRST_IS_NOT_WHOLE = """

import pytest


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems():
    yield
    if not SECOND:
        raise RuntimeError("an error of a hook, in the first collection only")


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    try:
        session.perform_collect(["test_m.py"])
    except RuntimeError:
        (session.config.rootpath / "again").touch()
    SECOND.append(True)
    session.perform_collect()
    return True
"""

#: The first collection of a conftest that collects twice ends with a configuration error of pytest-waves,
#: the undeclared wave of test_typo.py, which the conftest catches.
FIRST_IS_A_CONFIGURATION_ERROR = """

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    try:
        session.perform_collect(["test_typo.py"])
    except pytest.UsageError:
        pass
    SECOND.append(True)
    (session.config.rootpath / "again").touch()
    session.perform_collect()
    return True
"""


@pytest.mark.parametrize(
    "first", [FIRST_IS_NOT_WHOLE, FIRST_IS_A_CONFIGURATION_ERROR], ids=["not whole", "a configuration error"]
)
def test_note_is_reset_once_it_is_read_whatever_the_end_of_its_collection(pytester, first):
    pytester.makeini(INI)
    pytester.makeconftest(RERAISES.replace("START", "") + first)
    pytester.makepyfile(
        test_m=module(functions("test_a", "test_b")),
        test_other=functions("test_o"),
        test_typo='import pytest\n\n\n@pytest.mark.wave("mian")\ndef test_t():\n    pass\n',
    )

    # In the first collection the wrapper notes the exception that the caller handles.  That collection
    # ends without a check that passes: it is not whole, so the check is not made, or the classification
    # raises the error of test_typo.py.  The note is reset all the same, once it is read: kept, it would
    # make the second collection, of the arguments, which the caller's exception ends, a whole one, and
    # the partial selection would be reported.  pytest ends the run with its internal error.
    result = main_in_except(pytester, "test_m.py::test_a", "test_other.py")
    assert (pytester.path / "again").exists()
    assert result.ret == pytest.ExitCode.INTERNAL_ERROR
    assert no_partial_selection_reported(result)


def test_new_exception_of_the_type_that_the_caller_of_pytest_main_handles_ends_the_collection(pytester):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        import pytest


        @pytest.hookimpl(wrapper=True, tryfirst=True)
        def pytest_collection_modifyitems():
            yield
            raise KeyError("a new error of a hook, of the type that the caller of pytest.main() handles")
        """
    )
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # The exception pending at the end is not the one noted on entry, though it has its type.
    result = main_in_except(pytester, "test_m.py::test_a")
    assert result.ret == pytest.ExitCode.INTERNAL_ERROR
    assert no_partial_selection_reported(result)


@BOTH
def test_plugin_that_collects_while_it_handles_an_exception_leaves_a_whole_collection(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        import pathlib

        import pytest


        @pytest.hookimpl(tryfirst=True)
        def pytest_collection(session):
            if session.config.getoption("dist", "no") != "no" and not hasattr(session.config, "workerinput"):
                return None
            try:
                raise LookupError("handled by a plugin around its collection")
            except LookupError:
                session.perform_collect()
                pathlib.Path(__file__).with_name("collected").touch()
            return True
        """
    )
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # The exception that the plugin handles is pending when the wrapper is entered and at the end of the
    # collection alike: the collection is whole.  A note made at session start would be none.  The plugin
    # collects only in the processes that collect tests: in the controller of a parallel run as well, the
    # controller's own check would end the run, whatever the workers find.
    assert_error(run("test_m.py::test_a"), left_out("test_m.py", ["test_m.py::test_b"], "test_m.py"))
    assert_passed(run("test_m.py"), 2)
    assert (pytester.path / "collected").exists()


@BOTH
def test_wrapper_that_raises_before_its_yield_and_is_caught_leaves_a_whole_collection(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        import pathlib

        import pytest


        class Raising:
            @pytest.hookimpl(wrapper=True, tryfirst=True)
            def pytest_collection_modifyitems(self):
                raise ValueError("a wrapper that fails before its yield")
                yield


        class Catching:
            @pytest.hookimpl(wrapper=True, tryfirst=True)
            def pytest_collection_modifyitems(self):
                try:
                    return (yield)
                except ValueError:
                    pathlib.Path(__file__).with_name("caught").touch()
                    return None


        def pytest_configure(config):
            config.pluginmanager.register(Raising(), "raising-modifyitems")
            config.pluginmanager.register(Catching(), "catching-modifyitems")
        """
    )
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # pluggy enters no wrapper inside the one that raises, that of pytest-waves among them.  The wrapper
    # outside it catches the error, the hook returns and pytest runs the tests: the collection is whole,
    # though pytest-waves noted nothing, and the partial selection ends the run.
    assert_error(run("test_m.py::test_a"), left_out("test_m.py", ["test_m.py::test_b"], "test_m.py"))
    assert (pytester.path / "caught").exists()


@BOTH
def test_class_in_a_class_in_which_a_hook_gives_the_module_once_more_is_read_once(pytester, run):
    hook = """
    def pytest_pycollect_makeitem(collector, name, obj):
        made = collector.getparent(pytest.Module)
        if name == "twice" and not hasattr(made, "again"):
            made.again = True
            return made
    """
    inner = "class TestIn:\n" + textwrap.indent(TEST_1 + "\n" + method("test_2"), "    ")
    pytester.makeini(INI)
    pytester.makeconftest(module(hook, asks=""))
    pytester.makepyfile(test_m=module(class_k("twice = True\n", inner), asks=""))

    # The way from the inner class goes to the class, to the module, to the first object of the class and back to the module.
    assert_all_passed(run(), 4)
    assert_error(run("-k", "test_1"), left_out(f"{KEY}::TestIn", [f"{KEY}::TestIn::test_2"]))
