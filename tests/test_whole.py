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
again or by calling pytest_collection_finish once more: a worker would send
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
of pytest-xdist; decision 22).
"""
from __future__ import annotations

import os
import pathlib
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

    # The path of the module from the directory of the run, and the rest of the node id of the class.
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

    # The class comes from the key of the group, not from the node id of the test left out.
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
    "a file with a bracket": ("sub/test_x[1].py", "sub", "."),
    "a directory with a bracket and a file with an @ first": ("a[1]/@p_test.py", "a[1]", "./@p_test.py"),
}
if os.name != "nt":
    NO_ARGUMENT |= {
        "a directory with colons": ("api::v1/test_p.py", "api::v1", "test_p.py"),
        "a file with colons": ("sub/test_x::y.py", "sub", "."),
    }


@BOTH
@pytest.mark.parametrize("by", ["module", "class"])
@pytest.mark.parametrize("case", list(NO_ARGUMENT))
def test_error_gives_a_command_for_another_directory_where_pytest_takes_no_path_to_the_file(
    pytester, run, monkeypatch, case, by
):
    path, directory, argument = NO_ARGUMENT[case]
    pytester.makeini(INI)
    if by == "module":
        source, key = module(functions("test_1", "test_2")), path
    else:
        tests = "    def test_1(self):\n        pass\n\n    def test_2(self):\n        pass\n"
        source = module(f'@pytest.mark.wave_group(by="class", no_partial_selection=True)\nclass TestK:\n{tests}', asks="")
        key = f"{path}::TestK"
        argument += "::TestK" if argument != "." else ""
    file = pytester.path / path
    file.parent.mkdir()
    file.write_text(source)
    (file.parent / "test_other.py").write_text(functions("test_o"))
    others = ", which runs the other tests there as well" if argument == "." else ""
    note = '(pytest takes no path with "[" or "::" as an argument)'

    command = f"{argument} in the directory '{directory}'{others} {note}"
    assert_error(run("-k", "test_1"), left_out(key, [f"{key}::test_2"], command))
    # The directory is given from the directory of the run, not from the root directory.
    monkeypatch.chdir(pytester.mkdir("elsewhere"))
    command = f"{argument} in the directory '../{directory}'{others} {note}"
    assert_error(run("-k", "test_1", ".."), left_out(key, [f"{key}::test_2"], command))
    # In that directory, the command runs the whole group, and with the directory as its argument the other tests there.
    monkeypatch.chdir(file.parent)
    result = run(argument)
    assert_passed(result, 3 if argument == "." else 2)
    assert {f"{key}::test_1", f"{key}::test_2"} <= set(result.outcomes)


@BOTH
@pytest.mark.parametrize(
    "path, directory, argument",
    [
        # From the directory of the run, the path has no "[".
        pytest.param("a[1]/test_p.py", "a[1]/sub", "../test_p.py", id="below a directory with a bracket"),
        # pytest reads an argument that begins with "-" as options, and one that begins with "@" as a file of arguments.
        pytest.param("-x/test_p.py", ".", "./-x/test_p.py", id="a directory with a hyphen first"),
        pytest.param("@scope/test_p.py", ".", "./@scope/test_p.py", id="a directory with an @ first"),
    ],
)
def test_path_in_the_error_is_one_that_pytest_takes_in_the_directory_of_the_run(
    pytester, run, monkeypatch, path, directory, argument
):
    pytester.makeini(INI)
    (pytester.path / path).parent.mkdir()
    (pytester.path / path).write_text(module(functions("test_1", "test_2")))
    (pytester.path / directory).mkdir(exist_ok=True)
    monkeypatch.chdir(pytester.path / directory)

    result = run("-k", "test_1", *([] if directory == "." else [".."]))
    assert_error(result, left_out(path, [f"{path}::test_2"], argument))
    assert_passed(run(argument), 2)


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
            @pytest.mark.wave_group(by="class", no_partial_selection=True)
            class TestOther:
                def test_o(self):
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
    assert_error(run("test_f.py::test_top"), disagree("test_f.py::test_k", "test_f.py::test_top", "test_f.py"))
    assert_error(run("test_c.py::test_top"), disagree("test_c.py::TestK::test_k", "test_c.py::test_top", "test_c.py"))
    assert_error(run("test_b.py::test_top"), disagree("test_b.py::TestK::test_k", "test_b.py::test_top", "test_b.py"))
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


@BOTH
def test_module_collected_twice_counts_with_the_children_of_its_last_report(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n"))

    # With --keep-duplicates, the path of the module and then the node id of a function collect one Module
    # object twice, with new children each time: the first report is made while pytest matches the node id,
    # the last when it collects the module for its path, and pytest collects the class of the last only.
    # The children of the last report are the ones kept.  With those of the first, the check would meet a
    # class object that has no report while its node id has one: it would not be collected again, and its
    # test, which -k leaves out, would not be found.
    result = run("--keep-duplicates", "-k", "test_a", "test_m.py", "test_m.py::test_a")
    assert_error(result, left_out("test_m.py", ["test_m.py::TestC::test_c"], "test_m.py"))


@BOTH
def test_two_module_objects_of_a_file_are_both_module_collectors_of_it(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(test_m=module(functions("test_a"), "class TestC:\n    def test_c(self):\n        pass\n"))

    # With --keep-duplicates, the node id of a function and then the path of the module make two Module
    # objects of the file, and pytest collects the class of the second only.  The tests of the group come
    # from the reports of both: -k leaves out the test of the class.
    result = run("--keep-duplicates", "-k", "test_a", "test_m.py::test_a", "test_m.py")
    assert_error(result, left_out("test_m.py", ["test_m.py::TestC::test_c"], "test_m.py"))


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

#: A plugin that ends the collection once more after a configuration error of the collection.
ENDS_AGAIN = """
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    try:
        session.perform_collect()
    except pytest.UsageError:
        pass
    session.config.hook.pytest_collection_finish(session=session)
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

    # The class fails to collect for the check, and the conftest catches the error.  When the check reaches
    # the class again, in the second collection or at the second end of the first, the error comes again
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
    "a block that fails to collect": (
        block("describe_block", 'raise ValueError("the block fails")'),
        f"{KEY}::describe_block: collected to find the tests of a group that allows no partial selection, and it failed to collect",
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
