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


def test_readme_example_runs_as_it_is(pytester, run):
    blocks = dict(reversed(re.findall(r"```(toml|python)\n(.*?)```", README.read_text(encoding="utf-8"), flags=re.S)))
    pytester.makepyprojecttoml(blocks["toml"])
    pytester.makepyfile(blocks["python"])

    # The strict options turn a setting or a marker that is not registered into an error.
    result = run("--strict-markers", "--strict-config")

    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes and set(result.outcomes.values()) == {"passed"}
