"""Collection errors (architecture section 6, "Collection errors"; open item 18).

A test that failed to collect has no known wave, so a run with a collection
error runs no test.  pytest-waves ends it as pytest ends a run with
collection errors without --continue-on-collection-errors, also with that
option and with pytest-xdist, which by itself would run the tests that it
collected.  A sequential run without the option is pytest's own stop, and
pytest-waves leaves it as it is.  A configuration error comes first.  With
the option, --collect-only and --waves-plan are not stopped, and a module
skipped during collection is no collection error.

That no test runs is checked by a file that each test leaves beside its
module when it runs: once the stop has ended the loop of pytest-xdist, the
reports of a worker no longer reach the controller.

The tests here hold in both ways of running.  The tests for parallel runs
only, on the test lists of the workers and on how pytest-xdist counts the
errors, are in test_parallel.py.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

#: The line that says why pytest-waves stops the run.
REASON = "pytest-waves runs no test: a test that failed to collect has no known wave"
OPTION = "--continue-on-collection-errors"
WITH_AND_WITHOUT_THE_OPTION = pytest.mark.parametrize("option", [[], [OPTION]], ids=["without the option", "with it"])

SETUP_OK = """
    import pathlib

    import pytest

    pytestmark = pytest.mark.wave("setup")


    def test_ok():
        pathlib.Path(__file__).with_suffix(".ran").touch()
"""
SETUP_BROKEN = """
    import pytest

    pytestmark = pytest.mark.wave("setup")

    import module_that_does_not_exist
"""
DEPLOY = """
    import pathlib

    import pytest

    pytestmark = pytest.mark.wave("deploy")


    def test_deploy():
        pathlib.Path(__file__).with_suffix(".ran").touch()
"""
OK, DEPLOYED = "test_setup_ok.py::test_ok", "test_deploy.py::test_deploy"


def traces(pytester) -> list[str]:
    """The modules whose test ran: each leaves a file beside it when its test runs."""
    return sorted(path.stem for path in pytester.path.glob("*.ran"))


def setup_and_deploy(pytester, *, ok=True):
    """Waves setup and deploy.  A module of wave setup cannot be imported; with ``ok``, wave setup has a test as well."""
    pytester.makeini("[pytest]\nwaves = setup deploy\n")
    modules = {"test_setup_broken": SETUP_BROKEN, "test_deploy": DEPLOY}
    if ok:
        modules["test_setup_ok"] = SETUP_OK
    pytester.makepyfile(**modules)


@pytest.mark.parametrize(
    "args",
    [
        pytest.param([], id="without the option"),
        pytest.param([OPTION], id="with it"),
        pytest.param([OPTION, "-qq"], id="with it and -qq"),
        pytest.param([OPTION, "test_setup_broken.py"], id="with it and no test collected"),
        pytest.param([OPTION, "-k", "no_test_has_this_name"], id="with it and every test deselected"),
    ],
)
def test_collection_error_stops_the_run_before_any_test_runs(pytester, run, args):
    setup_and_deploy(pytester)

    result = run(*args)

    # Without the stop, wave setup would pass with test_ok, and wave deploy would run.  A run that has no
    # test to run stops the same way: left to go on, it would end with exit code 1.
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert result.order == []
    assert traces(pytester) == []
    assert result.collection_errors == ["test_setup_broken.py"]
    result.stdout.fnmatch_lines(["*Interrupted: 1 error during collection*"])
    # A sequential run without the option is pytest's own stop.  Everywhere else a line says why the run
    # stops, also in a quiet run: there too, pytest says that the run was interrupted.
    assert (REASON in result.stdout.lines) is (run.parallel or OPTION in args)
    output = result.stdout.str() + result.stderr.str()
    assert "INTERNALERROR" not in output and "crashed" not in output


@WITH_AND_WITHOUT_THE_OPTION
def test_blocking_wave_whose_only_module_fails_to_import_runs_nothing(pytester, run, option):
    setup_and_deploy(pytester, ok=False)

    result = run(*option)

    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert result.order == []
    assert traces(pytester) == []
    result.stdout.fnmatch_lines(["*Interrupted: 1 error during collection*"])

    # Once the module can be imported, the same run passes: the error stopped it, not the option.  The
    # tests that ran leave their files.
    pytester.makepyfile(test_setup_broken=SETUP_OK)
    assert run(*option).outcomes == {"test_setup_broken.py::test_ok": "passed", DEPLOYED: "passed"}
    assert traces(pytester) == ["test_deploy", "test_setup_broken"]


def test_run_stops_with_the_number_of_collection_errors(pytester, run):
    setup_and_deploy(pytester)
    pytester.makepyfile(test_deploy_broken=SETUP_BROKEN.replace('"setup"', '"deploy"'))

    result = run(OPTION)

    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert result.order == []
    assert traces(pytester) == []
    assert sorted(result.collection_errors) == ["test_deploy_broken.py", "test_setup_broken.py"]
    result.stdout.fnmatch_lines(["*Interrupted: 2 errors during collection*"])


@WITH_AND_WITHOUT_THE_OPTION
def test_configuration_error_comes_before_a_collection_error(pytester, run, option):
    setup_and_deploy(pytester)
    pytester.makepyfile(
        test_undeclared="""
            import pytest


            @pytest.mark.wave("instal")
            def test_one():
                pass
        """
    )

    result = run(*option)

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert result.errors == ["ERROR: test_undeclared.py::test_one: wave 'instal' is not declared in the waves setting"]
    assert result.order == []
    assert traces(pytester) == []
    assert REASON not in result.stdout.lines


def test_run_stops_after_the_end_of_collection(pytester, run):
    setup_and_deploy(pytester)
    pytester.makeconftest(
        """
        import pathlib


        def pytest_collection_finish(session):
            pathlib.Path(__file__).with_name("collection_finished").touch()
        """
    )

    result = run(OPTION)

    # The stop comes where pytest stops a run itself: after the end-of-collection hooks of the other plugins
    # (in a parallel run, those of the workers), and in a sequential run after pytest's line on the collected tests.
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert (pytester.path / "collection_finished").exists()
    before = result.stdout.lines[: result.stdout.lines.index(REASON)]
    if not run.parallel:
        assert any(line.startswith("collected 2 items / 1 error") for line in before), before


def test_stop_and_plan_come_before_the_run_loop_of_a_conftest(pytester, run):
    setup_and_deploy(pytester)
    pytester.makeconftest(
        """
        def pytest_runtestloop(session):
            for item, nextitem in zip(session.items, [*session.items[1:], None]):
                item.config.hook.pytest_runtest_protocol(item=item, nextitem=nextitem)
            return True
        """
    )

    result = run(OPTION, "--waves-plan")

    # pytest calls the implementation of a conftest before that of an installed plugin, unless the plugin asks to
    # be first, and this one runs the tests and ends the hook.  pytest-waves stops the run, or prints the plan,
    # before that.  Without the option, the stop is pytest's own, which such a conftest skips: an accepted limit
    # (open item 18).
    assert traces(pytester) == []
    assert result.order == []
    assert result.plan == {"setup": [("test_setup_ok.py", [OK])], "deploy": [("test_deploy.py", [DEPLOYED])]}
    if not run.parallel:  # the controller of a parallel run has a loop of pytest-xdist, which never comes to that of the conftest
        result = run(OPTION)
        assert traces(pytester) == []
        assert result.order == []
        assert result.ret == pytest.ExitCode.INTERRUPTED
        assert REASON in result.stdout.lines


def test_collect_only_is_not_stopped(pytester, run):
    setup_and_deploy(pytester)

    result = run("--collect-only", "-q", OPTION)

    # --collect-only runs no test.  With the option pytest lists the tests it collected, in run order here,
    # and ends as it ends any run with a collection error that it does not stop.  It takes no workers.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert [line for line in result.stdout.lines if "::" in line] == [OK, DEPLOYED]
    assert REASON not in result.stdout.lines
    assert "Interrupted" not in result.stdout.str()


def test_setup_plan_is_stopped(pytester, run):
    setup_and_deploy(pytester)

    result = run("--setup-plan", OPTION)

    # --setup-plan runs no test and no fixture, but it goes through the tests as a run does.  pytest-xdist
    # does not read the option, so a parallel run is stopped with and without it, and a sequential run as well.
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert result.order == []


def test_module_skipped_during_collection_does_not_stop_the_run(pytester, run):
    setup_and_deploy(pytester)
    pytester.makepyfile(
        test_setup_broken="""
            import pytest

            pytestmark = pytest.mark.wave("setup")

            pytest.importorskip("module_that_does_not_exist")
        """
    )

    result = run(OPTION)

    # A skip during collection is no collection error, and skips do not fail a wave.
    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes == {OK: "passed", DEPLOYED: "passed"}


@pytest.mark.parametrize("case", ["turned off", "left alone"])
def test_run_without_pytest_waves_keeps_the_handling_of_pytest(pytester, run, case):
    if case == "turned off":
        setup_and_deploy(pytester)
        args, tests = ["--no-waves"], [OK, DEPLOYED]
    else:
        pytester.makeini("[pytest]\n")
        pytester.makepyfile(test_ok="def test_ok():\n    pass\n", test_broken="import module_that_does_not_exist\n")
        args, tests = [], ["test_ok.py::test_ok"]

    result = run(*args, OPTION)

    # pytest runs the tests it collected with the option, and pytest-xdist runs them with or without it.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == dict.fromkeys(tests, "passed")
    assert REASON not in result.stdout.lines


def test_run_stops_without_the_terminal_plugin(pytester, run):
    setup_and_deploy(pytester)

    result = run(OPTION, "-p", "no:terminal")

    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert result.order == []
    assert traces(pytester) == []


def test_exitfirst_runs_no_test_when_the_module_that_fails_to_import_is_collected_last(pytester, run):
    pytester.makeini("[pytest]\nwaves = setup deploy\n")
    pytester.makepyfile(test_setup_ok=SETUP_OK, test_deploy=DEPLOY, test_z_broken=SETUP_BROKEN)

    result = run("-x", OPTION)

    # With a module that is collected after the broken one, pytest stops a sequential run with -x during
    # collection.  Collected last, the broken module leaves that stop to the first test that has run.
    # pytest-xdist stops a parallel run with -x by itself, before any worker gets a test.
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert result.order == []
    assert traces(pytester) == []
