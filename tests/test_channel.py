"""The channel between the controller and the workers (architecture section 2, "Channel").

The workers put their classification into it, or the configuration error they
found, and the controller puts the verdict for each wave into it.  The
functional tests of the other modules show what the controller does with an
error and what the workers do with a verdict.  Here is what they cannot show:
what is in the channel while the run is in progress, when there is a channel
at all, and that nothing of it is left afterwards.  And that a verdict arrives
all the same where the name of its wave cannot be the name of a file, where a
fixture or a conftest has replaced what writes or reads the files, and where a
test has removed the channel once the worker has read it.
"""
from __future__ import annotations

import os
import tempfile
import textwrap
from pathlib import Path

import pytest

from pytest_waves import channel as channel_module
from pytest_waves.channel import Channel, Verdict
from pytest_waves.classify import Classification, Group

CLASSIFICATION = Classification(
    waves=("install", "web"),
    continue_on_failure=frozenset({"web"}),
    groups={
        "test_a.py::test_a1": Group("install", "module", "test_a.py"),
        "test_a.py::TestA::test_a2[a::b]": Group("web", "class", "test_a.py::TestA"),
        'tests/test_ü.py::test_b1["quoted" \\ name]': Group("web", "name", "데이터베이스"),
    },
    stops=frozenset({Group("web", "class", "test_a.py::TestA"), Group("web", "name", "데이터베이스")}),
)


@pytest.fixture
def channel():
    channel = Channel.create()
    yield channel
    channel.remove()


def test_classification_arrives_as_it_was_written(channel):
    channel.write_classification(0, CLASSIFICATION)

    read = Channel(channel.directory).read_classification(0)

    assert read == CLASSIFICATION
    assert (type(read.waves), type(read.continue_on_failure), type(read.stops)) == (tuple, frozenset, frozenset)
    assert all(type(group) is Group for group in [*read.groups.values(), *read.stops])
    # The tests keep the order in which the worker wrote them.
    assert list(read.groups) == list(CLASSIFICATION.groups)


def test_configuration_error_arrives_as_the_error_it_was(channel):
    channel.write_configuration_error(0, """test_a.py::test_1: wave 'instal' is "not" declared""")

    with pytest.raises(pytest.UsageError) as error:
        Channel(channel.directory).read_classification(0)

    assert error.value.args == ("""test_a.py::test_1: wave 'instal' is "not" declared""",)


def test_worker_that_wrote_nothing_has_no_classification(channel):
    channel.write_classification(0, CLASSIFICATION)

    assert channel.read_classification(1) is None


def test_each_worker_has_its_own_classification(channel):
    other = CLASSIFICATION._replace(waves=("web", "install"))
    channel.write_classification(0, CLASSIFICATION)
    channel.write_classification(1, other)
    channel.write_configuration_error(2, "an error")

    assert channel.read_classification(0) == CLASSIFICATION
    assert channel.read_classification(1) == other
    with pytest.raises(pytest.UsageError):
        channel.read_classification(2)


def test_classification_is_there_under_its_name_only_when_it_is_complete(channel, monkeypatch):
    def fail(source, target):
        raise OSError("the file cannot get its name")

    # The file is first written under another name and then renamed in one step.
    monkeypatch.setattr(channel_module._files, "replace", fail)

    with pytest.raises(OSError):
        channel.write_classification(0, CLASSIFICATION)

    assert channel.read_classification(0) is None


def test_verdict_arrives_as_it_was_written(channel):
    channel.write_verdict(0, None)
    channel.write_verdict(2, "install/db")

    other = Channel(channel.directory)

    # A verdict to run the wave, and one to block it, which names the wave that caused the block.
    assert other.read_verdict(0) == Verdict(blocked_by=None)
    assert other.read_verdict(2) == Verdict(blocked_by="install/db")


def test_wave_without_a_verdict_has_none(channel):
    channel.write_verdict(0, None)

    assert channel.read_verdict(1) is None


def test_channel_is_a_directory_of_its_own_until_it_is_removed():
    first, second = Channel.create(), Channel.create()

    assert first.directory.is_dir() and second.directory.is_dir()
    assert first.directory != second.directory
    first.write_verdict(0, None)
    assert [file.name for file in first.directory.iterdir()] == ["verdict-0.json"]  # what is written goes with the directory
    first.remove()
    assert not first.directory.exists() and second.directory.is_dir()
    second.remove()
    assert not second.directory.exists()


def test_path_of_the_channel_is_absolute_where_that_of_tempfile_is_not(tmp_path, monkeypatch):
    make = tempfile.mkdtemp
    monkeypatch.chdir(tmp_path)
    # As Python 3.11 does with TMPDIR=. : a worker whose test has changed the current directory would find no verdict.
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix: os.path.relpath(make(prefix=prefix, dir=tmp_path)))

    channel = Channel.create()

    assert channel.directory.is_absolute() and channel.directory.is_dir()


class Watcher:
    """Plugin of the inner run's controller: looks into the channel that pytest-waves gave the workers.

    It looks when the collection of a worker has finished, before pytest-waves
    does: pytest-waves ends the run at that point if the worker found a
    configuration error.
    """

    def __init__(self) -> None:
        self.directories: set[Path] = set()
        #: What the controller can read for each worker at that point: its classification, or None if the worker wrote nothing.
        self.classifications: dict[str, Classification | None] = {}
        #: Or the configuration error that the worker found.
        self.errors: dict[str, str] = {}
        #: The number of files in the channel at that point.
        self.files: dict[str, int] = {}

    @pytest.hookimpl(optionalhook=True, trylast=True)
    def pytest_configure_node(self, node) -> None:
        self.directories.add(Path(node.workerinput["waves_channel"]))

    @pytest.hookimpl(optionalhook=True, tryfirst=True)
    def pytest_xdist_node_collection_finished(self, node, ids) -> None:
        (directory,) = self.directories
        worker = node.workerinput["workerid"]
        try:
            self.classifications[worker] = Channel(directory).read_classification(node.workerinput["waves_worker"])
        except pytest.UsageError as error:
            self.errors[worker] = str(error)
        self.files[worker] = len(os.listdir(directory))


DECLARED = """
    [pytest]
    waves = install web
    waves_default = web
    waves_continue_on_failure = web
"""
TESTS = """
    import pytest


    @pytest.mark.wave_group("database", stop_on_failure=True)
    def test_1():
        pass


    @pytest.mark.wave("install")
    def test_2():
        pass
"""
#: The classification that the workers make of TESTS with the settings of DECLARED.
CLASSIFIED = Classification(
    waves=("install", "web"),
    continue_on_failure=frozenset({"web"}),
    groups={
        "test_a.py::test_1": Group("web", "name", "database"),
        "test_a.py::test_2": Group("install", "module", "test_a.py"),
    },
    stops=frozenset({Group("web", "name", "database")}),
)
#: The configuration error in TESTS when no default wave is set.
NO_DEFAULT = "[pytest]\nwaves = install\n"
NO_WAVE = "test_a.py::test_1: the test has no wave marker and waves_default is not set"


def test_classification_of_a_worker_is_in_the_channel_when_its_collection_is_finished(pytester, run):
    pytester.makeini(DECLARED)
    pytester.makepyfile(test_a=TESTS)
    watcher = Watcher()

    result = run("-n", "2", plugins=[watcher])

    assert result.ret == pytest.ExitCode.OK
    assert watcher.classifications == {"gw0": CLASSIFIED, "gw1": CLASSIFIED}
    assert watcher.errors == {}


def test_configuration_error_of_a_worker_is_in_the_channel_when_its_collection_is_finished(pytester, run):
    pytester.makeini(NO_DEFAULT)
    pytester.makepyfile(test_a=TESTS)
    watcher = Watcher()

    result = run("-n", "2", plugins=[watcher])

    # The worker did not exit with the error.  It put the error into the channel and
    # told the controller that its collection had finished, as it does without an error.
    # The run ends with the first worker that does so.
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert list(watcher.errors.values()) == [NO_WAVE]
    assert watcher.classifications == {}


def test_run_that_is_left_alone_puts_nothing_into_the_channel(pytester, run):
    pytester.makeini("[pytest]")
    pytester.makepyfile(test_a="def test_1(): pass")
    watcher = Watcher()

    result = run("-n", "2", plugins=[watcher])

    assert result.outcomes == {"test_a.py::test_1": "passed"}
    assert watcher.classifications == {"gw0": None, "gw1": None}
    assert watcher.files == {"gw0": 0, "gw1": 0}


def test_id_of_a_worker_need_not_be_fit_for_the_name_of_a_file(pytester, run):
    pytester.makeini(DECLARED)
    pytester.makepyfile(test_a=TESTS)
    watcher = Watcher()

    # pytest-xdist takes a worker's id from the user, if the user gives one.
    result = run("--dist", "load", "--tx", "popen//id=a/b", "--tx", "popen//id=c", plugins=[watcher])

    assert result.ret == pytest.ExitCode.OK
    assert watcher.classifications == {"a/b": CLASSIFIED, "c": CLASSIFIED}


def test_name_of_a_wave_need_not_be_fit_for_the_name_of_a_file(pytester, run):
    # A wave's name comes from the user, as a worker's id may.
    pytester.makeini("[pytest]\nwaves = install/db ../web\n")
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("install/db")
            def test_1():
                assert False


            @pytest.mark.wave("../web")
            def test_2():
                pass
        """
    )

    result = run("-n", "2")

    # The worker that has test_2 finds the verdict for the wave of test_2, and it is a block.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_1": "failed", "test_a.py::test_2": "skipped"}
    assert result.skip_reasons == {"test_a.py::test_2": "wave '../web' is blocked: wave 'install/db' failed"}


@pytest.mark.parametrize(
    "name",
    [
        "pathlib.Path.read_text",
        "pathlib.Path.open",
        "pathlib.PurePath.__fspath__",
        "os.path.join",
        "io.open",
        "builtins.open",
        "json.loads",
    ],
)
def test_verdict_is_read_where_a_fixture_has_replaced_what_reads_files(pytester, run, name):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makepyfile(
        test_a=f"""
            from unittest import mock

            import pytest


            @pytest.fixture(scope="module", autouse=True)
            def replaced():
                with mock.patch("{name}", return_value="/no/such/file"):
                    yield


            @pytest.mark.wave("a")
            def test_1():
                pass


            @pytest.mark.wave("b")
            def test_2():
                pass
        """
    )

    result = run("-n", "1")

    # The worker reads the verdict for the wave of test_2 while the fixture is still set up.
    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes == {"test_a.py::test_1": "passed", "test_a.py::test_2": "passed"}


def test_verdict_is_read_where_a_fixture_has_replaced_open_in_every_module(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makepyfile(
        test_a="""
            import sys

            import pytest


            def nowhere(file, *args, **options):
                raise FileNotFoundError(file)


            @pytest.fixture(scope="module", autouse=True)
            def replaced():
                # As pyfakefs does once a fixture has started it: it looks for open among the names of every module.
                with pytest.MonkeyPatch.context() as patch:
                    for module in [module for name, module in sys.modules.items() if name.startswith("pytest_waves.")]:
                        for name in [name for name, value in vars(module).items() if value is open]:
                            patch.setattr(module, name, nowhere)
                    yield


            @pytest.mark.wave("a")
            def test_1():
                pass


            @pytest.mark.wave("b")
            def test_2():
                assert False
        """
    )

    result = run("-n", "1")

    # A worker that finds no verdict for the wave of test_2 would leave it out.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_1": "passed", "test_a.py::test_2": "failed"}


def test_verdict_that_a_worker_has_read_holds_where_a_test_removes_the_channel(pytester, run):
    pytester.makeini("[pytest]\nwaves = a\n")
    pytester.makepyfile(
        test_a="""
            import shutil

            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_1(request):
                shutil.rmtree(request.config.workerinput["waves_channel"])


            def test_2():
                pass


            def test_3():
                assert False
        """
    )

    result = run("-n", "1")

    # As a test does that empties the temporary directory.  Without the verdict, test_2 would be an error, and test_3 would be left
    # out.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_1": "passed", "test_a.py::test_2": "passed", "test_a.py::test_3": "failed"}


def test_verdict_that_was_not_there_is_looked_for_again(pytester, run):
    pytester.makeini("[pytest]\nwaves = a\n")
    # The verdict is away while the first test starts.
    pytester.makeconftest(
        """
        import pathlib

        import pytest


        @pytest.hookimpl(wrapper=True)
        def pytest_runtest_protocol(item):
            if not hasattr(item.config, "workerinput") or item.name != "test_1":
                return (yield)
            verdict = pathlib.Path(item.config.workerinput["waves_channel"], "verdict-0.json")
            away = verdict.rename(verdict.with_name("away"))
            try:
                return (yield)
            finally:
                away.rename(verdict)
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_1():
                pass


            def test_2():
                pass


            def test_3():
                assert False
        """
    )

    result = run("-n", "1")

    # Only test_1 has no verdict.  With none for the others, test_2 would be an error, and test_3, the last one, would be left out.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_1": "error", "test_a.py::test_2": "passed", "test_a.py::test_3": "failed"}


#: The beginning of a conftest, with what it puts in the place of os.path.join: a path in the directory of a channel leads elsewhere, on
#: every system.  Every other one stays right, since pytest joins paths with it as well: on Windows, with posixpath.join there, it would
#: not find the directory of the project.
ELSEWHERE = """
import os
from unittest import mock


def elsewhere(first, *rest, join=os.path.join):
    channel = os.path.basename(os.fsdecode(first)).startswith("pytest-waves-")
    return join(first, "elsewhere", *rest) if channel else join(first, *rest)
"""


def test_verdict_is_found_where_a_conftest_had_replaced_os_path_join_while_the_channel_was_made(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\n")
    replaces = """

    replaced = mock.patch("os.path.join", elsewhere)


    def pytest_configure(config):
        if hasattr(config, "workerinput"):
            replaced.start()


    def pytest_sessionstart():
        replaced.stop()
    """
    pytester.makeconftest(ELSEWHERE + textwrap.dedent(replaces))
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("a")
            def test_1():
                pass


            @pytest.mark.wave("b")
            def test_2():
                assert False
        """
    )

    result = run("-n", "1")

    # Without its verdict the first test would be an error, and the last one, which fails, would be left out.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_1": "passed", "test_a.py::test_2": "failed"}


#: What a conftest replaces while a worker collects, and while the tests run, in the controller: there the files are written.
WHILE_WRITING = {
    "os.path.join in a worker": ("pytest_collection", '"os.path.join", elsewhere'),
    "json.dumps in a worker": ("pytest_collection", '"json.dumps"'),
    "os.path.join": ("pytest_runtestloop", '"os.path.join", elsewhere'),
    "os.name": ("pytest_runtestloop", '"os.name", "posix" if os.name == "nt" else "nt"'),
    "os.replace": ("pytest_runtestloop", '"os.replace"'),
    "pathlib.Path.write_text": ("pytest_runtestloop", '"pathlib.Path.write_text"'),
    "builtins.open": ("pytest_runtestloop", '"builtins.open"'),
}


@pytest.mark.parametrize("case", list(WHILE_WRITING))
def test_files_are_written_where_a_conftest_has_replaced_what_writes_them(pytester, run, case):
    hook, what = WHILE_WRITING[case]
    pytester.makeini("[pytest]\nwaves = a b\n")
    replaces = f"""
    import contextlib

    import pytest


    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def {hook}(session):
        there = hasattr(session.config, "workerinput") == {hook == "pytest_collection"}
        with mock.patch({what}) if there else contextlib.nullcontext():
            return (yield)
    """
    pytester.makeconftest(ELSEWHERE + textwrap.dedent(replaces))
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("a")
            def test_1():
                pass


            @pytest.mark.wave("b")
            def test_2():
                assert False
        """
    )

    result = run("-n", "1")

    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_1": "passed", "test_a.py::test_2": "failed"}


@pytest.fixture
def made(monkeypatch):
    """The channels that are created while the test runs."""
    made = []
    create = Channel.create.__func__

    def create_and_note(cls):
        made.append(create(cls))
        return made[-1]

    monkeypatch.setattr(Channel, "create", classmethod(create_and_note))
    return made


@pytest.mark.parametrize(
    "args",
    [
        pytest.param([], id="sequential run"),
        pytest.param(["-n", "2", "--waves-plan"], id="plan asked for with workers"),
        pytest.param(["-n", "2", "--no-waves"], id="turned off"),
    ],
)
def test_run_in_which_no_worker_writes_makes_no_channel(pytester, run, made, args):
    pytester.makeini(DECLARED)
    pytester.makepyfile(test_a=TESTS)

    result = run(*args)

    assert result.ret == pytest.ExitCode.OK
    assert made == []


def test_parallel_run_makes_one_channel_for_all_workers(pytester, run, made):
    pytester.makeini(DECLARED)
    pytester.makepyfile(test_a=TESTS)
    watcher = Watcher()

    result = run("-n", "3", plugins=[watcher])

    assert result.ret == pytest.ExitCode.OK
    assert watcher.directories == {channel.directory for channel in made} and len(made) == 1


@pytest.mark.parametrize(
    "ini, ret",
    [
        pytest.param(DECLARED, pytest.ExitCode.OK, id="tests run"),
        pytest.param(NO_DEFAULT, pytest.ExitCode.USAGE_ERROR, id="configuration error"),
        pytest.param("[pytest]", pytest.ExitCode.USAGE_ERROR, id="configuration error without a declaration"),
    ],
)
def test_channel_is_gone_when_the_run_has_ended(pytester, run, ini, ret):
    pytester.makeini(ini)
    pytester.makepyfile(test_a=TESTS)
    watcher = Watcher()

    result = run("-n", "2", plugins=[watcher])

    assert result.ret == ret
    (directory,) = watcher.directories
    assert not directory.exists()


def test_channel_is_still_there_when_the_workers_end(pytester, run):
    pytester.makeini(NO_DEFAULT)
    pytester.makepyfile(test_a=TESTS)
    # When its session ends, a worker notes whether its channel still exists.
    pytester.makeconftest(
        """
        import os
        import pathlib


        def pytest_sessionfinish(session):
            workerinput = getattr(session.config, "workerinput", None)
            if workerinput is not None:
                note = pathlib.Path(__file__).with_name("ended-" + workerinput["workerid"])
                note.write_text(str(os.path.isdir(workerinput["waves_channel"])))
        """
    )

    result = run("-n", "2")

    # The configuration error ends the run while the workers wait for tests.  pytest-xdist
    # shuts them down when the session ends, and only after that is the channel removed.
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    notes = {note.name: note.read_text() for note in pytester.path.glob("ended-*")}
    assert notes == {"ended-gw0": "True", "ended-gw1": "True"}


def test_channel_is_gone_when_a_worker_could_not_be_started(pytester):
    pytester.makeini(DECLARED)
    pytester.makepyfile(test_a=TESTS)
    # The controller notes the channel directory that it gives each worker.
    pytester.makeconftest(
        """
        import pathlib

        import pytest


        @pytest.hookimpl(trylast=True)
        def pytest_configure_node(node):
            pathlib.Path(__file__).with_name("channel").write_text(node.workerinput["waves_channel"])
        """
    )

    # The second worker has no Python to run with.  pytest ends while it starts the
    # session, and then it does not call the session-finish hooks.  The run takes place
    # in a separate process because, in the test's own process, the first worker would
    # remain after the run is over.
    result = pytester.runpytest_subprocess("--dist", "load", "--tx", "popen", "--tx", "popen//python=/no/such/python")

    assert result.ret == pytest.ExitCode.INTERNAL_ERROR
    directory = Path(pytester.path.joinpath("channel").read_text())
    assert not directory.exists()
