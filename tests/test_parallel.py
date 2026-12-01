"""The parallel run with pytest-xdist (architecture section 6, "Tests for parallel runs only").

These tests have no sequential counterpart.  They pass ``-n`` themselves.
Section 7 of the architecture says which stage each of them comes with.
"""
from __future__ import annotations

import pytest


def test_plan_asked_for_with_workers_is_printed_and_no_worker_is_started(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = install web
        waves_default = web
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest


            def test_a1():
                assert False


            @pytest.mark.wave("install")
            def test_a2():
                pass
        """
    )

    result = run("--waves-plan", "-n", "2")

    # The plan is that of the sequential run: the process that was asked for it collects the tests itself.
    assert result.ret == pytest.ExitCode.OK
    assert result.plan == {
        "install": [("test_a.py", ["test_a.py::test_a2"])],
        "web": [("test_a.py", ["test_a.py::test_a1"])],
    }
    assert result.workers == []
    assert result.order == []


@pytest.mark.parametrize(
    "ini, error",
    [
        pytest.param(
            "[pytest]\nwaves = install web\nwaves_default = web\n",
            "ERROR: test_a.py::test_a1: wave 'instal' is not declared in the waves setting",
            id="undeclared wave",
        ),
        # Without a declaration, pytest-waves does not distribute the tests.  The marker is still an error.
        pytest.param(
            "[pytest]\n",
            "ERROR: test_a.py::test_a1: wave 'instal' is not declared in the waves setting",
            id="marker without any setting",
        ),
        pytest.param(
            "[pytest]\nwaves = install web install\nwaves_default = web\n",
            "ERROR: waves: wave 'install' is declared more than once",
            id="wave declared twice",
        ),
    ],
)
def test_configuration_error_is_told_once(pytester, run, ini, error):
    pytester.makeini(ini)
    source = """
        import pytest


        @pytest.mark.wave("instal")
        def test_{name}1():
            pass


        def test_{name}2():
            pass
    """
    pytester.makepyfile(test_a=source.format(name="a"), test_b=source.format(name="b"))

    result = run("-n", "3")

    # Every worker collects the tests and finds the error.  pytest ends the run with it as
    # it does in a sequential run: once, with its exit code, and without running a test.
    assert result.workers == ["gw0", "gw1", "gw2"]
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert result.errors == [error]
    assert result.order == []
    # Nothing else is reported about the error: no worker exits with it, and none is taken for crashed.
    output = result.stdout.str() + result.stderr.str()
    assert output.count(error.removeprefix("ERROR: ")) == 1
    assert "INTERNALERROR" not in output and "crashed" not in output
