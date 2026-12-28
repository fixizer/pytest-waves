"""Stopping a group at its first failure (architecture section 6, "Stopping a group"; open item 17).

A group whose tests have stop_on_failure=True stops once one of its tests
fails or errors, in setup, call or teardown: its remaining tests are reported
as skipped, before their fixtures are set up, and the reason names the failed
test.  Skips and expected failures do not stop it.  The other groups and the
waves go on as before, and a group with the same key in another wave is a
group of its own.  The stop follows the selected tests in the order in which
they run.

The tests here hold in both ways of running: one worker runs the whole group,
and the stop is kept in the process that runs it.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

#: The marker that makes the group of a module stop at its first failure.
STOPS = 'pytest.mark.wave_group(by="module", stop_on_failure=True)'


def stopped(group: str, failed: str, kind: str = "group") -> str:
    """The reason of a test that the stop of its group skips.  A named group says that it is one (open item 23)."""
    return f"{kind} {group!r} is stopped: {failed} failed"


def test_group_stops_at_its_first_failure_and_the_others_go_on(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\n")
    pytester.makepyfile(
        test_a=f"""
            import pathlib

            import pytest

            pytestmark = [pytest.mark.wave("a"), {STOPS}]


            @pytest.fixture
            def touched():
                pathlib.Path(__file__).with_name("fixture_ran").touch()


            def test_1():
                pass


            def test_2():
                assert False


            def test_3(touched):
                pass


            @pytest.mark.skip(reason="mine")
            def test_4():
                pass
        """,
        test_c="""
            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_1():
                assert False


            def test_2():
                pass
        """,
        test_d=f"""
            import pytest

            pytestmark = [pytest.mark.wave("b"), {STOPS}]


            @pytest.mark.skip(reason="mine")
            def test_later():
                pass
        """,
    )

    result = run()

    # test_2 stops its group: the tests after it are skipped, and the reason names it.  The group of
    # test_c does not stop, so its second test runs.  Wave a fails as it does without a stop and
    # blocks wave b, whose test keeps the block as its reason.  test_4 and test_later have a skip
    # marker of their own, and the stop and the block still come first.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {
        "test_a.py::test_1": "passed",
        "test_a.py::test_2": "failed",
        "test_a.py::test_3": "skipped",
        "test_a.py::test_4": "skipped",
        "test_c.py::test_1": "failed",
        "test_c.py::test_2": "passed",
        "test_d.py::test_later": "skipped",
    }
    assert result.skip_reasons == {
        "test_a.py::test_3": stopped("test_a.py", "test_a.py::test_2"),
        "test_a.py::test_4": stopped("test_a.py", "test_a.py::test_2"),
        "test_d.py::test_later": "wave 'b' is blocked: wave 'a' failed",
    }
    # A test that the stop skips is skipped before its fixtures are set up.
    assert not (pytester.path / "fixture_ran").exists()


@pytest.mark.parametrize(
    "xfail, call, args, outcome",
    [
        pytest.param(None, "assert False", [], "failed", id="no xfail marker"),
        # pytest reports a test with the marker as failed in these cases ...
        pytest.param("strict=True", "pass", [], "failed", id="strict xfail that passes"),
        pytest.param("raises=KeyError", "assert False", [], "failed", id="xfail with another exception"),
        pytest.param("strict=False", "assert False", ["--runxfail"], "failed", id="xfail with --runxfail"),
        # ... and not in these.
        pytest.param("strict=False", "pass", [], "xpassed", id="xfail that passes"),
        pytest.param("raises=AssertionError", "assert False", [], "xfailed", id="xfail with the exception of raises"),
    ],
)
def test_only_a_test_that_is_reported_as_failed_stops_its_group_and_fails_its_wave(
    pytester, run, xfail, call, args, outcome
):
    pytester.makeini("[pytest]\nwaves = a b\n")
    marker = "" if xfail is None else f"@pytest.mark.xfail({xfail})"
    pytester.makepyfile(
        test_a=f"""
            import pytest

            pytestmark = [pytest.mark.wave("a"), {STOPS}]


            {marker}
            def test_1():
                {call}


            def test_2():
                pass
        """,
        test_b="""
            import pytest

            pytestmark = pytest.mark.wave("b")


            def test_later():
                pass
        """,
    )

    result = run(*args)

    # The outcome that pytest gives the test decides, not its marker.
    if outcome == "failed":
        # The only failure of wave a is in a group that stops.  It fails the wave as any failure does,
        # and wave b is blocked.
        assert result.ret == pytest.ExitCode.TESTS_FAILED
        assert result.outcomes == {
            "test_a.py::test_1": "failed",
            "test_a.py::test_2": "skipped",
            "test_b.py::test_later": "skipped",
        }
        assert result.skip_reasons == {
            "test_a.py::test_2": stopped("test_a.py", "test_a.py::test_1"),
            "test_b.py::test_later": "wave 'b' is blocked: wave 'a' failed",
        }
    else:
        assert result.ret == pytest.ExitCode.OK
        assert result.outcomes == {
            "test_a.py::test_1": outcome,
            "test_a.py::test_2": "passed",
            "test_b.py::test_later": "passed",
        }


@pytest.mark.parametrize(
    "phase, marker, outcome",
    [
        pytest.param("setup", "", "error", id="setup"),
        pytest.param("teardown", "", "passed, error", id="teardown"),
        # The marker names another exception, so pytest reports an error here as well.
        pytest.param("setup", "@pytest.mark.xfail(raises=KeyError)", "error", id="setup, xfail marker"),
        pytest.param("teardown", "@pytest.mark.xfail(raises=KeyError)", "xpassed, error", id="teardown, xfail marker"),
    ],
)
def test_error_in_setup_or_teardown_stops_the_group_and_fails_its_wave(pytester, run, phase, marker, outcome):
    pytester.makeini("[pytest]\nwaves = a b\nwaves_default = a\n")
    setup, teardown = ("assert False", "pass") if phase == "setup" else ("pass", "assert False")
    pytester.makepyfile(
        test_a=f"""
            import pytest

            pytestmark = {STOPS}


            @pytest.fixture
            def resource():
                {setup}
                yield
                {teardown}


            {marker}
            def test_1(resource):
                pass


            def test_2():
                pass
        """,
        test_b="""
            import pytest


            @pytest.mark.wave("b")
            def test_later():
                pass
        """,
    )

    result = run()

    assert result.outcomes == {
        "test_a.py::test_1": outcome,
        "test_a.py::test_2": "skipped",
        "test_b.py::test_later": "skipped",
    }
    assert result.skip_reasons == {
        "test_a.py::test_2": stopped("test_a.py", "test_a.py::test_1"),
        "test_b.py::test_later": "wave 'b' is blocked: wave 'a' failed",
    }


def test_rest_of_a_stopped_group_is_skipped_where_a_fixture_has_replaced_pytest_skip(pytester, run):
    pytester.makeini("[pytest]\nwaves = a\n")
    pytester.makepyfile(
        test_a=f"""
            from unittest import mock

            import pytest

            pytestmark = [pytest.mark.wave("a"), {STOPS}]


            @pytest.fixture(scope="module", autouse=True)
            def replaced():
                with mock.patch("pytest.skip"):
                    yield


            def test_1():
                assert False


            def test_2():
                pass
        """
    )

    result = run()

    # The fixture is still set up when test_2 comes.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_a.py::test_1": "failed", "test_a.py::test_2": "skipped"}


def test_reason_names_the_first_failure_of_the_group_also_after_a_later_one(pytester, run):
    pytester.makeini("[pytest]\nwaves = a\nwaves_default = a\n")
    chain = 'pytest.mark.wave_group("chain", stop_on_failure=True)'
    pytester.makepyfile(
        test_m1=f"""
            import pytest

            pytestmark = {chain}


            @pytest.fixture(scope="module")
            def resource():
                yield
                raise RuntimeError("teardown of the module")


            def test_second_by_name(resource):
                assert False


            def test_first_by_name():
                pass
        """,
        test_m2=f"""
            import pytest

            pytestmark = {chain}


            def test_3():
                pass
        """,
    )

    result = run()

    # test_second_by_name stops the group.  The fixture of its module is torn down when the run leaves the module, in the
    # teardown of test_first_by_name, which the stop skipped, and that error is a failure of the group as well.  The first
    # failure stays the one that the reasons and the attribute of the reports name.
    failed, skipped, other = "test_m1.py::test_second_by_name", "test_m1.py::test_first_by_name", "test_m2.py::test_3"
    assert result.outcomes == {failed: "failed", skipped: "skipped, error", other: "skipped"}
    first = stopped("chain", failed, "named group")
    assert result.skip_reasons == {skipped: first, other: first}
    causes = {test: result.attributes[test, "setup"]["skip"]["cause"]["test"] for test in (skipped, other)}
    assert causes == {skipped: failed, other: failed}


@pytest.mark.parametrize("first, outcome", [('pytest.skip("not now")', "skipped"), ('pytest.xfail("known")', "xfailed")])
def test_skip_and_xfail_do_not_stop_the_group(pytester, run, first, outcome):
    pytester.makeini("[pytest]\nwaves = a\nwaves_default = a\n")
    pytester.makepyfile(
        test_a=f"""
            import pytest

            pytestmark = {STOPS}


            def test_1():
                {first}


            def test_2():
                pass
        """
    )

    result = run()

    assert result.outcomes == {"test_a.py::test_1": outcome, "test_a.py::test_2": "passed"}


def test_stop_reaches_the_whole_group_and_no_group_of_another_wave(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\nwaves_continue_on_failure = a\n")
    chain = 'pytest.mark.wave_group("chain", stop_on_failure=True)'
    pytester.makepyfile(
        test_n1=f"""
            import pytest

            pytestmark = [pytest.mark.wave("a"), {chain}]


            def test_1():
                pass


            def test_2():
                assert False
        """,
        test_n2=f"""
            import pytest

            pytestmark = [pytest.mark.wave("a"), {chain}]


            def test_3():
                pass


            def test_4():
                pass
        """,
        test_n3=f"""
            import pytest

            pytestmark = [pytest.mark.wave("b"), {chain}]


            def test_5():
                pass


            def test_6():
                pass
        """,
    )

    result = run()

    # The group "chain" of wave a spans two modules, and the stop reaches all of it.  The group of
    # the same name in wave b is another group: wave a continues on failure, and that group runs.
    assert result.outcomes == {
        "test_n1.py::test_1": "passed",
        "test_n1.py::test_2": "failed",
        "test_n2.py::test_3": "skipped",
        "test_n2.py::test_4": "skipped",
        "test_n3.py::test_5": "passed",
        "test_n3.py::test_6": "passed",
    }
    assert set(result.skip_reasons.values()) == {stopped("chain", "test_n1.py::test_2", "named group")}


def test_stop_does_not_reach_a_group_of_another_kind_with_the_same_key(pytester, run):
    pytester.makeini("[pytest]\nwaves = main\nwaves_default = main\n")
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave_group(by="module", stop_on_failure=True)
            def test_1():
                assert False


            @pytest.mark.wave_group(by="module", stop_on_failure=True)
            def test_2():
                pass


            @pytest.mark.wave_group("test_a.py", stop_on_failure=True)
            def test_3():
                pass
        """
    )

    result = run(*["-n", "1"] * run.parallel)  # one worker, which has both groups

    # The name "test_a.py" is the key of the module's group as well, and both groups stop at their first
    # failure.  They are two groups all the same: the failure of test_1 skips test_2 and not test_3.
    assert result.outcomes == {
        "test_a.py::test_1": "failed",
        "test_a.py::test_2": "skipped",
        "test_a.py::test_3": "passed",
    }
    assert result.skip_reasons == {"test_a.py::test_2": stopped("test_a.py", "test_a.py::test_1")}


def test_group_that_does_not_stop_goes_on_beside_a_group_of_another_kind_with_its_key_that_stops(pytester, run):
    pytester.makeini("[pytest]\nwaves = main\nwaves_default = main\n")
    pytester.makepyfile(
        test_a="""
            import pytest


            def test_1():
                assert False


            def test_2():
                pass


            @pytest.mark.wave_group("test_a.py", stop_on_failure=True)
            def test_3():
                pass
        """
    )

    result = run(*["-n", "1"] * run.parallel)  # one worker, which has both groups

    # Only the group named "test_a.py" stops at its first failure, and it has none.  The module's group, which has the same key
    # and the failure of test_1, goes on.
    assert result.outcomes == {
        "test_a.py::test_1": "failed",
        "test_a.py::test_2": "passed",
        "test_a.py::test_3": "passed",
    }


def test_test_of_a_blocked_wave_keeps_the_block_as_its_reason_when_its_group_has_stopped(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b c\n")
    group = 'pytest.mark.wave_group("g", stop_on_failure=True)'
    pytester.makepyfile(
        test_m0="""
            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_x1():
                pass


            def test_x2():
                pass
        """,
        test_m1=f"""
            import pytest


            @pytest.fixture(scope="module")
            def resource():
                yield
                raise RuntimeError("teardown of the module")


            @pytest.mark.wave("a")
            def test_a1(resource):
                assert False


            @pytest.mark.wave("b")
            @{group}
            def test_b1():
                pass
        """,
        test_m2=f"""
            import pytest


            @pytest.mark.wave("b")
            @{group}
            def test_b2():
                pass
        """,
        test_m3="""
            import pytest


            @pytest.mark.wave("c")
            def test_c1():
                pass
        """,
    )

    result = run()

    # test_a1 fails and blocks wave b.  test_b1 is skipped by the block, and the fixture of its
    # module is torn down in its teardown: that error stops group g.  So test_b2 is both blocked
    # and stopped, and it keeps the block as its reason.  The layout makes test_b1 come right after
    # test_a1 in one process: in a sequential run test_a1 is the last test of wave a, and with -n 2
    # each worker first gets one group of wave a, the worker of test_x1 gets test_x2 next, and the
    # worker of test_a1, whose group has no test left, parks on test_b1.  Wave b did not run, so that
    # error does not make it a failed wave: wave a is what blocks wave c as well.
    blocked = "wave 'b' is blocked: wave 'a' failed"
    assert result.outcomes == {
        "test_m0.py::test_x1": "passed",
        "test_m0.py::test_x2": "passed",
        "test_m1.py::test_a1": "failed",
        "test_m1.py::test_b1": "skipped, error",
        "test_m2.py::test_b2": "skipped",
        "test_m3.py::test_c1": "skipped",
    }
    assert result.skip_reasons == {
        "test_m1.py::test_b1": blocked,
        "test_m2.py::test_b2": blocked,
        "test_m3.py::test_c1": "wave 'c' is blocked: wave 'a' failed",
    }


def test_parametrized_cases_are_tests_of_their_group(pytester, run):
    pytester.makeini("[pytest]\nwaves = a\nwaves_default = a\n")
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave_group(by="class", stop_on_failure=True)
            class TestSteps:
                @pytest.mark.parametrize("n", [1, 2])
                def test_case(self, n):
                    assert n != 1

                def test_after(self):
                    pass
        """
    )

    result = run()

    failed = "test_a.py::TestSteps::test_case[1]"
    assert result.outcomes == {
        failed: "failed",
        "test_a.py::TestSteps::test_case[2]": "skipped",
        "test_a.py::TestSteps::test_after": "skipped",
    }
    assert set(result.skip_reasons.values()) == {stopped("test_a.py::TestSteps", failed)}


GROUP_OF_FOUR = f"""
    import os

    import pytest

    pytestmark = {STOPS}


    def test_1():
        assert not os.environ.get("FAIL_1")


    def test_2():
        pass


    def test_3():
        assert not os.environ.get("FAIL_3")


    def test_4():
        pass
"""
T1, T2, T3, T4 = (f"test_a.py::test_{n}" for n in range(1, 5))


def test_test_that_is_not_selected_does_not_stop_the_group(pytester, run, monkeypatch):
    pytester.makeini("[pytest]\nwaves = a\nwaves_default = a\n")
    pytester.makepyfile(test_a=GROUP_OF_FOUR)
    monkeypatch.setenv("FAIL_1", "1")

    assert run().outcomes == {T1: "failed", T2: "skipped", T3: "skipped", T4: "skipped"}
    assert run("-k", "not test_1").outcomes == {T2: "passed", T3: "passed", T4: "passed"}


def test_stop_follows_the_order_in_which_the_tests_run(pytester, run, monkeypatch):
    pytester.makeini("[pytest]\nwaves = a\nwaves_default = a\n")
    pytester.makepyfile(test_a=GROUP_OF_FOUR)
    monkeypatch.setenv("FAIL_3", "1")
    assert run().outcomes == {T1: "passed", T2: "passed", T3: "failed", T4: "skipped"}

    result = run("--ff")

    # --ff moves test_3, which failed last time, to the front of its group, so its failure stops
    # all the other tests.
    assert result.order == [T3, T1, T2, T4]
    assert result.outcomes == {T3: "failed", T1: "skipped", T2: "skipped", T4: "skipped"}
    assert set(result.skip_reasons.values()) == {stopped("test_a.py", T3)}


def test_no_waves_turns_the_stop_off(pytester, run, monkeypatch):
    pytester.makeini("[pytest]\nwaves = a\nwaves_default = a\n")
    pytester.makepyfile(test_a=GROUP_OF_FOUR)
    monkeypatch.setenv("FAIL_1", "1")

    result = run("--no-waves")

    assert result.outcomes == {T1: "failed", T2: "passed", T3: "passed", T4: "passed"}


def test_skips_with_the_same_reason_are_one_line_of_the_summary(pytester, run, monkeypatch):
    pytester.makeini("[pytest]\nwaves = a b\nwaves_default = a\n")
    later = """
        import pytest


        @pytest.mark.wave("b")
        def test_later():
            pass
    """
    pytester.makepyfile(test_a=GROUP_OF_FOUR, test_b=later, test_c=later)
    monkeypatch.setenv("FAIL_1", "1")

    result = run("-rs")

    # pytest's -rs folds skips with the same location and reason into one line (open item 6).  The
    # stop makes its skips at one place, not at the locations of the tests, and so does the block, here
    # for tests of two modules.  The reason names the failed test, or the blocked wave and the failed one.
    result.stdout.fnmatch_lines(
        [
            f"SKIPPED [[]3[]] *: {stopped('test_a.py', T1)}",
            "SKIPPED [[]2[]] *: wave 'b' is blocked: wave 'a' failed",
        ]
    )
