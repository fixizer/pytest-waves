"""Order of the tests (architecture section 6, "Order").

Waves run in the declared order.  The tests of a group run in pytest's order,
and a sequential run takes the groups of a wave one at a time.
"""
from __future__ import annotations

import pytest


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


def test_tests_of_a_group_run_in_pytest_order_one_group_at_a_time(pytester, run):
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
    # Within the group, the tests keep pytest's order.
    assert [nodeid for nodeid in result.order if nodeid in database] == database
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


def test_wave_order_holds_after_failed_first(pytester, run, monkeypatch, install_and_web):
    pytester.makepyfile(test_b=TEST_B)
    monkeypatch.setenv("A3_FAILS", "1")
    failing = run()
    monkeypatch.delenv("A3_FAILS")
    assert failing.outcomes["test_a.py::test_a3"] == "failed"

    result = run("--ff")

    # pytest moves test_a3 to the very front.  It still waits for the wave install,
    # and within its group it stays first.
    assert result.ret == pytest.ExitCode.OK
    assert result.order == [
        "test_a.py::test_a1",
        "test_b.py::test_b2",
        "test_a.py::test_a3",
        "test_a.py::test_a2",
        "test_b.py::test_b1",
    ]


def test_wave_order_holds_after_new_first(pytester, run, install_and_web):
    assert run().ret == pytest.ExitCode.OK
    pytester.makepyfile(test_b=TEST_B)

    result = run("--nf")

    # pytest moves the tests of the new module to the front.  Each of them becomes the
    # first of its wave, and nothing more.
    assert result.ret == pytest.ExitCode.OK
    assert result.order == [
        "test_b.py::test_b2",
        "test_a.py::test_a1",
        "test_b.py::test_b1",
        "test_a.py::test_a2",
        "test_a.py::test_a3",
    ]
