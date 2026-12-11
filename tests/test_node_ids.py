"""Files with one node id (architecture section 6, "Files with one node id"; open item 25).

pytest makes a node id relative to the root directory, and for a file outside
it relative to the closest collection argument of the run at or above the
file, "" for a file that is such an argument itself.  So two files can have
one node id.  pytest-waves tells tests and groups apart by their node ids, so
it would take the tests and groups of such files for one.  A run that it
takes part in, in which two files that reported have one node id, ends
during collection with a configuration error, before any marker is read.

The projects keep their configuration file where it is not above the tests,
so that test files are outside the root directory.  The tests run in both
ways of running (BOTH), except those with a conftest that makes the session
collect more than once, since a worker would send its test list again (open
item 26), and the one of a collection that -x stops, which pytest-xdist ends
without a configuration error (open item 11).  No test asserts the accepted
limit: tests that a hook adds without a file, under two directories with one
node id, are still taken for one.
"""
from __future__ import annotations

import pytest

BOTH = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

#: The configuration file of a project, which the tests keep in a directory that is not above the test files.
WAVES = "[pytest]\nwaves = first second\nwaves_default = first\n"

#: With it, files of one name in two directories can be imported at all: without it, and without packages,
#: pytest's own "import file mismatch" ends the run first.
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


# ------------------------------------------------------------------------------------------------ what counts


@BOTH
def test_file_whose_tests_are_all_deselected_counts(pytester, run):
    project(pytester, {"tests/test_a.py": module("first", "test_a1"), "tests/test_b.py": module("first", "test_b1")})

    # Every file that pytest collected counts, not only those with a selected test.
    result = run("-c", "project/pytest.ini", "-k", "test_a1", "tests/test_a.py", "tests/test_b.py")
    assert_error(result, one_node_id("tests/test_a.py", "tests/test_b.py", "", "project"))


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
    # reported.  Sequentially: pytest-xdist ends such a run itself, without a configuration error.
    result = run("-x", "-c", "pytest.ini", "../o1/test_x.py", "../o2/test_y.py")
    assert_error(result, one_node_id("../o1/test_x.py", "../o2/test_y.py", "", "."))


# ---------------------------------------------------------------------------------------------- what is no error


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
def test_error_comes_before_the_errors_of_the_markers(pytester, run):
    asks = 'import pytest\n\npytestmark = pytest.mark.wave_group(by="module", no_partial_selection=True)\n'
    project(
        pytester,
        {
            "tests/test_a.py": asks + "\n\ndef test_a1():\n    pass\n\n\ndef test_a2():\n    pass\n",
            "tests/test_b.py": "def test_b1():\n    pass\n",
        },
        ini="[pytest]\nwaves = main\nwaves_default = main\n",
    )

    # Read as the tests of one module, "::test_a1" and "::test_b1" would disagree on no_partial_selection,
    # an error of markers that are right.  The files are compared before any marker is read.
    result = run("-c", "project/pytest.ini", "tests/test_a.py", "tests/test_b.py")
    assert_error(result, one_node_id("tests/test_a.py", "tests/test_b.py", "", "project"))
