"""Order of the tests (architecture section 6, "Order").

Waves run in the declared order.  The tests of a group run in pytest's order,
one right after the other, in one process.  A sequential run takes the groups
of a wave one at a time.

In a parallel run, the groups of a wave may run on different workers at the
same time, so only the order of the waves and the order within each group
are the same as in a sequential run.  The reports of a later wave reach the
controller after those of the earlier wave, because the later wave starts
only when the earlier one has finished.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)


def test_waves_run_in_the_declared_order(pytester, run):
    # The declared order differs from the order in the files and from alphabetical order.
    pytester.makepyprojecttoml(
        """
        [tool.pytest]
        waves = ["setup", "run", "cleanup"]
        """
    )
    source = """
        import pytest


        @pytest.mark.wave("cleanup")
        def test_cleanup():
            pass


        @pytest.mark.wave("run")
        def test_run():
            pass


        @pytest.mark.wave("setup")
        def test_setup():
            pass
    """
    pytester.makepyfile(test_a=source, test_b=source)

    result = run()

    assert result.ret == pytest.ExitCode.OK
    assert sorted(result.outcomes.values()) == ["passed"] * 6
    waves = [nodeid.rpartition("::test_")[2] for nodeid in result.order]
    assert waves == ["setup", "setup", "run", "run", "cleanup", "cleanup"]


@pytest.mark.parametrize("sequence", ["tuple", "deque", "Tests"])
def test_waves_run_in_the_declared_order_where_a_hook_sets_the_tests_as_another_sequence(pytester, run, sequence):
    pytester.makeini("[pytest]\nwaves = first second\nwaves_default = first\n")
    pytester.makeconftest(
        f"""
        from collections import UserList, deque


        class Tests(UserList):
            pass


        def pytest_collection_modifyitems(session, items):
            session.items = session.config.kept = {sequence}(items[:2])


        def pytest_sessionfinish(session):
            if session.items is getattr(session.config, "kept", None):
                session.config.rootpath.joinpath("kept").touch()
        """
    )
    pytester.makepyfile(
        """
        import pytest


        @pytest.mark.wave("second")
        def test_a():
            pass


        def test_b():
            pass


        def test_c():
            pass
        """
    )

    result = run()

    # pytest takes any sequence.  One that can be sorted stays the object that the hook set, with what a hook keeps in it.
    assert result.ret == pytest.ExitCode.OK
    assert [nodeid.rpartition("::")[2] for nodeid in result.order] == ["test_b", "test_a"]
    assert (pytester.path / "kept").exists() == (sequence == "Tests")


def test_collect_only_lists_the_tests_in_run_order(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = first second
        """
    )
    pytester.makepyfile(
        test_it="""
            import pytest


            @pytest.mark.wave("second")
            def test_second():
                pass


            @pytest.mark.wave("first")
            def test_first():
                pass
        """
    )

    result = run("--collect-only", "-q")

    # The order is applied before anything else looks at the collected tests.
    listed = [line for line in result.stdout.lines if "::" in line]
    assert listed == ["test_it.py::test_first", "test_it.py::test_second"]


def test_tests_of_a_group_run_in_pytest_order_one_after_the_other(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = main
        waves_default = main
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave_group("database")
            def test_a1():
                pass


            def test_a2():
                pass


            @pytest.mark.wave_group("database")
            def test_a3():
                pass
        """,
        test_b="""
            import pytest


            @pytest.mark.wave_group("database")
            def test_b1():
                pass


            def test_b2():
                pass
        """,
    )
    database = ["test_a.py::test_a1", "test_a.py::test_a3", "test_b.py::test_b1"]

    result = run()

    assert result.ret == pytest.ExitCode.OK
    # Within the group, the tests keep pytest's order, and nothing runs between them in their process.
    assert result.ran_together(*database)
    if not run.parallel:
        # A sequential run finishes a group before it starts the next one of the wave.
        assert result.order == [*database, "test_a.py::test_a2", "test_b.py::test_b2"]


@pytest.fixture
def install_and_web(pytester):
    """Waves install and web, and a module with tests in both.  test_a3 fails while A3_FAILS is set."""
    pytester.makeini(
        """
        [pytest]
        waves = install web
        waves_default = web
        """
    )
    pytester.makepyfile(
        test_a="""
            import os

            import pytest


            @pytest.mark.wave("install")
            def test_a1():
                pass


            def test_a2():
                pass


            def test_a3():
                assert "A3_FAILS" not in os.environ
        """
    )


# A second module with tests in both waves.
TEST_B = """
    import pytest


    def test_b1():
        pass


    @pytest.mark.wave("install")
    def test_b2():
        pass
"""
A1, A2, A3 = "test_a.py::test_a1", "test_a.py::test_a2", "test_a.py::test_a3"
B1, B2 = "test_b.py::test_b1", "test_b.py::test_b2"


def test_wave_order_holds_after_failed_first(pytester, run, monkeypatch, install_and_web):
    pytester.makepyfile(test_b=TEST_B)
    monkeypatch.setenv("A3_FAILS", "1")
    failing = run()
    monkeypatch.delenv("A3_FAILS")
    assert failing.outcomes[A3] == "failed"

    result = run("--ff")

    # pytest moves test_a3 to the very front.  It still waits for the wave install,
    # and within its group it stays first.
    assert result.ret == pytest.ExitCode.OK
    assert set(result.order[:2]) == {A1, B2}
    assert result.ran_together(A3, A2)
    if not run.parallel:
        assert result.order == [A1, B2, A3, A2, B1]


def test_wave_order_holds_after_new_first(pytester, run, install_and_web):
    assert run().ret == pytest.ExitCode.OK
    pytester.makepyfile(test_b=TEST_B)

    result = run("--nf")

    # pytest moves the tests of the new module to the front.  Each of them becomes the
    # first of its wave, and nothing more.
    assert result.ret == pytest.ExitCode.OK
    assert set(result.order[:2]) == {A1, B2}
    assert result.ran_together(A2, A3)
    if not run.parallel:
        assert result.order == [B2, A1, B1, A2, A3]
