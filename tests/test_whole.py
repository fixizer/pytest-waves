"""Whole-group selection (architecture section 6, "Whole-group selection"; open item 21, stage 8).

A group by module or by class whose tests have no_partial_selection=True may
be selected only whole: a run that selects some but not all of its tests
ends with a configuration error during collection, whatever selected them.
The tests of such a group come from the collection, not from what was
deselected.  Where a group of a selected test's kind asks for the keyword,
the tests that are not selected in its module or its class are classified as
well, and their errors count.  The check is made only on a whole collection.

The tests run in both ways of running (BOTH), except those of a collection
that is not whole that compare with what pytest does in a sequential run,
and those with a plugin that ends a collection more than once, by collecting
again or by calling pytest_collection_finish again: a worker would send
its test list again, which the scheduler does not expect (open item 26).
The case that one worker alone finds is in test_parallel.py, and so is a
parallel run in which collection errors reach the limit of -x or --maxfail
beside another configuration error, which pytest-xdist ends.  No test
depends on how pytest orders the markers of a class and of its base classes,
which differs between the supported versions of pytest (open item 24), and
none asserts an accepted limit: decisions 12 and 17 and the filters of a
report; the limits of how a whole collection is told, those recorded after
the review of the implementation (open item 21, the user's decision of
2026-12-10: a wrapper that raises before its yield and is caught, while
pytest.main() runs in an except clause, in a finally clause or in __exit__
during an exception, or while a plugin collects inside an except clause; a
wrapper that re-raises the caller's exception after its yield) and those of
decision 24 (a plugin that calls the hooks of a collection itself, or nests
a collection, while an exception is handled; and one that ends the
collection again after it caught the error that a wrapper of
pytest_collection_modifyitems raised after its yield); the limits of the
copy of the collection, which is kept for the session and counts the
reports of an earlier collection (decision 25: a module whose children
differ between two collections of a session, so that a whole selection can
be taken for a partial one and a partial one can pass; and a class that
failed to collect for the check in an earlier collection only, which stays
failed where a later collection collects it); and the limits of the path in
the error (another drive, a path that the shell would split, a chdir worker
of pytest-xdist; decision 22) and of its command, which can find another
configuration than the run (open item 28).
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


def left_out(key: str, tests: list[str], hint: str, *, wave: str = "main") -> str:
    """The error of a partial selection of a group: up to five of the tests left out, and the number of the others."""
    names = ", ".join(tests[:5])
    if len(tests) > 5:
        others = len(tests) - 5
        names += f" and {others} other{'s' if others > 1 else ''}"
    return (
        f"ERROR: group {key!r} of wave {wave!r} allows no partial selection (no_partial_selection=True), "
        f"but the run leaves out {names}: select the whole group, as with: pytest {hint}"
    )


def disagree(first: str, second: str, key: str, *, wave: str = "main") -> str:
    """The error for two tests of one group of which only the first has no_partial_selection=True."""
    return (
        f"ERROR: {first} and {second} are in one group, {key!r} of wave {wave!r}, "
        "but only the first has no_partial_selection=True: the tests of a group must agree on it"
    )


def assert_error(result, *parts: str) -> None:
    """The run ended during collection with one configuration error that has these parts, and no test ran.

    A part that is a whole line, as left_out and disagree give it, is the error itself: a longer path at its
    end would be another error.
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
        )
    )

    # A nested class in a class that a node id expands, and one in a class that node ids leave out and
    # that has no test of its own: their tests are tests of the module's group.
    result = run("test_m.py::test_a", "test_m.py::TestC::test_c", "test_m.py::TestOuter")
    assert_error(result, left_out("test_m.py", ["test_m.py::TestC::TestInner::test_i"], "test_m.py"))
    result = run("test_m.py::test_a", "test_m.py::TestC")
    assert_error(result, left_out("test_m.py", ["test_m.py::TestOuter::TestDeep::test_d"], "test_m.py"))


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
    pytester.makeconftest(PLUS_MODULE)
    pytester.makepyfile(test_m=module(functions("test_a")))

    # The other collector is a module collector of the file as well, and its test is in the module's group of
    # the default wave, without the keyword (open item 23, decision 8): it disagrees with the module's test,
    # also when the node id selects only that one.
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
def test_error_gives_the_directory_for_a_class_that_a_plugin_makes_around_files(pytester, run):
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
    pytester.makeconftest(module(SUITE.replace(tests, files), in_a_directory("inner"), asks=""))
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

#: Which of them a module has, the tests to select, the key of the group, and how often the module holds each of its tests.
SHARED = {
    "a class with the node id of its module": (functions("Suite"), "test_1", "test_m.py", 1),
    "a class in each of two collectors with the node id of the class around them": (
        "class TestOuter:\n    def block_1(self):\n        pass\n\n    def block_2(self):\n        pass\n",
        "block_1 and test_1",
        "test_m.py::TestOuter::Suite",
        2,
    ),
}


@BOTH
@pytest.mark.parametrize("case", list(SHARED))
def test_error_gives_the_path_alone_for_a_class_whose_node_id_others_can_have(pytester, run, case):
    source, selected, key, count = SHARED[case]
    pytester.makeini(INI)
    pytester.makeconftest(module(SHARES_A_NODE_ID, asks=""))
    pytester.makepyfile(test_m=module(source, functions("test_other"), asks=""))

    # The names of one of the classes would not run the tests of the other, which are in the group as well.
    error = left_out(key, [f"{key}::test_2"], "test_m.py, which runs the other tests there as well")
    assert_error(run("-k", selected), error)
    result = run("test_m.py")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    # The tests of the two classes have one node id each, and their outcomes stand together.
    outcome = ", ".join(["passed"] * count)
    assert result.outcomes == {f"{key}::test_1": outcome, f"{key}::test_2": outcome, "test_m.py::test_other": "passed"}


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

    error = left_out(key, [f"{key}::test_2"], argument + (", which runs the other tests there as well" if others else ""))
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
def test_error_gives_the_path_alone_for_a_class_of_a_module_with_the_node_id_of_the_file(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(MODULES_IN_A_FILE.replace("NAMES", '["first", "second"]').replace("NODEID", "None"))
    pytester.makepyfile(cells=module(functions("test_top"), class_k(TEST_1, TEST_1.replace("test_1", "test_2")), asks=""))
    (pytester.path / "test_x.doc").touch()

    # The classes of the two modules have one node id, so they are one group.
    key = "test_x.doc::TestK"
    error = left_out(key, [f"{key}::test_2"], "test_x.doc, which runs the other tests there as well")
    assert_error(run("-k", "first and test_1"), error)
    result = run("test_x.doc")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    tests = f"{key}::test_1", f"{key}::test_2", "test_x.doc::test_top"
    assert result.outcomes == dict.fromkeys(tests, "passed, passed")


@BOTH
def test_error_gives_the_path_alone_for_a_module_whose_node_id_others_can_have(pytester, run):
    # Two chapters with the node id of the file, so that the modules of one name in them are one group.
    chapters = MODULES_IN_A_FILE.replace(
        'yield Chapter.from_parent(self, name="chapter")',
        'yield from (Chapter.from_parent(self, name=name, nodeid=self.nodeid) for name in ("one", "two"))',
    )
    pytester.makeini(INI)
    pytester.makeconftest(chapters.replace("NAMES", '["first", "second"]').replace("NODEID", 'f"{self.nodeid}::{name}"'))
    pytester.makepyfile(cells=module(functions("test_1", "test_2")))
    (pytester.path / "test_x.doc").touch()

    key = "test_x.doc::first"
    error = left_out(key, [f"{key}::test_2"], "test_x.doc, which runs the other tests there as well")
    assert_error(run("-k", "one and first and test_1"), error)
    result = run("test_x.doc")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    tests = f"{key}::test_1", f"{key}::test_2", "test_x.doc::second::test_1", "test_x.doc::second::test_2"
    assert result.outcomes == dict.fromkeys(tests, "passed, passed")


@BOTH
def test_error_names_the_module_that_a_plugin_makes_in_a_file_of_its_own_not_a_block_in_it(pytester, run):
    # The block that another plugin makes in the module is a pytest.Module too, and holds the first test left out.
    pytester.makeini(INI)
    chapters = MODULES_IN_A_FILE.replace("NAMES", '["first", "second"]').replace("NODEID", 'f"document:{name}"')
    pytester.makeconftest(DESCRIBE + chapters)
    block = "def describe_block():\n    def it_works():\n        pass\n\n    return locals()\n"
    pytester.makepyfile(cells=module(functions("test_top"), block))
    (pytester.path / "test_x.doc").touch()

    key, test, argument = "document:first", "document:first::describe_block::it_works", "test_x.doc::chapter::first"
    assert_error(run("-k", "first and test_top"), left_out(key, [test], argument))
    result = run(argument)
    assert_passed(result, 2)
    assert set(result.outcomes) == {f"{key}::test_top", test}


# ------------------------------------------------------------------------------------------------ the keyword's own errors

#: Markers that put the keyword where it is a configuration error, whatever its value: the source of the
#: module, with VALUE for the value, and the parts of the error.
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
            "pytestmark or on a test or a class directly in the module, not on test_m.py::TestC::test_c:"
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
            "not on test_m.py::TestC::TestInner (the marker may come from a base class of it)",
        ],
    ),
    "with a name": (
        """
        @pytest.mark.wave_group("database", no_partial_selection=VALUE)
        def test_c():
            pass
        """,
        ["test_m.py::test_c: no_partial_selection goes with a group by module or by class, not with a named group"],
    ),
    'with by="function"': (
        """
        @pytest.mark.wave_group(by="function", no_partial_selection=VALUE)
        def test_c():
            pass
        """,
        ['test_m.py::test_c: no_partial_selection goes with a group by module or by class, not with a group by="function"'],
    ),
    "on its own": (
        """
        @pytest.mark.wave_group(no_partial_selection=VALUE)
        def test_c():
            pass
        """,
        ["test_m.py::test_c: wave_group marker must have the form"],
    ),
}


@BOTH
@pytest.mark.parametrize("value", ["True", "False"])
@pytest.mark.parametrize("case", list(WRONG))
def test_keyword_in_a_place_or_a_form_not_allowed_whatever_its_value(pytester, run, case, value):
    pytester.makeini(INI)
    source, parts = WRONG[case]
    pytester.makepyfile(test_m=module(functions("test_a"), source.replace("VALUE", value), asks=""))

    assert_error(run(), *parts)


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

    assert_error(run(), "test_m.py::check: no_partial_selection goes with a group by module or by class, not with a file group")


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
    result = run(*STRICT, "test_m.py::test_a")
    assert_passed(result, 1)
    if not run.parallel:
        assert "warning" not in result.stdout.lines[-1], result.stdout.lines[-1]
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
    result = run("--doctest-modules", "test_k.py::test_a", "test_k.py::test_b")
    assert_error(result, disagree("test_k.py::test_a", "test_k.py::test_k.one", "test_k.py"))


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
def test_collector_whose_node_id_has_a_report_is_not_collected_again(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(COLLECTSTART)
    pytester.makepyfile(test_m=module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n"))

    # With --keep-duplicates, the node id and the path of the module make two Module objects of the file,
    # each with a class object of its own: pytest collects the second for the path, and the check does
    # not collect the first, which has the same node id.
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
    # collects the class of the second only.  The error names the test of that class, and the function that
    # the report of the first does not have.
    result = run("--keep-duplicates", "-k", "test_a", "test_m.py::test_a", "test_m.py")
    assert_error(result, "'test_m.py' of wave 'main' allows no partial selection", "test_m.py::test_b[2]", "test_m.py::TestC::test_c")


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


#: As the pytest_collection of pytest-xdist's --looponfail (xdist/looponfail.py): after a configuration error it
#: collects again, and then it calls the two hooks of the end of the collection itself.
COLLECTS_AGAIN = """
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    hook = session.ihook
    try:
        items = session.perform_collect()
    except pytest.UsageError:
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
    # The error comes again without collecting the class again: its collection hooks would run twice, and
    # its warnings would come twice.
    for process, lines in collected(pytester, run).items():
        assert lines.count("test_p.py::TestBad") == 1, (process, lines)


#: A plugin that collects twice: first the whole module, then the arguments of the run.
MODULE_THEN_ARGUMENTS = """
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    session.perform_collect(["test_m.py"])
    session.perform_collect()
    return True
"""


@pytest.mark.parametrize("strict", [False, True], ids=["the warning once", "pytest's collection error"])
def test_class_that_an_earlier_collection_of_the_session_reported_is_not_collected_again(pytester, run, strict):
    pytester.makeini(INI)
    pytester.makeconftest(MODULE_THEN_ARGUMENTS)
    pytester.makepyfile(test_m=module(functions("test_a"), INIT))

    # pytest collects the class with __init__ in the first collection, of the whole module.  In the second,
    # the node id leaves it out, and its object is a new one, but its node id has a report: the copy of the
    # collection is kept for the session (decision 25), so the check does not collect it again.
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
    # The error has the last line of the text of the failure.
    "a block that fails to collect": (
        block("describe_block", 'raise ValueError("the block fails")'),
        f"ERROR: {KEY}::describe_block: {FAILED}: E   ValueError: the block fails",
    ),
    "a block that fails with a text of two lines": (
        block("describe_block", 'pytest.fail("the block fails\\nfor a reason\\n", pytrace=False)'),
        f"ERROR: {KEY}::describe_block: {FAILED}: for a reason",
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
    pytester.makeconftest(DESCRIBE + COLLECTS_MORE_THAN_ONCE[conftest])
    more = block("describe_more", "def it_is_deep():\n    pass\n")
    pytester.makepyfile(test_m=module(class_k(TEST_1, block("describe_block", IT_WORKS, more)), asks=""))

    # The class of the selected test is a new object in the second collection of the session, and so is the block in it, whose
    # node id has a report from the first: the copy is kept for the session (decision 25), so the tests of the block count, those
    # of a block in it too.  Sequentially: a worker that ends a collection more than once sends its test list again (open item 26).
    works, deep = f"{KEY}::describe_block::it_works", f"{KEY}::describe_block::describe_more::it_is_deep"
    assert_error(run(f"{KEY}::test_1"), left_out(KEY, [works, deep], KEY))
    # Where the later collection collects the block, the one in it counts with its earlier report.
    assert_error(run(works), left_out(KEY, [f"{KEY}::test_1", deep], KEY))


def test_class_with_no_file_above_it_counts_with_the_report_of_an_earlier_collection(pytester, run):
    hook, key, _, argument, _ = WITHOUT_A_FILE["directly under the session"]
    pytester.makeini(INI)
    pytester.makeconftest(module(SUITE, hook, asks="") + COLLECTS_AGAIN)

    # The check of the first collection collects the class, which no report has.  In the second, the class is a new object, whose
    # node id has that report.  Sequentially, as the test before.
    error = left_out(key, [f"{key}::test_2"], f"{argument}, which runs the other tests there as well")
    assert_error(run("-k", "test_1"), error)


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
    # Two collectors for each of two methods, all four with the node id of the class.
    "their own types and names": (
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
    # Three collectors for one method, whose types have one name: two inside classes of the plugin, and one of another module.
    "the whole names of their types": (
        """
        class Kinds:
            class Same(pytest.Collector):
                label = "nested"

                def collect(self):
                    yield Check.from_parent(self, name=self.label)


        class Others:
            class Same(Kinds.Same):
                label = "nested_elsewhere"


        class Foreign(Kinds.Same):
            __module__, __qualname__ = "elsewhere", "Kinds.Same"
            label = "foreign"


        def pytest_pycollect_makeitem(collector, name, obj):
            if name == "same":
                return [kind.from_parent(collector, name=name) for kind in (Kinds.Same, Others.Same, Foreign)]
        """,
        class_k(TEST_1, method("same")),
        f"{KEY}::test_1",
        [f"{KEY}::same::{name}" for name in ("nested", "nested_elsewhere", "foreign")],
    ),
    # One collector in each of two blocks of each of two classes.  The later collection collects one block, not what is in it.
    "the names of what is around them": (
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
    # Two collectors for one method, each with one more in it.  The later collection collects the two, not what is in them.
    "the types of what is around them": (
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
    # A second module of the file, with the same class.
    "the type of their file": (
        """
        class Second(pytest.Module):
            pass


        class Same(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name=f"in_{type(self.getparent(pytest.Module)).__name__}")


        def pytest_collect_file(file_path, parent):
            if file_path.name == "test_m.py":
                return Second.from_parent(parent, path=file_path)


        def pytest_pycollect_makeitem(collector, name, obj):
            if name == "same":
                return Same.from_parent(collector, name=name)
        """,
        class_k(TEST_1, method("same")),
        f"{KEY}::test_1",
        [f"{KEY}::same::in_Second", f"{KEY}::same::in_Module"],
    ),
    # Two modules inside the class, to which pytest gives the node id of the file.  Their names count, though each is a
    # pytest.File itself, and the whole of them.
    "the names of two modules": (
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
    # One collector, whose type the hook makes anew at each call.
    "types that a hook makes anew": (
        """
        def pytest_pycollect_makeitem(collector, name, obj):
            class Made(pytest.Collector):
                def collect(self):
                    yield Check.from_parent(self, name="inside")

            if name == "made":
                return Made.from_parent(collector, name=name)
        """,
        class_k(TEST_1, method("made")),
        f"{KEY}::test_1",
        [f"{KEY}::made::inside"],
    ),
}


@pytest.mark.parametrize("apart", list(ONE_NODE_ID))
def test_collector_counts_with_the_earlier_report_of_the_same_collector_whatever_else_has_its_node_id(pytester, run, apart):
    plugin, source, selected, tests = ONE_NODE_ID[apart]
    pytester.makeini(INI)
    pytester.makeconftest(MODULE_THEN_ARGUMENTS + CHECK + "\n\n" + textwrap.dedent(plugin))
    pytester.makepyfile(test_m=module(source, asks=""))

    # In the second collection of the session the collectors are new objects, whose node id has the reports of all of them from
    # the first.  Sequentially, as the test before.
    assert_error(run(selected), left_out(KEY, tests, KEY))


def test_class_is_checked_with_the_object_that_holds_the_selected_test(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(NUMBERED + MODULE_THEN_ARGUMENTS)
    pytester.makepyfile(test_m=module(class_k(TEST_1, "def test_2(self, number):\n    pass\n"), asks=""))

    # The second collection selects the class whole.  The class object of the first, whose test_2 has another node id, does not
    # count.  Sequentially, as the test before.
    result = run("test_m.py")
    assert_passed(result, 2)
    assert set(result.outcomes) == {f"{KEY}::test_1", f"{KEY}::test_2[2]"}


@pytest.mark.parametrize("conftest", [COLLECTS_AGAIN, ENDS_AGAIN], ids=["collects again", "ends the collection again"])
def test_collector_inside_a_class_that_failed_for_the_check_stays_failed(pytester, run, conftest):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE + conftest + COLLECTSTART)
    fails = block("describe_block", 'raise ValueError("the block fails")')
    pytester.makepyfile(test_m=module(class_k(TEST_1, fails), asks=""))

    # As test_collector_that_failed_to_collect_for_the_check_stays_failed, for a class: the error comes again, and the block is
    # not collected again.
    assert_error(run(f"{KEY}::test_1"), f"ERROR: {KEY}::describe_block: {FAILED}: E   ValueError: the block fails")
    for process, lines in collected(pytester, run).items():
        assert lines.count(f"{KEY}::describe_block") == 1, (process, lines)


@BOTH
def test_collector_inside_a_class_counts_with_the_report_of_another_object_of_its_node_id(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE + NUMBERED + "\n\ndef pytest_collection_modifyitems(items):\n    del items[1:]\n")
    # pytest leaves out the first argument of a function below a class.
    works = "def it_works(_, number):\n    pass\n"
    pytester.makepyfile(test_m=module(class_k(TEST_1, block("describe_block", works)), asks=""))

    # With --keep-duplicates, the three arguments make three objects of the class.  pytest collects the block of the second and
    # that of the third, and the hook, which divides the tests by their places, leaves only the test of the first class.  The
    # block of that one counts with the last report.
    result = run("--keep-duplicates", f"{KEY}::test_1", "test_m.py", "test_m.py")
    assert_error(result, "allows no partial selection", f"{KEY}::describe_block::it_works[2]")


@BOTH
def test_collector_counts_with_the_report_of_another_object_of_its_file_that_has_other_directories_above_it(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DESCRIBE)
    source = module(class_k(TEST_1, block("describe_block", IT_WORKS)), asks="")
    (pytester.mkpydir("pkg") / "test_p.py").write_text(source)
    (pytester.mkdir("sub") / "test_m.py").write_text(source)

    # With --pyargs, the name of a module and its path make two objects of the file.  Under the name of a module in a package, the
    # directory above the package is no collector, and under that of a module in no package, none is, and the file has its path
    # from the root directory as its name.  Each run collects the block in the class of the one, and test_1 in that of the other.
    for name, path in ("pkg.test_p", "pkg/test_p.py"), ("test_m", "sub/test_m.py"):
        result = run("--pyargs", "-k", "test_1", f"{name}::TestK::describe_block", f"{path}::TestK::test_1", "-o", "pythonpath=sub")
        assert_error(result, left_out(f"{path}::TestK", [f"{path}::TestK::describe_block::it_works"], f"{path}::TestK"))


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
def test_collector_with_the_node_id_of_the_one_around_it(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(WITH_A_NODE_ID_OF_ANOTHER)
    in_class = class_k(*(method(name) for name in ("test_1", "same_1", "file_1")))
    pytester.makepyfile(
        test_m=module(functions("test_a", "same_a", "file_a")),
        test_k=module('@pytest.mark.wave("mian")\n' + functions("test_top"), in_class, asks=""),
    )

    # Where pytest collected such a collector, its tests are tests of the group as any others.
    assert_error(run("-k", "test_a"), left_out("test_m.py", ["test_m.py::in_same_a", "test_m.py::in_file_a"], "test_m.py"))
    key = "test_k.py::TestK"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::in_same_1", "test_k.py::in_file_1"], key))
    # Where it did not, the node id of the collector has a report, that of the module or of the class.  Whether its tests count is
    # undecided (open item 28), but it does not count with those of the one around it: in these it would find itself again, and
    # those of the module are no tests of the class, so the undeclared wave of test_top is no error.
    for test in ("test_m.py::test_a", f"{key}::test_1"):
        result = run(test)
        assert result.ret in (pytest.ExitCode.OK, pytest.ExitCode.USAGE_ERROR), (result.ret, result.stdout.str())
        assert not any("test_top" in line for line in result.errors), result.errors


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
    pytester.makepyfile(test_g=module(functions("test_a", "test_b"), INIT, "class TestC:\n    def test_c(self):\n        pass\n"))

    # The class with __init__ fails to collect, and -x stops the collection at the next collector:
    # pytest ends the run as it ends it, sequentially with exit code 1, and pytest-xdist with 2.
    result = run("-x", *STRICT, "test_g.py")
    assert result.ret == (pytest.ExitCode.INTERRUPTED if run.parallel else pytest.ExitCode.TESTS_FAILED)
    assert no_partial_selection_reported(result)


#: Stands in for Ctrl-C while pytest collects the class TestC, once in each process.
CTRL_C = """
FIRED = []


def pytest_collectstart(collector):
    if collector.name == "TestC" and not FIRED:
        FIRED.append(collector.nodeid)
        raise KeyboardInterrupt
"""


@BOTH
def test_collection_that_ctrl_c_ends_is_not_checked(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(CTRL_C)
    source = module(functions("test_a", "test_b"), "class TestC:\n    def test_c(self):\n        pass\n")
    pytester.makepyfile(test_g=source)

    # The tests that the collection had reached are not the selection: no partial selection is reported.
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
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert len(result.errors) == 1 and error in result.errors[0]
    assert no_partial_selection_reported(result)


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
    result = run("test_m.py::test_a")
    assert result.ret == pytest.ExitCode.INTERNAL_ERROR
    assert no_partial_selection_reported(result)


#: A tryfirst wrapper of pytest_collection_modifyitems that catches the error of an implementation inside it.
CATCHES_AN_IMPLEMENTATION = """
import pytest


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems():
    try:
        return (yield)
    except ValueError:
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


def test_hook_that_catches_what_an_implementation_inside_it_raised_leaves_a_whole_collection(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(CATCHES_AN_IMPLEMENTATION)
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # The wrapper catches the error, so the collection is whole, and the partial selection ends the run.
    assert_error(run("test_m.py::test_a"), left_out("test_m.py", ["test_m.py::test_b"], "test_m.py"))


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
    session.perform_collect(["test_m.py"])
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
        pass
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
        import pytest


        @pytest.hookimpl(tryfirst=True)
        def pytest_collection(session):
            if session.config.getoption("dist", "no") != "no" and not hasattr(session.config, "workerinput"):
                return None
            try:
                raise LookupError("handled by a plugin around its collection")
            except LookupError:
                session.perform_collect()
            return True
        """
    )
    pytester.makepyfile(test_m=module(functions("test_a", "test_b")))

    # The exception that the plugin handles is pending when the wrapper is entered and at the end of the
    # collection alike: the collection is whole.  A note made at session start would be none.  The plugin
    # collects only in the processes that collect tests: in the controller of a parallel run as well, the
    # controller's own check would end the run, whatever the workers find.
    assert_error(run("test_m.py::test_a"), left_out("test_m.py", ["test_m.py::test_b"], "test_m.py"))


@BOTH
def test_wrapper_that_raises_before_its_yield_and_is_caught_leaves_a_whole_collection(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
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
