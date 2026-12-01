"""Configuration (architecture section 6, "Configuration").

The four configuration errors end the run during collection.  A run that uses
no setting and no marker is left alone, and so is every run with --no-waves.

In a parallel run the workers collect the tests.  Each of them finds the
configuration error, and the controller ends the run with it before any test
runs.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

DECLARED = """
    [pytest]
    waves = install web
    waves_default = web
"""
NOTHING = """
    [pytest]
"""
PLAIN = """
    def test_one():
        pass
"""
TEST = "test_it.py::test_one"


def marked(*markers: str) -> str:
    """A module with one test that carries the markers."""
    lines = ["import pytest", "", "", *(f"@pytest.mark.{marker}" for marker in markers), "def test_one():", "    pass"]
    return "\n".join(lines)


DECLARED_TWICE = {
    "apart": ("[pytest]\nwaves = install web install\nwaves_default = web\n", PLAIN, ["waves:", "'install'"]),
    "in a row": ("[pytest]\nwaves = install web web\nwaves_default = web\n", PLAIN, ["waves:", "'web'"]),
}

UNDECLARED_WAVE = {
    "marker": (DECLARED, marked('wave("instal")'), [TEST, "'instal'"]),
    "marker without any setting": (NOTHING, marked('wave("install")'), [TEST, "'install'"]),
    "waves_default": ("[pytest]\nwaves = install web\nwaves_default = wbe\n", PLAIN, ["waves_default", "'wbe'"]),
    "waves_default without waves": ("[pytest]\nwaves_default = web\n", PLAIN, ["waves_default", "'web'"]),
    "waves_continue_on_failure": (
        "[pytest]\nwaves = install web\nwaves_default = web\nwaves_continue_on_failure = web wbe\n",
        PLAIN,
        ["waves_continue_on_failure", "'wbe'"],
    ),
    "waves_continue_on_failure without waves": (
        "[pytest]\nwaves_continue_on_failure = web\n",
        PLAIN,
        ["waves_continue_on_failure", "'web'"],
    ),
}

NO_WAVE = {
    "no default": ("[pytest]\nwaves = install web\n", PLAIN, [TEST, "waves_default"]),
    "only a wave_group marker": (NOTHING, marked('wave_group("database")'), [TEST, "waves_default"]),
}

WRONG_FORM = {
    marker: (DECLARED, marked(marker), [TEST, marker.partition("(")[0] + " marker"])
    for marker in [
        "wave()",
        'wave("install", "web")',
        'wave(name="install")',
        'wave("install", group="database")',
        "wave(1)",
        "wave_group()",
        'wave_group("database", "cache")',
        'wave_group(name="database")',
        "wave_group(1)",
        'wave_group(by="clas")',
        'wave_group("database", by="class")',
        'wave_group(by="class", scope="module")',
    ]
}


@pytest.mark.parametrize(
    "ini, source, message",
    [
        pytest.param(*case, id=f"{kind}: {name}")
        for kind, cases in [
            ("wave declared twice", DECLARED_TWICE),
            ("undeclared wave", UNDECLARED_WAVE),
            ("no wave", NO_WAVE),
            ("wrong form", WRONG_FORM),
        ]
        for name, case in cases.items()
    ],
)
def test_configuration_error_ends_the_run_during_collection(pytester, run, ini, source, message):
    pytester.makeini(ini)
    pytester.makepyfile(test_it=source)

    result = run()

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert result.order == []
    # The error is reported once.  It names the test or the setting and what is wrong with it.
    assert len(result.errors) == 1
    assert all(part in result.errors[0] for part in message), result.errors[0]


PLAIN_A = """
    def test_a1():
        pass


    def test_a2():
        pass
"""
FAILING_B = """
    def test_b1():
        assert False


    def test_b2():
        pass
"""
A1, A2, B1, B2 = "test_a.py::test_a1", "test_a.py::test_a2", "test_b.py::test_b1", "test_b.py::test_b2"


def test_run_without_settings_and_markers_is_left_alone(pytester, run):
    pytester.makeini(NOTHING)
    pytester.makepyfile(test_a=PLAIN_A, test_b=FAILING_B)
    run()

    # The order after --ff is the one pytest gives without the plugin.  In a parallel run
    # pytest-xdist distributes the tests as it does without the plugin: with four tests
    # and two workers, the first two in that order go to one worker and the rest to the other.
    orders = [[A2, B2], [B1, A1]] if run.parallel else [[B1, A1, A2, B2]]
    assert run("--ff").worker_orders == run("--ff", "-p", "no:waves").worker_orders == orders


def test_run_with_a_setting_is_not_left_alone(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = main
        waves_default = main
        """
    )
    pytester.makepyfile(test_a=PLAIN_A, test_b=FAILING_B)
    run()

    # The same tests as above.  Now each module is a group and its tests stay together.
    # In a parallel run the workers put the tests in this order as well.  Until stage 3
    # of section 7 adds the scheduler, pytest-xdist sends two consecutive tests to each
    # worker, which here are the two tests of a module.
    orders = [[A1, A2], [B1, B2]] if run.parallel else [[B1, B2, A1, A2]]
    assert run("--ff").worker_orders == orders


def test_markers_of_tests_that_are_not_selected_do_not_count(pytester, run):
    pytester.makeini(NOTHING)
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave("install")
            def test_a1():
                pass


            def test_a2():
                pass
        """,
        test_b=PLAIN_A.replace("test_a", "test_b"),
    )

    assert run().ret == pytest.ExitCode.USAGE_ERROR
    assert run("test_b.py").outcomes == {B1: "passed", B2: "passed"}
    assert run("-k", "not test_a1").outcomes == {A2: "passed", B1: "passed", B2: "passed"}


def test_no_waves_turns_ordering_blocking_and_errors_off(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = first second first
        waves_continue_on_failure = undeclared
        """
    )
    pytester.makepyfile(
        test_it="""
        import pytest


        @pytest.mark.wave("second")
        def test_1():
            pass


        @pytest.mark.wave("first")
        def test_2():
            assert False


        @pytest.mark.wave("second")
        def test_3():
            pass


        @pytest.mark.wave("undeclared")
        @pytest.mark.wave_group(by="nothing")
        def test_4():
            pass


        def test_5():
            pass
        """
    )
    tests = [f"test_it.py::test_{n}" for n in range(1, 6)]
    assert run().ret == pytest.ExitCode.USAGE_ERROR

    # The markers and the settings stay registered, so the strict options accept them.
    result = run("--no-waves", "--strict-markers", "--strict-config")

    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == dict(zip(tests, ["passed", "failed", "passed", "passed", "passed"]))
    # No test is moved: every process runs its tests in the order of the file.
    assert all(order == sorted(order) for order in result.worker_orders)
