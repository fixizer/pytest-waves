"""The plan (architecture section 6, "Plan").

--waves-plan prints the waves with their groups and tests and runs no test,
whatever state pytest-waves is in.  When it is turned off, or in a run that it
leaves alone, pytest-waves has no plan and says so in one line.  All of this
is printed with -q as well.  With a collection error, pytest stops as it does
without the option, in each of these states.  With
--continue-on-collection-errors the plan, or the line in its place, is
printed: no test runs, so the collection error does not stop it (open item 18).

With pytest-xdist all of this is the same: when the plan is requested,
pytest-waves turns distribution off and the run takes the sequential path.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

WITH_AND_WITHOUT_QUIET = pytest.mark.parametrize(
    "quiet", [[], ["-q"], ["-qq"]], ids=["without -q", "with -q", "with -qq"]
)


@pytest.fixture
def project(pytester):
    """Three waves.  Two modules have tests in the first two; test_b1 would fail."""
    pytester.makeini(
        """
        [pytest]
        waves = install web cleanup
        waves_default = web
        waves_continue_on_failure = web
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("install")
            def test_a1():
                pass


            def test_a2():
                pass
        """,
        test_b="""
            import pytest


            def test_b1():
                assert False


            @pytest.mark.wave("install")
            def test_b2():
                pass
        """,
    )


@WITH_AND_WITHOUT_QUIET
def test_plan_shows_waves_groups_and_tests(run, project, quiet):
    result = run("--waves-plan", *quiet)

    # Every declared wave is there, in run order, including the one without tests.  The plan is what the
    # run was asked for, so it is whole in a quiet run as well: -q may stand in addopts, where the user who
    # asks for the plan does not see it.  Only pytest's line on the collected tests, and the empty line that
    # sets the plan off from it, are left out there.
    result.stdout.fnmatch_lines(
        [
            *([] if quiet else ["collected 4 items", ""]),
            "wave install",
            "  group test_a.py",
            "    test_a.py::test_a1",
            "  group test_b.py",
            "    test_b.py::test_b2",
            "wave web (continue on failure)",
            "  group test_a.py",
            "    test_a.py::test_a2",
            "  group test_b.py",
            "    test_b.py::test_b1",
            "wave cleanup",
        ],
        consecutive=True,
    )
    if quiet:
        assert result.stdout.lines[0] == "wave install"


def test_plan_shows_the_selected_tests_only(run, project):
    assert run("--waves-plan", "-k", "test_b").plan == {
        "install": [("test_b.py", ["test_b.py::test_b2"])],
        "web": [("test_b.py", ["test_b.py::test_b1"])],
        "cleanup": [],
    }


def test_plan_shows_which_groups_stop_at_their_first_failure(pytester, run):
    pytester.makeini("[pytest]\nwaves = install web\nwaves_default = web\n")
    pytester.makepyfile(
        test_a="""
            import pytest

            pytestmark = pytest.mark.wave_group(by="module", stop_on_failure=True)


            def test_a1():
                pass
        """,
        test_b="""
            def test_b1():
                pass
        """,
    )

    # As each wave says whether it continues on failure, each group says whether it stops.
    assert run("--waves-plan").plan == {
        "install": [],
        "web": [("test_a.py (stop on failure)", ["test_a.py::test_a1"]), ("test_b.py", ["test_b.py::test_b1"])],
    }


def test_plan_runs_no_test(run, project):
    result = run("--waves-plan")

    assert result.ret == pytest.ExitCode.OK
    assert result.order == []
    assert result.no_plan == []


def add_a_collection_error(pytester, state):
    """Add a module that fails to collect, and return the arguments that bring pytest-waves into ``state``."""
    pytester.makepyfile(test_broken="import nothing_here")
    if state == "turned off":
        return ["--no-waves"]
    if state == "left alone":
        # Without a setting, and without a selected test that has a marker.
        pytester.makeini("[pytest]")
        pytester.makepyfile(test_ok="def test_ok(): pass")
        return ["test_ok.py", "test_broken.py"]
    return []


@pytest.mark.parametrize("state", ["taking part", "turned off", "left alone"])
def test_plan_is_not_shown_after_a_collection_error(pytester, run, project, state):
    args = add_a_collection_error(pytester, state)

    result = run("--waves-plan", *args)

    # Neither the plan nor the line that says why there is none is printed, and pytest stops the run.
    assert result.plan == {}
    assert result.no_plan == []
    assert result.ret == pytest.ExitCode.INTERRUPTED
    assert result.order == []
    result.stdout.fnmatch_lines(["*Interrupted: 1 error during collection*"])


@pytest.mark.parametrize(
    "state, plan, no_plan",
    [
        pytest.param(
            "taking part",
            {
                "install": [("test_a.py", ["test_a.py::test_a1"]), ("test_b.py", ["test_b.py::test_b2"])],
                "web": [("test_a.py", ["test_a.py::test_a2"]), ("test_b.py", ["test_b.py::test_b1"])],
                "cleanup": [],
            },
            [],
            id="taking part",
        ),
        pytest.param("turned off", {}, ["no plan: pytest-waves is turned off (--no-waves)"], id="turned off"),
        pytest.param(
            "left alone", {}, ["no plan: this run uses none of the pytest-waves settings and markers"], id="left alone"
        ),
    ],
)
def test_plan_or_the_line_in_its_place_is_shown_with_continue_on_collection_errors(
    pytester, run, project, state, plan, no_plan
):
    args = add_a_collection_error(pytester, state)

    result = run("--waves-plan", "--continue-on-collection-errors", *args)

    # The plan shows the tests that were collected.  No test runs, and pytest ends the run as it ends any
    # run with a collection error that it does not stop.
    assert result.plan == plan
    assert result.no_plan == no_plan
    assert result.order == []
    assert result.ret == pytest.ExitCode.TESTS_FAILED


def test_plan_is_printed_without_the_terminal_plugin(run, project):
    result = run("--waves-plan", "-p", "no:terminal")

    assert result.ret == pytest.ExitCode.OK
    assert list(result.plan) == ["install", "web", "cleanup"]


@WITH_AND_WITHOUT_QUIET
def test_plan_with_no_waves_runs_no_test_and_says_that_it_is_off(run, project, quiet):
    result = run("--waves-plan", "--no-waves", *quiet)

    # No test runs.  When turned off, pytest-waves has no wave to show.
    assert result.ret == pytest.ExitCode.OK
    assert result.order == []
    assert result.plan == {}
    assert result.no_plan == ["no plan: pytest-waves is turned off (--no-waves)"]


@WITH_AND_WITHOUT_QUIET
def test_plan_in_a_run_that_is_left_alone_runs_no_test_and_says_so(pytester, run, quiet):
    pytester.makeini("[pytest]")
    pytester.makepyfile("def test_one(): assert False")

    result = run("--waves-plan", *quiet)

    # A project that has lost its settings can see here that pytest-waves is not taking part.
    assert result.ret == pytest.ExitCode.OK
    assert result.order == []
    assert result.plan == {}
    assert result.no_plan == ["no plan: this run uses none of the pytest-waves settings and markers"]
