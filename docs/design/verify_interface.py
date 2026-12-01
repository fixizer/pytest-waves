#!/usr/bin/env python3
"""Check, with pytest, the names of the public interface, how its settings are read and the README examples.

Usage
    python verify_interface.py [README]

The script writes, to a temporary directory, a stub plugin that registers
only the settings, markers and options of the public interface, and runs
pytest with the stub loaded like an installed plugin under the entry point
name waves.  It exits with status 0 if every check passes.  It is the evidence for
the public interface (the README) settled on 2026-12-01.  Without an
argument, it reads README.md at the repository root (two levels above this
script).  A missing README counts as a failure (before the repositories were
merged into one, a missing README was skipped).  The wording of pytest's
output may vary between versions, so the checks rely on exit codes where
possible.  Once pytest-waves exists, these checks are to move into the
plugin's functional tests (open item 9).

Even where pytest-waves is installed, the checks run against the stub
plugin, not the installed one (2026-12-01, after the stage 1 implementation).  The directory of the stub plugin comes
first on the path, so the stub is loaded first under the entry point name
waves, and the installed plugin of the same name is not loaded.  To check
pytest without the plugin, the script disables it with -p no:waves.

What it checks
    1. pytest has no option, marker or setting with the same names (nor has
       pytest-xdist, if it is installed)
    2. the three settings are read with the same values from every
       configuration file that pytest reads
    3. the case for a separate option to turn the plugin off: in a project
       that uses the plugin, --no-waves runs normally, whereas pytest's
       -p no:waves turns the markers and settings into warnings or errors
    4. --waves-plan can be made to end without running tests, using public
       hooks only
    5. the README is at most 80 lines and documents all seven public names,
       and its configuration and test examples are read as they are under the
       strict options
    6. the design documents (pytest-waves-*.md) in the directory of this script
       use only public names for settings, markers and options
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

STUB = '''
import pytest


def pytest_addoption(parser):
    group = parser.getgroup("waves")
    group.addoption("--waves-plan", action="store_true", default=False, help="print the wave plan")
    group.addoption("--no-waves", action="store_true", default=False, help="turn pytest-waves off")
    parser.addini("waves", "wave names in run order", type="args", default=[])
    parser.addini("waves_default", "wave of tests without a wave marker", type="string", default="")
    parser.addini("waves_continue_on_failure", "waves that do not block the next wave", type="args", default=[])


def pytest_configure(config):
    config.addinivalue_line("markers", "wave(name): put the test in a wave")
    config.addinivalue_line("markers", "wave_group(name=None, *, by=None): put the test in a group")


def pytest_report_header(config):
    return ["STUB waves=%r default=%r continue=%r" % (
        config.getini("waves"), config.getini("waves_default"), config.getini("waves_continue_on_failure"))]


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    if session.config.getoption("waves_plan"):
        print("STUB plan")
        return True
'''

TEST_WITH_WAVES = '''
import pytest

pytestmark = pytest.mark.wave("install")


@pytest.mark.wave_group(by="class")
class TestA:
    def test_1(self):
        pass


@pytest.mark.wave("web")
@pytest.mark.wave_group("db")
def test_2():
    pass
'''

TEST_PLAIN = '''
def test_plain():
    pass
'''

INI = "waves = install web cleanup\nwaves_default = web\nwaves_continue_on_failure = web\n"
INI_LINES = "waves =\n    install\n    web\n    cleanup\nwaves_default = web\nwaves_continue_on_failure = web\n"
TOML_LIST = 'waves = ["install", "web", "cleanup"]\nwaves_default = "web"\nwaves_continue_on_failure = ["web"]\n'
TOML_STR = 'waves = "install web cleanup"\nwaves_default = "web"\nwaves_continue_on_failure = "web"\n'

CONFIG_FILES = [
    ("pytest.ini", "pytest.ini", "[pytest]\n" + INI),
    ("pytest.ini, one per line", "pytest.ini", "[pytest]\n" + INI_LINES),
    ("tox.ini", "tox.ini", "[pytest]\n" + INI),
    ("setup.cfg", "setup.cfg", "[tool:pytest]\n" + INI),
    ("pyproject.toml [tool.pytest], list", "pyproject.toml", "[tool.pytest]\n" + TOML_LIST),
    ("pyproject.toml [tool.pytest.ini_options], list", "pyproject.toml", "[tool.pytest.ini_options]\n" + TOML_LIST),
    ("pyproject.toml [tool.pytest.ini_options], string", "pyproject.toml", "[tool.pytest.ini_options]\n" + TOML_STR),
    ("pytest.toml, list", "pytest.toml", "[pytest]\n" + TOML_LIST),
]
EXPECTED = "STUB waves=['install', 'web', 'cleanup'] default='web' continue=['web']"
PUBLIC_NAMES = (
    "waves", "waves_default", "waves_continue_on_failure", "wave(", "wave_group(",
    "--waves-plan", "--no-waves",
)


def main(argv: list[str]) -> int:
    readme = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[2] / "README.md"
    ok = True

    def check(name: str, expected: bool) -> None:
        nonlocal ok
        ok = ok and expected
        print("ok" if expected else "FAIL", "-", name)

    with tempfile.TemporaryDirectory() as tmp:
        # Load the stub like an installed plugin, under the entry point name waves.
        plugin_dir = Path(tmp) / "plugin"
        dist_info = plugin_dir / "pytest_waves_stub-0.dist-info"
        dist_info.mkdir(parents=True)
        (plugin_dir / "stubwaves.py").write_text(STUB, encoding="utf-8")
        (dist_info / "METADATA").write_text("Metadata-Version: 2.1\nName: pytest-waves-stub\nVersion: 0\n", encoding="utf-8")
        (dist_info / "entry_points.txt").write_text("[pytest11]\nwaves = stubwaves\n", encoding="utf-8")
        absent = dict(os.environ)
        installed = {**os.environ, "PYTHONPATH": str(plugin_dir)}

        def project(test_text: str, config_name: str = "pytest.ini", config_text: str = "[pytest]\n") -> Path:
            cwd = Path(tempfile.mkdtemp(dir=tmp))
            (cwd / config_name).write_text(config_text, encoding="utf-8")
            (cwd / "test_x.py").write_text(test_text, encoding="utf-8")
            return cwd

        def run(env: dict[str, str], cwd: Path, *args: str) -> tuple[int, str]:
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args],
                cwd=cwd, env=env, capture_output=True, text=True,
            )
            return done.returncode, done.stdout + done.stderr

        # 1. No name collides
        xdist = importlib.util.find_spec("xdist") is not None
        print("pytest-xdist:", "installed, checked as well" if xdist else "not installed, checking pytest only")
        plain = project(TEST_PLAIN)
        for option in ("--help", "--markers"):
            code, out = run(absent, plain, "-p", "no:waves", option)
            check(f"pytest without the plugin: {option} shows no name containing wave", code == 0 and "wave" not in out.lower())
        code, out = run(installed, plain, "--help")
        names = ("--waves-plan", "--no-waves", "waves (args)", "waves_default (string)", "waves_continue_on_failure (args)")
        check("the two options and three settings are registered without conflict", code == 0 and all(name in out for name in names))
        code, out = run(installed, plain, "--markers")
        check("the two markers are registered", code == 0 and "@pytest.mark.wave(name)" in out and "@pytest.mark.wave_group(" in out)

        # 2. Every configuration file gives the same values
        for name, config_name, config_text in CONFIG_FILES:
            code, out = run(installed, project(TEST_WITH_WAVES, config_name, config_text))
            check(f"read from {name}", code == 0 and EXPECTED in out)
        code, out = run(installed, project(TEST_WITH_WAVES, "pyproject.toml", "[tool.pytest]\n" + TOML_STR))
        check("pyproject.toml [tool.pytest]: pytest rejects a string (a list is required)",
              code != 0 and EXPECTED not in out)

        # 3. The case for a separate option to turn the plugin off
        using = project(TEST_WITH_WAVES, "pytest.ini", "[pytest]\n" + INI)
        code, out = run(installed, using, "--no-waves")
        check("project using the plugin: --no-waves runs without warnings", code == 0 and "warning" not in out.lower())
        code, out = run(installed, using, "-p", "no:waves")
        check("project using the plugin: with -p no:waves, the settings and markers cause warnings",
              code == 0 and "PytestConfigWarning" in out and "PytestUnknownMarkWarning" in out)
        code, out = run(installed, using, "-p", "no:waves", "--strict-markers")
        check("project using the plugin: -p no:waves with --strict-markers ends with an error", code != 0)
        code, out = run(installed, using, "-p", "no:waves", "--strict-config")
        check("project using the plugin: -p no:waves with --strict-config ends with an error", code != 0)

        # 4. --waves-plan
        code, out = run(installed, using, "--waves-plan")
        check("--waves-plan: can be made to end with exit code 0 without running tests",
              code == 0 and "STUB plan" in out and "passed" not in out)

        # 5. README
        check(f"the README exists ({readme})", readme.is_file())
        if readme.is_file():
            text = readme.read_text(encoding="utf-8")
            check("the README is at most 80 lines", len(text.splitlines()) <= 80)
            check("the README contains all seven public names", all(name in text for name in PUBLIC_NAMES))
            blocks = dict(reversed(re.findall(r"```(toml|python)\n(.*?)```", text, flags=re.S)))
            example = project(blocks.get("python", ""), "pyproject.toml", blocks.get("toml", ""))
            code, out = run(installed, example, "--strict-markers", "--strict-config")
            check("the README's configuration and test examples are read as they are under the strict options",
                  code == 0 and "STUB waves=[\'" in out and "warning" not in out.lower())

    # 6. Names used in the design documents
    allowed = {"waves_default", "waves_continue_on_failure", "wave_group", "--waves-plan", "--no-waves"}
    for doc in sorted(Path(__file__).parent.glob("pytest-waves-*.md")):
        used = set(re.findall(r"(?<![\w-])(waves?_[a-z_]+|--[a-z-]*wave[a-z-]*)", doc.read_text(encoding="utf-8")))
        check(f"{doc.name} uses only public names", used <= allowed)

    print("result:", "all checks passed" if ok else "some checks failed")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
