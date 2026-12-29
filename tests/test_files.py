"""Tests that another plugin collects from a file (architecture section 6, "File groups"; open item 23).

A test that no pytest.Module collected is grouped by its file: a group of the
kind "file" whose key is the node id of the file, apart from the module of the
same path.  That is a test that another plugin collects from a file
with a pytest.File of its own, as pytest-ruff and pytest-mypy collect a check
of each module and the example in pytest's documentation collects the tests
of a YAML file, and a test that a hook adds with no file above it.  pytest's
doctest collectors are modules, so doctests stay in the groups of their
modules, and a test that another plugin collects from a module with a
pytest.Module of its own is grouped by module as well (it carries the module's
markers only if that plugin gives them; open item 23).

The test environment has pytest-xdist only, so conftest files stand in for
such plugins.  The tests here hold in both ways of running.
"""
from __future__ import annotations

import os
import textwrap

import pytest

pytestmark = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

#: Stands in for pytest-ruff: one check of each test module, collected by a pytest.File of its own, beside the
#: module that pytest collects from the same path.  The check fails if the module says so.
CHECKS = textwrap.dedent(
    """
    import pytest


    class CheckFile(pytest.File):
        def collect(self):
            yield CheckItem.from_parent(self, name="check")


    class CheckItem(pytest.Item):
        def runtest(self):
            assert "# check: fail" not in self.path.read_text(), "the check failed"

        def reportinfo(self):
            return self.path, None, f"check of {self.path.name}"


    def pytest_collect_file(file_path, parent):
        if file_path.name.startswith("test_") and file_path.suffix == ".py":
            return CheckFile.from_parent(parent, path=file_path)
    """
)

#: Stands in for the YAML example of pytest's documentation: a test for each line "name: outcome" of a .data file.
DATA = textwrap.dedent(
    """
    import pytest


    class DataFile(pytest.File):
        def collect(self):
            for line in self.path.read_text().splitlines():
                name, _, outcome = line.partition(":")
                yield DataItem.from_parent(self, name=name.strip(), outcome=outcome.strip())


    class DataItem(pytest.Item):
        def __init__(self, *, outcome, **kwargs):
            super().__init__(**kwargs)
            self.outcome = outcome

        def runtest(self):
            assert self.outcome == "pass", self.outcome

        def reportinfo(self):
            return self.path, None, self.name


    def pytest_collect_file(file_path, parent):
        if file_path.name.startswith("test_") and file_path.suffix == ".data":
            return DataFile.from_parent(parent, path=file_path)
    """
)

#: Stands in for a plugin whose tests of a file sit under collectors of its own, and whose names may hold "::",
#: as the check test_m.py::ruff::format of pytest-ruff 0.5 does: a collector for each line "section: name ..." of a
#: .sections file, with a test for each name under it, and a test of the whole file named "all::format".  BASE stands
#: for the class of these collectors.
SECTIONS = textwrap.dedent(
    """
    import pytest


    class SectionsFile(pytest.File):
        def collect(self):
            for line in self.path.read_text().splitlines():
                section, _, names = line.partition(":")
                nodeid = f"{self.nodeid}::{section}"
                yield Section.from_parent(self, name=section, path=self.path, nodeid=nodeid, names=names.split())
            yield SectionItem.from_parent(self, name="all::format")


    class Section(BASE):
        def __init__(self, *, names, **kwargs):
            super().__init__(**kwargs)
            self.names = names

        def collect(self):
            for name in self.names:
                yield SectionItem.from_parent(self, name=name)


    class SectionItem(pytest.Item):
        def runtest(self):
            pass

        def reportinfo(self):
            return self.path, None, self.nodeid


    def pytest_collect_file(file_path, parent):
        if file_path.name.startswith("test_") and file_path.suffix == ".sections":
            return SectionsFile.from_parent(parent, path=file_path)
    """
)

INI = "[pytest]\nwaves = main\nwaves_default = main\n"


def value(kind: str, key: str, skip: object = None) -> dict[str, object]:
    """The attribute report.waves of a test of the wave main in this group."""
    return {"wave": "main", "group": {"kind": kind, "key": key}, "skip": skip}


def assert_groups(result, groups: dict[str, tuple[str, str]], skips: dict[str, dict] = {}) -> None:
    """Every report of each test carries its group; the setup report of a test in ``skips`` its skip."""
    assert {nodeid for nodeid, _ in result.attributes} == set(groups)
    for (nodeid, when), attribute in result.attributes.items():
        assert attribute == value(*groups[nodeid], skips.get(nodeid) if when == "setup" else None), (nodeid, when)


def test_check_of_a_module_is_in_a_file_group_apart_from_the_module(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(CHECKS)
    pytester.makepyfile(
        test_m="""
            def test_1():
                pass


            def test_2():
                pass
        """
    )

    result = run()

    # The check of test_m.py comes from a pytest.File of the plugin, not from the module, so it is in the
    # file group test_m.py, which is not the module group test_m.py.
    assert result.outcomes == {"test_m.py::check": "passed", "test_m.py::test_1": "passed", "test_m.py::test_2": "passed"}
    assert_groups(
        result,
        {
            "test_m.py::check": ("file", "test_m.py"),
            "test_m.py::test_1": ("module", "test_m.py"),
            "test_m.py::test_2": ("module", "test_m.py"),
        },
    )
    # Two groups and two workers, and every worker receives a test before any receives a second one: each
    # worker takes one of the groups.
    if run.parallel:
        assert result.worker_of("test_m.py::check") != result.worker_of("test_m.py::test_1")


@pytest.mark.parametrize("directory", ["", "pkg/"], ids=["module", "module in a package"])
def test_module_that_stops_on_failure_beside_the_check_of_a_plugin_is_no_error(pytester, run, directory):
    pytester.makeini(INI)
    # The checks go last, so that the check of test_m.py comes after the failure that stops the module.
    pytester.makeconftest(
        CHECKS
        + textwrap.dedent(
            """

            def pytest_collection_modifyitems(items):
                items.sort(key=lambda item: isinstance(item, CheckItem))
            """
        )
    )
    # A package is a directory above its modules, not a module: it does not make the check a test of the module.
    if directory:
        (pytester.path / directory).mkdir()
        (pytester.path / directory / "__init__.py").touch()
    path = f"{directory}test_m.py"
    (pytester.path / path).write_text(
        textwrap.dedent(
            """\
            import pytest

            pytestmark = pytest.mark.wave_group(by="module", stop_on_failure=True)


            def test_1():
                assert False


            def test_2():
                pass
            """
        )
    )

    result = run()

    # The check has no wave_group marker, while the module's tests stop on failure.  In one group they
    # would disagree, a configuration error.  In groups of their own, the module stops at the failure of
    # test_1, and the stop does not reach the file group with the same key: the check runs after it in a
    # sequential run, and in a parallel run on whichever worker takes its group.
    check, test_1, test_2 = f"{path}::check", f"{path}::test_1", f"{path}::test_2"
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {check: "passed", test_1: "failed", test_2: "skipped"}
    assert result.skip_reasons == {test_2: f"group '{path}' is stopped: {test_1} failed"}
    if not run.parallel:
        assert result.order == [test_1, test_2, check]
    module = ("module", path)
    cause = {"wave": "main", "group": {"kind": "module", "key": path}, "test": test_1}
    assert_groups(
        result,
        {check: ("file", path), test_1: module, test_2: module},
        {test_2: {"kind": "stopped", "cause": cause}},
    )


#: Where the files of the next test are.  Windows allows no ":" in the name of a directory.
BELOW = {"the root directory": ""}
if os.name != "nt":
    BELOW["a directory with colons in its name"] = "api::v1/"


@pytest.mark.parametrize("below", list(BELOW))
def test_test_that_answers_getparent_itself_is_in_the_file_group_of_its_file(pytester, run, below):
    pytester.makeini(INI)
    # Stands in for sybil, which collects the examples in texts and in docstrings.  Its tests are in no pytest.Module, and for
    # their fixtures they give their file for it; for a file, a class or a directory they give None.
    pytester.makeconftest(
        """
        import pytest


        class ExampleItem(pytest.Item):
            def getparent(self, cls):
                if cls is pytest.Module:
                    return self.parent
                if cls is pytest.Session:
                    return self.session

            def runtest(self):
                pass


        class ExampleFile(pytest.File):
            def collect(self):
                yield ExampleItem.from_parent(self, name="line:1,column:1")


        def pytest_collect_file(file_path, parent):
            if file_path.name in ("guide.rst", "test_m.py"):
                return ExampleFile.from_parent(parent, path=file_path)
        """
    )
    directory = pytester.path / BELOW[below]
    directory.mkdir(exist_ok=True)
    (directory / "guide.rst").write_text(">>> 1")
    (directory / "test_m.py").write_text(
        textwrap.dedent(
            """
            import pytest

            pytestmark = pytest.mark.wave_group(by="module", stop_on_failure=True, no_partial_selection=True)


            def test_1():
                pass


            def test_2():
                pass


            @pytest.mark.wave_group(by="class", no_partial_selection=True)
            class TestK:
                def test_3(self):
                    pass
            """
        )
    )

    result = run()

    # In one group with the tests of the module, the example of test_m.py would disagree with them, a configuration error.
    # Nor is its key the path that its node id names, which is cut in the name of a directory with colons, the same for both files.
    example, guide, test_m = "line:1,column:1", f"{BELOW[below]}guide.rst", f"{BELOW[below]}test_m.py"
    groups = {f"{file}::{example}": ("file", file) for file in (guide, test_m)}
    groups |= {f"{test_m}::{test}": ("module", test_m) for test in ("test_1", "test_2")}
    groups[f"{test_m}::TestK::test_3"] = "class", f"{test_m}::TestK"
    assert result.outcomes == dict.fromkeys(groups, "passed")
    assert_groups(result, groups)
    if not BELOW[below]:  # pytest takes no path with "::" as an argument
        # Alone, the example would be a part of a group that allows no partial selection.
        assert run(f"{test_m}::{example}").outcomes == {f"{test_m}::{example}": "passed"}


def test_tests_of_a_non_python_file_are_one_file_group_and_run_in_order(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(DATA)
    pytester.makefile(".data", test_data="a: pass\nb: pass\nc: pass\n")
    pytester.makepyfile(
        test_m="""
            def test_1():
                pass


            def test_2():
                pass
        """
    )

    result = run()

    # One file group, run in order by one process: on one worker in a parallel run.
    assert result.outcomes == {
        "test_data.data::a": "passed",
        "test_data.data::b": "passed",
        "test_data.data::c": "passed",
        "test_m.py::test_1": "passed",
        "test_m.py::test_2": "passed",
    }
    assert result.ran_together("test_data.data::a", "test_data.data::b", "test_data.data::c")
    data = ("file", "test_data.data")
    module = ("module", "test_m.py")
    assert_groups(
        result,
        {
            "test_data.data::a": data,
            "test_data.data::b": data,
            "test_data.data::c": data,
            "test_m.py::test_1": module,
            "test_m.py::test_2": module,
        },
    )


@pytest.mark.parametrize("base", ["pytest.Collector", "pytest.File"])
def test_tests_under_collectors_of_a_file_are_one_file_group(pytester, run, base):
    pytester.makeini(INI)
    pytester.makeconftest(SECTIONS.replace("BASE", base))
    pytester.makefile(".sections", test_x="a: one two\nb: three\n")

    plan = run("--waves-plan")
    result = run()

    # The key of the file group is the node id of the first pytest.File with the path of the file: not the node id of
    # the collector above the test, though it may be a pytest.File as well, nor the node id of the test up to its last
    # "::", which falls inside the name "all::format".
    tests = ["test_x.sections::a::one", "test_x.sections::a::two", "test_x.sections::b::three", "test_x.sections::all::format"]
    assert plan.plan == {"main": [("file group test_x.sections", tests)]}
    assert result.outcomes == dict.fromkeys(tests, "passed")
    assert result.ran_together(*tests)
    assert_groups(result, dict.fromkeys(tests, ("file", "test_x.sections")))


def test_test_in_a_collector_of_a_file_in_a_file_is_in_the_group_of_the_outer_file(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        import pytest


        class Check(pytest.Item):
            def runtest(self):
                pass

            def reportinfo(self):
                return self.path, None, self.name


        class Part(pytest.Collector):
            def collect(self):
                yield Check.from_parent(self, name="deep")


        class Inner(pytest.File):
            def collect(self):
                yield Part.from_parent(self, name="part")


        class Outer(pytest.File):
            def collect(self):
                yield Inner.from_parent(self, name="inner", path=self.path, nodeid=f"{self.nodeid}::inner")
                yield Check.from_parent(self, name="top")


        def pytest_collect_file(file_path, parent):
            if file_path.suffix == ".data":
                return Outer.from_parent(parent, path=file_path)
        """
    )
    pytester.makefile(".data", test_x="")

    file = ("file", "test_x.data")
    assert_groups(run(), {"test_x.data::inner::part::deep": file, "test_x.data::top": file})


def test_file_that_a_plugin_collects_in_another_is_a_group_of_its_own(pytester, run):
    pytester.makeini(INI)
    # A plugin for suites: a module, a class and a file of its own name the files that are collected in them.  And one that makes
    # a pytest.Module inside a module for a function describe_x, as pytest-describe does, with the path of the module.
    pytester.makeconftest(
        """
        import pytest


        class Case(pytest.Item):
            def runtest(self):
                pass

            def reportinfo(self):
                return self.path, None, self.name


        class Cases(pytest.File):
            def collect(self):
                for name in self.path.read_text().split():
                    if name.endswith(".cases"):
                        yield Cases.from_parent(self, path=self.path.parent / name)
                    else:
                        yield Case.from_parent(self, name=name)


        class Block(pytest.Module):
            def collect(self):
                yield Case.from_parent(self, name="it_works")


        def pytest_pycollect_makeitem(collector, name, obj):
            if name.startswith("included"):
                path = collector.path.with_name(obj)
                return (pytest.Module if path.suffix == ".py" else Cases).from_parent(collector, path=path)
            if name.startswith("describe_"):
                path = collector.path.with_name(collector.path.name)
                return Block.from_parent(collector, path=path, nodeid=f"{collector.nodeid}::{name}")
        """
    )
    stops = "import pytest\n\npytestmark = pytest.mark.wave_group(by=\"module\", stop_on_failure=True)\n\n"
    pytester.makepyfile(
        test_suite=stops
        + 'included_1 = "check_1.py"\nincluded_2 = "first.cases"\n\n'
        + 'class TestMore:\n    included = "check_2.py"\n\n'
        + "def test_own():\n    pass\n",
        check_1="def test_fails():\n    assert False\n\ndef describe_x():\n    pass\n",
        check_2="import pytest\n\npytestmark = pytest.mark.wave_group(by=\"module\")\n\ndef test_1():\n    pass\n",
    )
    pytester.makefile(".cases", first="one second.cases sub/first.cases", second="two")
    (pytester.mkdir("sub") / "first.cases").write_text("three")

    # The key is the node id of the first collector with the path of the file that is nearest above the test, and not of the first
    # of all, test_suite.py.  So the marker of check_2.py need not agree with that of test_suite.py, which reaches the tests of the
    # others, and the failure stops the tests of check_1.py alone.
    result = run("test_suite.py")
    stopped = "check_1.py::describe_x::it_works"
    groups = {
        "check_1.py::test_fails": ("module", "check_1.py"),
        stopped: ("module", "check_1.py"),
        "first.cases::one": ("file", "first.cases"),
        "second.cases::two": ("file", "second.cases"),
        "sub/first.cases::three": ("file", "sub/first.cases"),
        "check_2.py::test_1": ("module", "check_2.py"),
        "test_suite.py::test_own": ("module", "test_suite.py"),
    }
    others = {"check_1.py::test_fails": "failed", stopped: "skipped"}
    assert result.outcomes == {test: others.get(test, "passed") for test in groups}
    cause = {"wave": "main", "group": {"kind": "module", "key": "check_1.py"}, "test": "check_1.py::test_fails"}
    assert_groups(result, groups, {stopped: {"kind": "stopped", "cause": cause}})


def test_modules_that_a_plugin_makes_in_a_file_of_its_own_are_a_group_each(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(SECTIONS.replace("BASE", "pytest.Module"))
    pytester.makefile(".sections", test_x="a: one two\nb: three\n")

    # The key of a module group is the node id of the first pytest.Module with the path of the file, not that of the file.  The
    # test beside the modules has no module above it, so it is in the group of the file.
    a, b = ("module", "test_x.sections::a"), ("module", "test_x.sections::b")
    assert_groups(
        run(),
        {
            "test_x.sections::a::one": a,
            "test_x.sections::a::two": a,
            "test_x.sections::b::three": b,
            "test_x.sections::all::format": ("file", "test_x.sections"),
        },
    )


def test_key_is_the_node_id_that_a_plugin_gives_its_module_or_its_file(pytester, run):
    pytester.makeini(INI)
    # A plugin whose collectors of a file, one a pytest.Module and one a pytest.File, have node ids of their own, and which
    # gives the second test of each a node id that does not begin with that of its collector.
    pytester.makeconftest(
        """
        import pytest


        class Check(pytest.Item):
            def runtest(self):
                pass

            def reportinfo(self):
                return self.path, None, self.name


        def checks(collector):
            yield Check.from_parent(collector, name="one")
            yield Check.from_parent(collector, name="two", nodeid=f"elsewhere/{collector.path.name}::two")


        class Unit(pytest.Module):
            collect = checks


        class Data(pytest.File):
            collect = checks


        def pytest_collect_file(file_path, parent):
            kind = {".unit": Unit, ".data": Data}.get(file_path.suffix)
            if kind is not None:
                return kind.from_parent(parent, path=file_path, nodeid=f"{file_path.suffix[1:]}:{file_path.name}")
        """
    )
    for suffix in ("unit", "data"):
        (pytester.path / f"test_x.{suffix}").touch()

    # The key is neither the path of the file nor the path in the node id of a test.
    assert_groups(
        run(),
        {
            "unit:test_x.unit::one": ("module", "unit:test_x.unit"),
            "elsewhere/test_x.unit::two": ("module", "unit:test_x.unit"),
            "data:test_x.data::one": ("file", "data:test_x.data"),
            "elsewhere/test_x.data::two": ("file", "data:test_x.data"),
        },
    )


def test_wave_group_marker_that_a_hook_adds_to_a_test_of_a_file(pytester, run):
    pytester.makeini(INI)
    # A hook gives the tests of each data file a wave_group marker of its own.
    pytester.makeconftest(
        DATA
        + textwrap.dedent(
            """

            MARKERS = {
                "test_module.data": pytest.mark.wave_group(by="module"),
                "test_class.data": pytest.mark.wave_group(by="class"),
                "test_name.data": pytest.mark.wave_group("shared"),
                "test_function.data": pytest.mark.wave_group(by="function"),
            }


            def pytest_collection_modifyitems(items):
                for item in items:
                    if isinstance(item, DataItem):
                        item.add_marker(MARKERS[item.path.name])
            """
        )
    )
    for name in ("module", "class", "name", "function"):
        pytester.makefile(".data", **{f"test_{name}": "a: pass\nb: pass\n"})
    pytester.makepyfile(
        test_shared="""
            import pytest


            @pytest.mark.wave_group("shared")
            def test_1():
                pass
        """
    )

    result = run()

    # by="module" and by="class" give a test of a file its file group.  A name puts it in the named
    # group, here with a test of a module, and by="function" gives it a group of its own, as for any
    # test that is not a function of a module.
    assert set(result.outcomes.values()) == {"passed"}
    assert_groups(
        result,
        {
            "test_module.data::a": ("file", "test_module.data"),
            "test_module.data::b": ("file", "test_module.data"),
            "test_class.data::a": ("file", "test_class.data"),
            "test_class.data::b": ("file", "test_class.data"),
            "test_name.data::a": ("name", "shared"),
            "test_name.data::b": ("name", "shared"),
            "test_shared.py::test_1": ("name", "shared"),
            "test_function.data::a": ("function", "test_function.data::a"),
            "test_function.data::b": ("function", "test_function.data::b"),
        },
    )


def test_file_group_stops_at_its_first_failure(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        DATA
        + textwrap.dedent(
            """

            def pytest_collection_modifyitems(items):
                for item in items:
                    item.add_marker(pytest.mark.wave_group(by="module", stop_on_failure=True))
            """
        )
    )
    pytester.makefile(".data", test_data="first: pass\nsecond: fail\nthird: pass\n")

    plan = run("--waves-plan")
    result = run()

    # stop_on_failure, from a marker that a hook adds, stops the file group as it stops a module group.
    # The plan says so, and the reason tells the file group from the module group with the same key.
    assert plan.plan == {
        "main": [
            (
                "file group test_data.data (stop on failure)",
                ["test_data.data::first", "test_data.data::second", "test_data.data::third"],
            ),
        ],
    }
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {
        "test_data.data::first": "passed",
        "test_data.data::second": "failed",
        "test_data.data::third": "skipped",
    }
    assert result.skip_reasons == {"test_data.data::third": "file group 'test_data.data' is stopped: test_data.data::second failed"}
    data = ("file", "test_data.data")
    cause = {"wave": "main", "group": {"kind": "file", "key": "test_data.data"}, "test": "test_data.data::second"}
    assert_groups(
        result,
        {"test_data.data::first": data, "test_data.data::second": data, "test_data.data::third": data},
        {"test_data.data::third": {"kind": "stopped", "cause": cause}},
    )


def test_test_of_a_file_without_a_wave_needs_the_default_wave(pytester, run):
    pytester.makeini("[pytest]\nwaves = main\n")
    pytester.makeconftest(CHECKS)
    pytester.makepyfile(
        test_m="""
            import pytest

            pytestmark = pytest.mark.wave("main")


            def test_1():
                pass
        """
    )

    result = run()

    # The tests of the module have a wave marker, and the check has none.
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert result.errors == ["ERROR: test_m.py::check: the test has no wave marker and waves_default is not set"]
    assert result.outcomes == {}


def test_doctests_stay_in_the_groups_of_their_modules(pytester, run):
    pytester.makeini(INI)
    pytester.makepyfile(
        test_m='''
            import pytest

            pytestmark = pytest.mark.wave_group(by="module", stop_on_failure=True)


            def one():
                """
                >>> one()
                1
                """
                return 1


            def test_1():
                pass
        '''
    )
    pytester.makefile(".txt", doc=">>> 1 + 1\n2\n")

    result = run("--doctest-modules", "--doctest-glob=*.txt")

    # pytest's doctest collectors are modules.  The doctest of test_m.py reads the module's marker and is
    # in the module's group, so its tests agree on stop_on_failure, and the text file is a group as its module.
    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes == {"doc.txt::doc.txt": "passed", "test_m.py::test_m.one": "passed", "test_m.py::test_1": "passed"}
    assert_groups(
        result,
        {
            "doc.txt::doc.txt": ("module", "doc.txt"),
            "test_m.py::test_m.one": ("module", "test_m.py"),
            "test_m.py::test_1": ("module", "test_m.py"),
        },
    )


def test_test_that_a_module_collector_of_another_plugin_yields_is_in_the_group_of_its_module(pytester, run):
    pytester.makeini(INI)
    # Stands in for pytest-markdown-docs' collector of the code in docstrings: a pytest.Module of its own for
    # the path of the module, whose tests are plain pytest.Items.
    pytester.makeconftest(
        """
        import pytest


        class CodeModule(pytest.Module):
            def collect(self):
                yield CodeItem.from_parent(self, name="code")


        class CodeItem(pytest.Item):
            def runtest(self):
                pass

            def reportinfo(self):
                return self.path, None, self.name


        def pytest_collect_file(file_path, parent):
            if file_path.name == "test_m.py":
                return CodeModule.from_parent(parent, path=file_path)
        """
    )
    pytester.makepyfile(
        test_m="""
            def test_1():
                pass
        """
    )

    result = run()

    # The collector above the test decides, not the type of the test: a pytest.Module collected it, so it is
    # in the module group test_m.py, as a doctest is.
    assert result.outcomes == {"test_m.py::code": "passed", "test_m.py::test_1": "passed"}
    assert_groups(result, {"test_m.py::code": ("module", "test_m.py"), "test_m.py::test_1": ("module", "test_m.py")})


def test_test_that_a_hook_adds_without_a_file_is_grouped_by_the_path_in_its_node_id(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(
        """
        import pytest


        class StatusItem(pytest.Item):
            def runtest(self):
                pass

            def reportinfo(self):
                return self.path, None, self.name


        def pytest_collection_modifyitems(session, items):
            # The directories above the modules: the root directory, the directory sub and the package pkg.
            root, directory, package = (
                next(item.parent.parent for item in items if item.path.name == name)
                for name in ("test_m.py", "test_s.py", "test_p.py")
            )
            items.append(StatusItem.from_parent(session, name="status"))
            for parent in (root, directory, package):
                items.append(StatusItem.from_parent(parent, name="status"))
            # Tests with a node id of their own, which names a path below the one they are added under or beside it.
            for parent, nodeid in (
                (session, "checks/a.yaml::x"), (session, "checks/b.yaml::part::y"), (directory, "subway/c.yaml::z")
            ):
                items.append(StatusItem.from_parent(parent, name=nodeid[-1], nodeid=nodeid))
        """
    )
    pytester.makepyfile(
        test_m="""
            def test_1():
                pass
        """
    )
    for name in ("sub", "pkg"):
        (pytester.path / name).mkdir()
        (pytester.path / name / f"test_{name[0]}.py").write_text("def test_1():\n    pass\n")
    (pytester.path / "pkg" / "__init__.py").touch()

    result = run()

    # No item has a file above it.  The one under the session has the node id "::status", whose path
    # part, and so the key of its file group, is empty.  The one under the root directory has ".::status",
    # in the file group ".", which is not that of the session's item.  The one under the directory sub
    # has "sub::status", and the one under the package pkg "pkg::status": a package is not a module.  An item
    # to which the hook gives a node id of its own is in the group of the path that this names, whatever it is added under.
    assert result.outcomes == {
        "checks/a.yaml::x": "passed",
        "checks/b.yaml::part::y": "passed",
        "subway/c.yaml::z": "passed",
        "::status": "passed",
        ".::status": "passed",
        "sub::status": "passed",
        "pkg::status": "passed",
        "pkg/test_p.py::test_1": "passed",
        "sub/test_s.py::test_1": "passed",
        "test_m.py::test_1": "passed",
    }
    assert_groups(
        result,
        {
            "checks/a.yaml::x": ("file", "checks/a.yaml"),
            "checks/b.yaml::part::y": ("file", "checks/b.yaml"),
            "subway/c.yaml::z": ("file", "subway/c.yaml"),
            "::status": ("file", ""),
            ".::status": ("file", "."),
            "sub::status": ("file", "sub"),
            "pkg::status": ("file", "pkg"),
            "pkg/test_p.py::test_1": ("module", "pkg/test_p.py"),
            "sub/test_s.py::test_1": ("module", "sub/test_s.py"),
            "test_m.py::test_1": ("module", "test_m.py"),
        },
    )


# Windows allows no ":" in the name of a directory, so these tests are not defined there.
if os.name != "nt":

    def test_modules_and_files_of_a_directory_with_colons_in_its_name_are_groups_of_their_own(pytester, run):
        pytester.makeini(INI)
        # A hook makes the file groups of the .data files stop at their first failure.
        pytester.makeconftest(
            DATA
            + textwrap.dedent(
                """

                def pytest_collection_modifyitems(items):
                    for item in items:
                        if isinstance(item, DataItem):
                            item.add_marker(pytest.mark.wave_group(by="module", stop_on_failure=True))
                """
            )
        )
        directory = pytester.path / "api::v1"
        directory.mkdir()
        stops = 'import pytest\n\npytestmark = pytest.mark.wave_group(by="module", stop_on_failure=True)\n\n\n'
        (directory / "test_a.py").write_text(stops + "def test_1():\n    assert False\n\n\ndef test_2():\n    pass\n")
        (directory / "test_b.py").write_text("def test_1():\n    pass\n")
        (directory / "test_c.data").write_text("first: fail\nsecond: pass\n")
        (directory / "test_d.data").write_text("first: pass\n")

        result = run()

        # The key of a module or file group is the node id that pytest gives the module or the file, not the node id of the
        # test up to its first "::", which falls inside the name of the directory: under one key, the two modules would
        # disagree on stop_on_failure, and the stop of one file would reach the other.
        assert result.outcomes == {
            "api::v1/test_a.py::test_1": "failed",
            "api::v1/test_a.py::test_2": "skipped",
            "api::v1/test_b.py::test_1": "passed",
            "api::v1/test_c.data::first": "failed",
            "api::v1/test_c.data::second": "skipped",
            "api::v1/test_d.data::first": "passed",
        }
        skips = {}
        for test, kind, path, failed in [
            ("api::v1/test_a.py::test_2", "module", "api::v1/test_a.py", "test_1"),
            ("api::v1/test_c.data::second", "file", "api::v1/test_c.data", "first"),
        ]:
            cause = {"wave": "main", "group": {"kind": kind, "key": path}, "test": f"{path}::{failed}"}
            skips[test] = {"kind": "stopped", "cause": cause}
        assert_groups(
            result,
            {
                "api::v1/test_a.py::test_1": ("module", "api::v1/test_a.py"),
                "api::v1/test_a.py::test_2": ("module", "api::v1/test_a.py"),
                "api::v1/test_b.py::test_1": ("module", "api::v1/test_b.py"),
                "api::v1/test_c.data::first": ("file", "api::v1/test_c.data"),
                "api::v1/test_c.data::second": ("file", "api::v1/test_c.data"),
                "api::v1/test_d.data::first": ("file", "api::v1/test_d.data"),
            },
            skips,
        )

    def test_tests_that_a_hook_adds_under_directories_with_colons_in_their_names_are_groups_of_their_own(pytester, run):
        pytester.makeini(INI)
        pytester.makeconftest(
            """
            import pytest


            class StatusItem(pytest.Item):
                def runtest(self):
                    pass

                def reportinfo(self):
                    return self.path, None, self.name


            def pytest_collection_modifyitems(items):
                for directory in [item.parent.parent for item in items]:
                    items.append(StatusItem.from_parent(directory, name="status"))
            """
        )
        for path in ("api::v1", "web/api::v2"):
            (pytester.path / path).mkdir(parents=True)
            (pytester.path / path / f"test_{path[-2:]}.py").write_text("def test_1():\n    pass\n")
        (pytester.path / "web/api::v2/__init__.py").touch()

        # The key is the node id of the directory that the test is added under, a package or not, and not that of one above.
        assert_groups(
            run(),
            {
                "api::v1::status": ("file", "api::v1"),
                "web/api::v2::status": ("file", "web/api::v2"),
                "api::v1/test_v1.py::test_1": ("module", "api::v1/test_v1.py"),
                "web/api::v2/test_v2.py::test_1": ("module", "web/api::v2/test_v2.py"),
            },
        )


def test_plan_and_reason_tell_file_and_named_groups_from_the_module_group_of_the_same_key(pytester, run):
    pytester.makeini(INI)
    pytester.makeconftest(CHECKS)
    pytester.makepyfile(
        test_m="""
            def test_1():
                pass
        """,
        test_n="""
            import pytest

            pytestmark = pytest.mark.wave_group("test_m.py", stop_on_failure=True)


            def test_1():
                assert False


            def test_2():
                pass
        """,
    )

    plan = run("--waves-plan")
    result = run()

    # The module group test_m.py, the file group of its check and the group named "test_m.py" have the same
    # key.  The plan and the skip reason of a stop say the kind of the last two.
    assert plan.plan == {
        "main": [
            ("file group test_m.py", ["test_m.py::check"]),
            ("test_m.py", ["test_m.py::test_1"]),
            ("file group test_n.py", ["test_n.py::check"]),
            ("named group test_m.py (stop on failure)", ["test_n.py::test_1", "test_n.py::test_2"]),
        ],
    }
    assert result.skip_reasons == {"test_n.py::test_2": "named group 'test_m.py' is stopped: test_n.py::test_1 failed"}


def test_configuration_error_for_tests_of_a_group_that_disagree_says_the_kind_of_a_file_or_named_group(pytester, run):
    pytester.makeini(INI)
    # Stands in for pytest-ruff and pytest-mypy together: two checks of each test module, collected by a
    # pytest.File of its own.  A hook makes the first check of test_m.py stop on failure, and not the second.
    pytester.makeconftest(
        """
        import pytest


        class ChecksFile(pytest.File):
            def collect(self):
                yield CheckItem.from_parent(self, name="ruff")
                yield CheckItem.from_parent(self, name="mypy")


        class CheckItem(pytest.Item):
            def runtest(self):
                pass

            def reportinfo(self):
                return self.path, None, self.name


        def pytest_collect_file(file_path, parent):
            if file_path.name.startswith("test_") and file_path.suffix == ".py":
                return ChecksFile.from_parent(parent, path=file_path)


        def pytest_collection_modifyitems(items):
            for item in items:
                if item.nodeid == "test_m.py::ruff":
                    item.add_marker(pytest.mark.wave_group(by="module", stop_on_failure=True))
        """
    )
    pytester.makepyfile(
        test_m="""
            def test_1():
                pass
        """,
        test_n="""
            import pytest


            @pytest.mark.wave_group("test_n.py", stop_on_failure=True)
            def test_1():
                pass


            @pytest.mark.wave_group("test_n.py")
            def test_2():
                pass
        """,
        test_o="""
            import pytest

            pytestmark = pytest.mark.wave_group(by="module", stop_on_failure=True)


            def test_1():
                pass


            @pytest.mark.wave_group(by="module")
            def test_2():
                pass
        """,
    )

    # The run ends at the first group whose tests disagree, so each module is run on its own.  The file
    # group of the checks of test_m.py and the group named "test_n.py" have the key of a module group, and
    # the error says their kind, as the plan and the reason of a stop do; that of a module group reads as
    # before.
    end = "of wave 'main', but only the first has stop_on_failure=True: the tests of a group must agree on it"
    errors = {
        "test_m.py": f"ERROR: test_m.py::ruff and test_m.py::mypy are in one file group, 'test_m.py' {end}",
        "test_n.py": f"ERROR: test_n.py::test_1 and test_n.py::test_2 are in one named group, 'test_n.py' {end}",
        "test_o.py": f"ERROR: test_o.py::test_1 and test_o.py::test_2 are in one group, 'test_o.py' {end}",
    }
    for path, error in errors.items():
        result = run(path)
        assert result.ret == pytest.ExitCode.USAGE_ERROR, path
        assert result.errors == [error]
        assert result.outcomes == {}
