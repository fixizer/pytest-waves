"""Failure handling (architecture section 6, "Failure handling").

A wave fails with a failed or errored test.  A failed wave blocks the later
waves unless it is listed in waves_continue_on_failure.  Blocked tests are
skipped, and the reason names the wave that caused the block.

In a parallel run the controller decides, from the reports of all workers,
whether a wave runs, and the workers skip the tests of a blocked wave.  The
tests here hold in both ways of running.  With -x, a parallel run differs
from a sequential one in what pytest-xdist does when pytest stops the run;
that test says how.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

T1, T2, MORE = "test_a.py::test_1", "test_a.py::test_2", "test_a_more.py::test_more"
T3, T4 = "test_b.py::test_3", "test_c.py::test_4"


def three_waves(pytester, *, first_wave="a", setup="pass", call="pass", teardown="pass", third="pass", ini=""):
    """Waves a, b and c: wave a with two modules, waves b and c with one test each.

    ``first_wave`` gives wave a another name.  ``setup``, ``call`` and
    ``teardown`` are the statements that test_1, the first test of wave a, runs
    in these phases.  ``third`` is the body of test_3, the test of wave b.
    ``ini`` is added to the settings.
    """
    pytester.makeini(f'[pytest]\nwaves = "{first_wave}" b c\n' + ini)
    pytester.makepyfile(
        test_a=f"""
            import pytest

            pytestmark = pytest.mark.wave("{first_wave}")


            @pytest.fixture
            def resource():
                {setup}
                yield
                {teardown}


            def test_1(resource):
                {call}


            def test_2():
                pass
        """,
        test_a_more=f"""
            import pytest

            pytestmark = pytest.mark.wave("{first_wave}")


            def test_more():
                pass
        """,
        test_b=f"""
            import pathlib

            import pytest

            pytestmark = pytest.mark.wave("b")


            @pytest.fixture
            def touched():
                pathlib.Path(__file__).with_name("fixture_ran").touch()


            def test_3(touched):
                {third}
        """,
        test_c="""
            import pytest

            pytestmark = pytest.mark.wave("c")


            def test_4():
                pass
        """,
    )


@pytest.mark.parametrize("first_wave", ["a", ""], ids=["a", "empty name"])
def test_failed_wave_blocks_the_later_waves(pytester, run, first_wave):
    three_waves(pytester, first_wave=first_wave, call="assert False")

    result = run()

    assert result.ret == pytest.ExitCode.TESTS_FAILED
    # The failed wave runs to its end.  The tests of the later waves are skipped.
    assert result.outcomes == {T1: "failed", T2: "passed", MORE: "passed", T3: "skipped", T4: "skipped"}
    # Wave c is blocked because wave b is.  Its reason still names the first wave, also when its name is
    # empty: the settings and the marker take such a name.
    assert result.skip_reasons == {
        T3: f"wave 'b' is blocked: wave {first_wave!r} failed",
        T4: f"wave 'c' is blocked: wave {first_wave!r} failed",
    }
    # So does the cause in report.waves.
    skip = {"kind": "blocked", "cause": {"wave": first_wave, "group": None, "test": None}}
    assert [result.attributes[test, "setup"]["skip"] for test in (T3, T4)] == [skip, skip]
    # A blocked test is skipped before its fixtures are set up.
    assert not (pytester.path / "fixture_ran").exists()


def test_blocked_test_is_skipped_before_the_setup_hooks_of_its_directory(pytester, run):
    three_waves(pytester, call="assert False")
    # The conftest of a directory is loaded during collection, after the plugins.
    pytester.makepyfile(
        **{
            "sub/conftest": """
                def pytest_runtest_setup(item):
                    raise RuntimeError("this hook prepares the test")
            """,
            "sub/test_d": """
                import pytest


                @pytest.mark.wave("c")
                def test_5():
                    pass
            """,
        }
    )

    result = run()

    assert result.outcomes["sub/test_d.py::test_5"] == "skipped"


def test_blocked_test_is_skipped_where_a_fixture_has_replaced_pytest_skip(pytester, run):
    three_waves(pytester, call="assert False")
    # The first test sets the fixture up, and it is still there when the blocked tests come.
    pytester.makeconftest(
        """
        from unittest import mock

        import pytest


        @pytest.fixture(scope="session", autouse=True)
        def replaced():
            with mock.patch("pytest.skip"):
                yield
        """
    )

    result = run()

    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {T1: "failed", T2: "passed", MORE: "passed", T3: "skipped", T4: "skipped"}


@pytest.mark.parametrize("phase, outcome", [("setup", "error"), ("teardown", "passed, error")])
def test_error_in_setup_or_teardown_fails_the_wave(pytester, run, phase, outcome):
    three_waves(pytester, **{phase: "assert False"})

    result = run()

    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {T1: outcome, T2: "passed", MORE: "passed", T3: "skipped", T4: "skipped"}


@pytest.mark.parametrize(
    "call, outcome", [('pytest.skip("not here")', "skipped"), ('pytest.xfail("known")', "xfailed")]
)
def test_skip_and_xfail_do_not_fail_the_wave(pytester, run, call, outcome):
    three_waves(pytester, call=call)

    result = run()

    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes == {T1: outcome, T2: "passed", MORE: "passed", T3: "passed", T4: "passed"}


def test_failed_wave_listed_to_continue_does_not_block(pytester, run):
    three_waves(pytester, call="assert False", ini="waves_continue_on_failure = a\n")

    result = run()

    # The later waves run.  The failure stays a failure.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {T1: "failed", T2: "passed", MORE: "passed", T3: "passed", T4: "passed"}


def test_reason_names_the_failed_wave_that_caused_the_block(pytester, run):
    three_waves(pytester, call="assert False", third="assert False", ini="waves_continue_on_failure = a\n")

    result = run()

    # Wave a failed first, but the run continued after it.  Wave b is what blocks wave c.
    assert result.outcomes == {T1: "failed", T2: "passed", MORE: "passed", T3: "failed", T4: "skipped"}
    assert result.skip_reasons == {T4: "wave 'c' is blocked: wave 'b' failed"}


def test_blocked_wave_listed_to_continue_still_blocks(pytester, run):
    three_waves(pytester, call="assert False", ini="waves_continue_on_failure = b\n")

    result = run()

    assert result.outcomes == {T1: "failed", T2: "passed", MORE: "passed", T3: "skipped", T4: "skipped"}
    assert result.skip_reasons == {
        T3: "wave 'b' is blocked: wave 'a' failed",
        T4: "wave 'c' is blocked: wave 'a' failed",
    }


def test_wave_without_selected_tests_passes(pytester, run):
    three_waves(pytester, call="assert False")
    assert run().outcomes[T3] == "skipped"

    # The failing test of wave a is not selected, so nothing blocks waves b and c.
    result = run("test_b.py", "test_c.py")

    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes == {T3: "passed", T4: "passed"}


def test_blocked_wave_without_selected_tests_still_blocks(pytester, run):
    three_waves(pytester, call="assert False")

    result = run("test_a.py", "test_c.py")

    assert result.outcomes == {T1: "failed", T2: "passed", T4: "skipped"}
    assert result.skip_reasons == {T4: "wave 'c' is blocked: wave 'a' failed"}


def test_tests_not_run_after_exitfirst_leave_no_result(pytester, run):
    three_waves(pytester, call="assert False")

    result = run("-x")

    # pytest stops at the first failure.  The rest is not reported, not even as skipped.
    if run.parallel:
        # The worker that ran test_1 stops right after it, and test_2 does not run.  The other
        # worker was sent test_more and the item after it, test_3, before any test ran, so it
        # still runs test_more.  test_3 waits for its wave, which cannot start without test_2:
        # the shutdown command releases it without a verdict, and it is not reported.  pytest-xdist
        # ends a run that pytest stopped as interrupted.
        assert result.ret == pytest.ExitCode.INTERRUPTED
        assert result.outcomes == {T1: "failed", MORE: "passed"}
    else:
        assert result.ret == pytest.ExitCode.TESTS_FAILED
        assert result.outcomes == {T1: "failed"}
