"""Files with one node id (architecture section 6, "Files with one node id"; open item 25).

pytest makes a node id relative to the root directory, and for a file outside
it relative to the closest collection argument of the run at or above the
file, "" for a file that is such an argument itself.  So two files can have
one node id.  pytest-waves tells tests and groups apart by their node ids, so
it would take the tests and groups of such files for one.  A run that it
takes part in, in which two files that reported have one node id, ends
during collection with a configuration error, before any marker is
classified.

Two tests of one file can have one node id as well, as two cases of stacked
parametrize markers, or a doctest and the function of its name (open item
28).  They are an error where they are in two groups of the run, which can
differ by the wave alone, since a report says only the node id.

The projects keep their configuration file where it is not above the tests, so
that test files are outside the root directory. The tests run in both ways of
running (BOTH), except those with a conftest that makes the session collect
more than once, since a worker would send its test list again (open item 26),
and the one of a collection that -x stops, which pytest-xdist ends without a
configuration error (open item 11; test_parallel.py has such a run with an
undeclared wave). No test asserts the accepted limits: tests that a hook adds
without a file, under two directories with one node id, are still taken for
one, and so are two files where a wrapper of a conftest makes the report of one
in place of pytest's own; and a file to which a hook gives a relative path is
taken for another one than the module of that path where the current directory
is another one.

Two tests give no configuration file at or above the common directory of
their arguments, so that pytest takes that of the first argument.  They hold
only while neither their project nor a directory above it has a file that
pytest's search for the root directory reads, and they check that first
(no_configuration_above).
"""
from __future__ import annotations

import os
from pathlib import Path

import iniconfig
import pytest

BOTH = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

#: The configuration file of a project, which the tests keep in a directory that is not above the test files.
WAVES = "[pytest]\nwaves = first second\nwaves_default = first\n"

#: With it, files of one name in two directories can both be imported: without it, and without packages, the
#: second fails to collect with pytest's "import file mismatch".  It counts all the same
#: (test_file_that_fails_to_collect_counts), so the run ends with this error and has a collection error besides.
IMPORTLIB = WAVES + "addopts = --import-mode=importlib\n"


def project(pytester, files: dict[str, str], *, ini: str = WAVES, at: str = "project") -> None:
    """Write the files, by their paths from the directory of the test, and the configuration file in ``at``."""
    for name, text in {**files, f"{at}/pytest.ini": ini}.items():
        path = pytester.path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def module(wave: str, *names: str, fail: str = "") -> str:
    """A test module in a wave, with these tests, of which ``fail`` fails."""
    body = f"import pytest\n\npytestmark = pytest.mark.wave({wave!r})\n"
    for name in names:
        body += f"\n\ndef {name}():\n    assert {name != fail}\n"
    return body


def one_node_id(first: str, second: str, nodeid: str, root: str) -> str:
    """The error for two files with one node id: the files and the root directory from the directory of the run."""
    return (
        f"ERROR: {first} and {second} have the same node id, {nodeid!r}: pytest makes a node id relative to the root "
        f"directory ({root}), and for a file outside it relative to an argument of the run, and pytest-waves tells "
        "tests and groups apart by their node ids. Choose a root directory above both files: a configuration file in a "
        "directory above both, or --rootdir together with -c and the configuration file"
    )


#: The files that pytest's search for the root directory reads in a directory (_pytest/config/findpaths.py in pytest
#: 9.0.0 and 9.2.0).  These count whatever they hold ...
ANY_CONTENT = ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "setup.py")
#: ... and these with one of these sections, or when they cannot be read, with which pytest fails.
WITH_SECTION = {"tox.ini": ("pytest",), "setup.cfg": ("tool:pytest", "pytest")}


def no_configuration_above(project: Path) -> None:
    """Skip the test if the project or a directory above it has a file that pytest's search would read.

    A test that gives no configuration file at or above the common directory
    of its arguments relies on pytest taking that of the first argument.
    pytest does so only when no directory up to the root of the file system
    has one of the files that it reads to find the root directory.  With such
    a file, left in the temporary directory for example, the test would fail
    for a reason that is not its own, and under the mutation check every
    entry that runs after that would count as killed.  So the test is
    skipped, and the reason names the file.  Where the environment variable
    CI is set, it fails instead: a run of CI must not pass without it
    (section 6 of docs/design/pytest-waves-architecture-plan.md).
    """
    for directory in (project, *project.parents):
        found = [directory / name for name in ANY_CONTENT if (directory / name).is_file()]
        for name, sections in WITH_SECTION.items():
            path = directory / name
            if path.is_file():
                try:
                    counts = any(section in iniconfig.IniConfig(str(path)).sections for section in sections)
                except (OSError, ValueError, iniconfig.ParseError):
                    counts = True
                if counts:
                    found.append(path)
        if found:
            reason = (
                f"{found[0]} is at or above the project of this test, and pytest reads it to find its root directory, "
                "so it would not take the configuration file of the first argument: remove the file and run again"
            )
            if os.environ.get("CI"):
                pytest.fail(reason)
            pytest.skip(reason)


def assert_error(result, error: str) -> None:
    """The run ended during collection with this configuration error alone, and no test ran."""
    assert result.ret == pytest.ExitCode.USAGE_ERROR, (result.ret, result.errors, result.outcomes)
    assert result.errors == [error]
    assert result.outcomes == {}


# -------------------------------------------------------------------------------------------- where it happens


@BOTH
def test_two_files_given_outside_the_root_directory_are_a_configuration_error(pytester, run, monkeypatch):
    project(
        pytester,
        {
            "o1/test_x.py": module("first", "test_1", "test_2", fail="test_1"),
            "o2/test_y.py": module("second", "test_1", "test_2"),
        },
    )
    monkeypatch.chdir(pytester.path / "project")

    # Each file is an argument itself, outside the root directory, so its node id is "", and the tests of
    # both are "::test_1" and "::test_2".  Without the error, the failure in wave first would block nothing:
    # every test would count in the wave of the file that pytest collected last.
    result = run("-c", "pytest.ini", "../o1/test_x.py", "../o2/test_y.py")
    assert_error(result, one_node_id("../o1/test_x.py", "../o2/test_y.py", "", "."))


@BOTH
def test_two_modules_whose_tests_have_other_names_are_a_configuration_error(pytester, run):
    project(
        pytester,
        {
            "tests/test_a.py": module("first", "test_a1", "test_a2", fail="test_a1"),
            "tests/test_b.py": module("first", "test_b1"),
        },
    )

    # The modules have one node id, their tests do not: no test is taken for another, but the modules would
    # be one group.  So the files are compared, not the tests.  The run starts in the directory above the
    # root directory, and the error names the files and the root directory from there.
    result = run("-c", "project/pytest.ini", "tests/test_a.py", "tests/test_b.py")
    assert_error(result, one_node_id("tests/test_a.py", "tests/test_b.py", "", "project"))


@BOTH
def test_two_directories_outside_the_root_directory_are_a_configuration_error(pytester, run, monkeypatch):
    project(
        pytester,
        {
            "a/tests/test_api.py": module("first", "test_1", fail="test_1"),
            "b/tests/test_api.py": module("second", "test_1"),
        },
        ini=IMPORTLIB,
    )
    monkeypatch.chdir(pytester.path / "project")

    # The node id of each file is relative to the directory that is given: "tests/test_api.py" twice.
    result = run("-c", "pytest.ini", "../a", "../b")
    assert_error(
        result, one_node_id("../a/tests/test_api.py", "../b/tests/test_api.py", "tests/test_api.py", ".")
    )


@BOTH
def test_two_services_whose_only_configuration_file_is_in_the_first_are_a_configuration_error(pytester, run):
    no_configuration_above(pytester.path)
    project(
        pytester,
        {
            "svc_a/tests/test_api.py": module("first", "test_1", fail="test_1"),
            "svc_b/tests/test_api.py": module("second", "test_1"),
        },
        ini=IMPORTLIB,
        at="svc_a",
    )

    # No option is given: no configuration file is in the common directory of the arguments or above it,
    # so pytest takes that of svc_a, and svc_a as the root directory, and svc_b is outside it.
    result = run("svc_a", "svc_b")
    assert_error(
        result, one_node_id("svc_a/tests/test_api.py", "svc_b/tests/test_api.py", "tests/test_api.py", "svc_a")
    )


#: Stands in for a plugin that collects the tests of a non-Python file with a pytest.File of its own, as the
#: stand-in of test_files.py does: one test for each line of a .data file.
DATA = """
import pytest


class DataFile(pytest.File):
    def collect(self):
        for name in self.path.read_text().split():
            yield DataItem.from_parent(self, name=name)


class DataItem(pytest.Item):
    def runtest(self):
        pass


def pytest_collect_file(file_path, parent):
    if file_path.suffix == ".data":
        return DataFile.from_parent(parent, path=file_path)
"""


@BOTH
def test_two_files_of_another_plugin_are_a_configuration_error(pytester, run, monkeypatch):
    project(pytester, {"data/conftest.py": DATA, "data/o1/test_a.data": "check\n", "data/o2/test_b.data": "check\n"})
    monkeypatch.chdir(pytester.path / "project")

    # Files of every kind count, not only modules: without the error, the two tests "::check" would be one.
    result = run("-c", "pytest.ini", "../data/o1/test_a.data", "../data/o2/test_b.data")
    assert_error(result, one_node_id("../data/o1/test_a.data", "../data/o2/test_b.data", "", "."))


#: Another stand-in, which gives the file whose path ends with NAME a str as its path, where pytest has a pathlib.Path.
STR = """
import pytest


class Check(pytest.Item):
    def runtest(self):
        pass


class Checks(pytest.File):
    def collect(self):
        return [Check.from_parent(self, name="check")]


def pytest_collect_file(file_path, parent):
    is_str = file_path.as_posix().endswith(NAME)
    if is_str or file_path.suffix == ".data":
        checks = Checks.from_parent(parent, path=file_path)
        if is_str:
            checks.path = str(file_path)
        return checks
"""


@BOTH
@pytest.mark.parametrize("name", ["o1/a.data", "o2/a.data"], ids=["the first", "the second"])
def test_two_files_of_which_one_has_a_str_as_its_path_are_a_configuration_error(pytester, run, monkeypatch, name):
    project(pytester, {"data/conftest.py": STR.replace("NAME", repr(name)), "data/o1/a.data": "", "data/o2/a.data": ""})
    monkeypatch.chdir(pytester.path / "project")

    # The arguments are the directories, since pytest does not find a file with a str as its path that is one itself.
    result = run("-c", "pytest.ini", "../data/o1", "../data/o2")
    assert_error(result, one_node_id("../data/o1/a.data", "../data/o2/a.data", "a.data", "."))


# ------------------------------------------------------------------------------------------------ what counts


@BOTH
def test_two_files_that_a_plugin_collects_in_others_are_a_configuration_error(pytester, run):
    includes = """
import pytest


def pytest_pycollect_makeitem(collector, name, obj):
    if name == "included":
        return pytest.Module.from_parent(collector, path=collector.path.with_name(obj))
"""
    files = {
        "project/includes.py": includes,
        "a/test_a.py": 'included = "part.py"\n',
        "a/part.py": module("first", "test_1"),
        "b/test_b.py": 'included = "part.py"\n',
        "b/part.py": module("second", "test_1"),
    }
    project(pytester, files, ini=IMPORTLIB)

    # Outside the root directory, a file has its path from the argument as its node id, so the two that are included have one.
    result = run("-c", "project/pytest.ini", "--rootdir=project", "-p", "includes", "-o", "pythonpath=.", "a", "b")
    assert_error(result, one_node_id("a/part.py", "b/part.py", "part.py", "project"))


@BOTH
def test_file_whose_tests_are_all_deselected_counts(pytester, run):
    project(pytester, {"tests/test_a.py": module("first", "test_a1"), "tests/test_b.py": module("first", "test_b1")})

    # Every file that reported during collection counts, not only those with a selected test.
    result = run("-c", "project/pytest.ini", "-k", "test_a1", "tests/test_a.py", "tests/test_b.py")
    assert_error(result, one_node_id("tests/test_a.py", "tests/test_b.py", "", "project"))


@BOTH
def test_run_whose_tests_are_all_deselected_gives_the_error(pytester, run, monkeypatch):
    project(pytester, {"o1/test_x.py": module("first", "test_1"), "o2/test_y.py": module("second", "test_1")})
    monkeypatch.chdir(pytester.path / "project")

    # The files are compared whatever is selected, also where nothing is: without the error, the run would
    # end as one that selected no test (exit code 5).
    result = run("-c", "pytest.ini", "-k", "nomatch", "../o1/test_x.py", "../o2/test_y.py")
    assert_error(result, one_node_id("../o1/test_x.py", "../o2/test_y.py", "", "."))


@BOTH
def test_file_that_fails_to_collect_counts(pytester, run, monkeypatch):
    project(
        pytester,
        {
            "o1/test_x.py": module("first", "test_1"),
            "o2/test_y.py": 'raise ImportError("this module cannot be imported")\n',
        },
    )
    monkeypatch.chdir(pytester.path / "project")

    # A file counts once pytest has made a collection report for it, whatever the report.  The
    # configuration error ends the run (exit code 4) in place of pytest's ending for collection errors (2),
    # and pytest reports the collection error as well.
    result = run("-c", "pytest.ini", "../o1/test_x.py", "../o2/test_y.py")
    assert_error(result, one_node_id("../o1/test_x.py", "../o2/test_y.py", "", "."))
    assert result.collection_errors


@BOTH
def test_file_that_is_skipped_during_collection_counts(pytester, run, monkeypatch):
    project(
        pytester,
        {
            "o1/test_x.py": module("first", "test_1"),
            "o2/test_y.py": 'import pytest\n\npytest.importorskip("a_module_that_is_not_installed")\n',
        },
    )
    monkeypatch.chdir(pytester.path / "project")

    result = run("-c", "pytest.ini", "../o1/test_x.py", "../o2/test_y.py")
    assert_error(result, one_node_id("../o1/test_x.py", "../o2/test_y.py", "", "."))


@BOTH
def test_file_that_lf_skips_counts(pytester, run, monkeypatch):
    no_configuration_above(pytester.path)
    project(
        pytester,
        {
            "project/tests/test_api.py": module("first", "test_1", fail="test_1"),
            "other/tests/test_api.py": module("second", "test_2"),
        },
        ini=IMPORTLIB,
    )
    monkeypatch.chdir(pytester.path / "project")

    # A run of the file inside the root directory alone, whose test fails, fills the cache of --lf.
    assert run("tests").outcomes == {"tests/test_api.py::test_1": "failed"}
    # --lf then skips the other file, which has the same node id, with an empty report: it counts.
    result = run("--lf", "tests", "../other")
    assert_error(
        result, one_node_id("tests/test_api.py", "../other/tests/test_api.py", "tests/test_api.py", ".")
    )


#: A plugin that collects each argument of the run in a collection of its own.
EACH_ARGUMENT_IN_ITS_OWN_COLLECTION = """
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    for argument in session.config.args:
        session.perform_collect([argument])
    return True
"""


def test_file_that_an_earlier_collection_of_the_session_reported_counts(pytester, run, monkeypatch):
    project(
        pytester,
        {
            "o1/conftest.py": EACH_ARGUMENT_IN_ITS_OWN_COLLECTION,
            "o1/test_x.py": module("first", "test_a"),
            "o2/test_y.py": module("second", "test_b"),
        },
    )
    monkeypatch.chdir(pytester.path / "project")

    # The files are those of the copy of the collection, which is kept for the session (open item 21,
    # decision 25): the second collection has one file, and the first had the other.  Sequentially: a worker
    # that ends a collection more than once sends its test list again (open item 26).
    result = run("-c", "pytest.ini", "../o1/test_x.py", "../o2/test_y.py")
    assert_error(result, one_node_id("../o1/test_x.py", "../o2/test_y.py", "", "."))


@BOTH
@pytest.mark.parametrize("option", ["--collect-only", "--waves-plan"])
def test_options_that_run_no_test_give_the_error(pytester, run, monkeypatch, option):
    project(pytester, {"o1/test_x.py": module("first", "test_1"), "o2/test_y.py": module("second", "test_1")})
    monkeypatch.chdir(pytester.path / "project")

    result = run(option, "-c", "pytest.ini", "../o1/test_x.py", "../o2/test_y.py")
    assert_error(result, one_node_id("../o1/test_x.py", "../o2/test_y.py", "", "."))


def test_collection_that_x_stops_gives_the_error_for_the_files_that_reported(pytester, run, monkeypatch):
    project(
        pytester,
        {
            "o1/test_x.py": module("first", "test_1"),
            "o2/test_y.py": 'raise ImportError("this module cannot be imported")\n',
        },
    )
    monkeypatch.chdir(pytester.path / "project")

    # The collection error is that of the last collector, so -x is stopping the collection when it ends:
    # it is not whole, and a partial selection would not be checked.  This error is, from the files that
    # reported.  Sequentially: pytest-xdist ends such a run itself, without a configuration error, as
    # test_parallel.py shows for an undeclared wave.
    result = run("-x", "-c", "pytest.ini", "../o1/test_x.py", "../o2/test_y.py")
    assert_error(result, one_node_id("../o1/test_x.py", "../o2/test_y.py", "", "."))


# ---------------------------------------------------------------------------------------------- what is no error


@BOTH
def test_file_of_which_pytest_makes_no_report_does_not_count(pytester, run, monkeypatch):
    project(pytester, {"o1/test_x.py": module("first", "test_1"), "o2/test_y.py": "raise SystemExit(1)\n"})
    monkeypatch.chdir(pytester.path / "project")

    # The collection of the second file has started, and it ends the run with an exception of which pytest makes no report, as
    # Ctrl-C does.  The run ends as without pytest-waves, and shows the exception.  In parallel, the exit code of
    # pytest-xdist is that of an internal error or not, depending on which worker ends first.
    result = run("-c", "pytest.ini", "../o1/test_x.py", "../o2/test_y.py", internal_error=True)
    assert result.errors == []
    assert result.ret == pytest.ExitCode.INTERNAL_ERROR or (result.workers and result.ret != pytest.ExitCode.USAGE_ERROR)
    assert "SystemExit" in result.stdout.str() + result.stderr.str()


@BOTH
def test_one_file_given_twice_is_no_error(pytester, run, monkeypatch):
    project(pytester, {"o1/test_x.py": module("first", "test_1")})
    monkeypatch.chdir(pytester.path / "project")

    # With --keep-duplicates pytest makes two Module objects of the file: one node id, and one path.
    result = run("-c", "pytest.ini", "--keep-duplicates", "../o1/test_x.py", "../o1/test_x.py")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert result.outcomes == {"::test_1": "passed, passed"}


def test_one_file_that_a_plugin_collects_twice_is_no_error(pytester, run, monkeypatch):
    project(
        pytester,
        {
            "o1/conftest.py": EACH_ARGUMENT_IN_ITS_OWN_COLLECTION.replace("session.config.args", "session.config.args * 2"),
            "o1/test_x.py": module("first", "test_1"),
        },
    )
    monkeypatch.chdir(pytester.path / "project")

    # Two collections of the session report the file, with one path.  Sequentially, as above.
    result = run("-c", "pytest.ini", "../o1/test_x.py")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert result.outcomes == {"::test_1": "passed"}


@BOTH
@pytest.mark.parametrize("order", ["tryfirst", "trylast"])
@pytest.mark.parametrize("path", ["str(file_path)", "pathlib.Path(file_path.name)"], ids=["a str", "a relative path"])
def test_file_with_a_path_of_another_form_beside_the_module_of_that_path_is_no_error(
    pytester, run, monkeypatch, path, order
):
    plugin = STR.replace("NAME", repr("test_x.py")).replace("str(file_path)", path)
    hook = "def pytest_collect_file("
    plugin = "import pathlib\n" + plugin.replace(hook, f"@pytest.hookimpl({order}=True)\n{hook}")
    project(pytester, {"project/conftest.py": plugin, "project/test_x.py": module("first", "test_1")})
    monkeypatch.chdir(pytester.path / "project")

    # The two collectors of the file have one node id, and one path, the relative one from the current directory, which is
    # that of the run here.  Either of them reports first.
    result = run()
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert result.outcomes == {"test_x.py::check": "passed", "test_x.py::test_1": "passed"}


@BOTH
def test_run_that_is_left_alone_is_no_error(pytester, run, monkeypatch):
    plain = "def test_1():\n    pass\n"
    project(pytester, {"o1/test_x.py": plain, "o2/test_y.py": plain}, ini="[pytest]\n")
    monkeypatch.chdir(pytester.path / "project")

    # No setting and no marker: pytest-waves leaves the run alone, and the two tests "::test_1" are pytest's.
    result = run("-c", "pytest.ini", "../o1/test_x.py", "../o2/test_y.py")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert result.outcomes == {"::test_1": "passed, passed"}


@BOTH
def test_run_with_pytest_waves_turned_off_is_no_error(pytester, run, monkeypatch):
    project(pytester, {"o1/test_x.py": module("first", "test_1"), "o2/test_y.py": module("second", "test_1")})
    monkeypatch.chdir(pytester.path / "project")

    result = run("--no-waves", "-c", "pytest.ini", "../o1/test_x.py", "../o2/test_y.py")
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert result.outcomes == {"::test_1": "passed, passed"}


# ------------------------------------------------------------------------------------------- before the markers


@BOTH
@pytest.mark.parametrize(
    "marker",
    [
        'pytest.mark.wave_group(by="module", no_partial_selection=True)',
        'pytest.mark.wave_group(by="module", stop_on_failure=True)',
        'pytest.mark.wave("third")',
    ],
    ids=["a disagreement on no_partial_selection", "a disagreement on stop_on_failure", "an undeclared wave"],
)
def test_error_comes_before_the_errors_of_the_markers(pytester, run, marker):
    marked = f"import pytest\n\npytestmark = {marker}\n"
    project(
        pytester,
        {
            "tests/test_a.py": marked + "\n\ndef test_a1():\n    pass\n\n\ndef test_a2():\n    pass\n",
            "tests/test_b.py": "def test_b1():\n    pass\n",
        },
        ini="[pytest]\nwaves = main\nwaves_default = main\n",
    )

    # Read as the tests of one module, "::test_a1" and "::test_b1" would disagree on the keyword of the first
    # marker and of the second, errors of markers that are right, which are found at two places of the
    # classification: the agreement on stop_on_failure with the selected tests, and that on
    # no_partial_selection after the tests that are not selected.  The third marker has an error of its own,
    # found where its test is classified.  The files are compared before any marker is classified.
    result = run("-c", "project/pytest.ini", "tests/test_a.py", "tests/test_b.py")
    assert_error(result, one_node_id("tests/test_a.py", "tests/test_b.py", "", "project"))


# ----------------------------------------------------------------------- two tests of one file with one node id

#: Two cases of test_x have the node id "test_m.py::test_x[a-b-c]": a-b with c, which has this marker, and a with b-c.
CASES = """
import pytest


@pytest.mark.parametrize("second", [pytest.param(1, id="c"), pytest.param(2, id="b-c")])
@pytest.mark.parametrize("first", [pytest.param(1, id="a-b", marks={marks}), pytest.param(2, id="a")])
def test_x(first, second):
    pass
"""
#: The doctest of the module and the function after it have the node id "test_m.py::test_m".
DOCTEST = """
'''
>>> 1 + 1
2
'''
import pytest


@pytest.mark.wave_group("login")
def test_m():
    pass
"""


@BOTH
@pytest.mark.parametrize(
    "text, name, groups",
    [
        (
            CASES.format(marks='pytest.mark.wave("second")'),
            "test_x[a-b-c]",
            "the group 'test_m.py' of wave 'second' and the group 'test_m.py' of wave 'first'",
        ),
        (
            CASES.format(marks='pytest.mark.wave_group("mine")'),
            "test_x[a-b-c]",
            "the named group 'mine' of wave 'first' and the group 'test_m.py' of wave 'first'",
        ),
        (
            CASES.format(marks='pytest.mark.wave_group("mine")').replace('id="b-c")', 'id="b-c", marks=pytest.mark.wave_group("yours"))'),
            "test_x[a-b-c]",
            "the named group 'mine' of wave 'first' and the named group 'yours' of wave 'first'",
        ),
        (
            CASES.format(marks='pytest.mark.wave_group("test_m.py")'),
            "test_x[a-b-c]",
            "the named group 'test_m.py' of wave 'first' and the group 'test_m.py' of wave 'first'",
        ),
        (DOCTEST, "test_m", "the group 'test_m.py' of wave 'first' and the named group 'login' of wave 'first'"),
    ],
    ids=["two cases in two waves", "two cases in two groups", "two cases in two named groups",
         "two cases in a named group and in one of its name", "a doctest and a function"],
)
def test_two_tests_with_one_node_id_in_two_groups_are_a_configuration_error(pytester, run, text, name, groups):
    project(pytester, {"test_m.py": text}, at=".")

    assert_error(
        run("--doctest-modules"),
        f"ERROR: two tests have the same node id, 'test_m.py::{name}', but not the same group: {groups}. pytest-waves tells "
        "tests apart by their node ids: rename one of the two, or put both in one group of one wave",
    )


@BOTH
def test_two_tests_with_one_node_id_in_one_group_are_no_error(pytester, run):
    project(pytester, {"test_m.py": CASES.format(marks="[]")}, at=".")

    result = run()
    assert result.ret == pytest.ExitCode.OK, (result.ret, result.errors)
    assert sorted(result.outcomes.values()) == ["passed", "passed", "passed, passed"]


@BOTH
def test_test_with_the_node_id_of_a_deselected_one_of_another_group_is_no_error(pytester, run):
    project(pytester, {"test_m.py": DOCTEST}, at=".")

    for selected in "wave_group", "not wave_group":  # the function, and the doctest
        result = run("--doctest-modules", "-m", selected)
        assert (result.ret, result.outcomes) == (pytest.ExitCode.OK, {"test_m.py::test_m": "passed"}), result.errors
