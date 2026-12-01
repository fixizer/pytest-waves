"""The installed plugin is known to pytest under the name ``waves`` and registers what the README shows."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

README = Path(__file__).resolve().parents[1] / "README.md"


def test_plugin_is_registered_as_waves(pytestconfig):
    assert pytestconfig.pluginmanager.hasplugin("waves")


def test_plugin_can_be_blocked_by_its_name(pytester):
    assert pytester.parseconfig().pluginmanager.hasplugin("waves")
    assert not pytester.parseconfig("-p", "no:waves").pluginmanager.hasplugin("waves")


def test_plugin_works_without_pytest_xdist(pytester, run):
    pytester.makeini("[pytest]\nwaves = first second\n")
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

    # Without pytest-xdist nothing knows the hooks of pytest-xdist that pytest-waves implements.
    result = run("-p", "no:xdist")

    assert result.ret == pytest.ExitCode.OK
    assert result.order == ["test_it.py::test_first", "test_it.py::test_second"]
    # Nor is there the option of pytest-xdist that pytest-waves looks at for the plan.
    assert list(run("--waves-plan", "-p", "no:xdist").plan) == ["first", "second"]


def test_readme_example_runs_as_it_is(pytester, run):
    blocks = dict(reversed(re.findall(r"```(toml|python)\n(.*?)```", README.read_text(encoding="utf-8"), flags=re.S)))
    pytester.makepyprojecttoml(blocks["toml"])
    pytester.makepyfile(blocks["python"])

    # The strict options turn a setting or a marker that is not registered into an error.
    result = run("--strict-markers", "--strict-config")

    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes and set(result.outcomes.values()) == {"passed"}
