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
    5. the README documents all eight public names, and its configuration
       and test examples (its first toml and its first python block) are read
       as they are under the strict options
    6. the design documents (pytest-waves-*.md) in the directory of this script
       use only public names for settings, markers and options
    7. a wave with subwaves (stage 9, 2026-12-31; open item 30): the README
       shows one in a toml and in an ini block, which give the same settings;
       and from every configuration file, over several lines, in quotes and
       with -o, pytest gives the entry whole or in pieces, which are the same
       waves once the pieces are joined.  The configuration errors of
       pytest-waves itself, as web/extra beside a divided web, are for the
       test that runs these blocks with the plugin
"""
from __future__ import annotations

import ast
import importlib.util
import json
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
    config.addinivalue_line("markers", "wave_group(name=None, *, by=None, stop_on_failure=False, no_partial_selection=False): put the test in a group")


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


def ini(waves: list[str], default: str, going_on: list[str]) -> str:
    return f"waves = {' '.join(waves)}\nwaves_default = {default}\nwaves_continue_on_failure = {' '.join(going_on)}\n"


def ini_lines(waves: list[str], default: str, going_on: list[str]) -> str:
    lines = "".join(f"\n    {wave}" for wave in waves)
    return f"waves ={lines}\nwaves_default = {default}\nwaves_continue_on_failure = {' '.join(going_on)}\n"


def toml_list(waves: list[str], default: str, going_on: list[str]) -> str:
    return f'waves = {json.dumps(waves)}\nwaves_default = "{default}"\nwaves_continue_on_failure = {json.dumps(going_on)}\n'


def toml_str(waves: list[str], default: str, going_on: list[str]) -> str:
    return f'waves = "{" ".join(waves)}"\nwaves_default = "{default}"\nwaves_continue_on_failure = "{" ".join(going_on)}"\n'


#: Each kind of configuration file: its name in the output, that of the file, its table or section, and how the settings are written there.
CONFIG_FILES = [
    ("pytest.ini", "pytest.ini", "[pytest]\n", ini),
    ("pytest.ini, one per line", "pytest.ini", "[pytest]\n", ini_lines),
    ("tox.ini", "tox.ini", "[pytest]\n", ini),
    ("setup.cfg", "setup.cfg", "[tool:pytest]\n", ini),
    ("pyproject.toml [tool.pytest], list", "pyproject.toml", "[tool.pytest]\n", toml_list),
    ("pyproject.toml [tool.pytest.ini_options], list", "pyproject.toml", "[tool.pytest.ini_options]\n", toml_list),
    ("pyproject.toml [tool.pytest.ini_options], string", "pyproject.toml", "[tool.pytest.ini_options]\n", toml_str),
    ("pytest.toml, list", "pytest.toml", "[pytest]\n", toml_list),
]
SETTINGS = (["install", "web", "cleanup"], "web", ["web"])
EXPECTED = "STUB waves=['install', 'web', 'cleanup'] default='web' continue=['web']"
PUBLIC_NAMES = (
    "waves", "waves_default", "waves_continue_on_failure", "wave(", "wave_group(",
    "--waves-plan", "--no-waves", "report.waves",
)


def given(out: str) -> tuple[list[str], str, list[str]] | None:
    """The three settings as pytest gave them to the stub, from its line in the output."""
    line = re.search(r"^STUB waves=(\[.*\]) default=(.*) continue=(\[.*\])$", out, flags=re.M)
    return None if line is None else tuple(ast.literal_eval(value) for value in line.groups())


def joined(pieces: list[str]) -> list[str]:
    """The entries of waves: from a piece with an open brace on, the pieces are one entry until the brace is closed."""
    entries: list[str] = []
    for piece in pieces:
        if entries and entries[-1].count("{") > entries[-1].count("}"):
            entries[-1] += " " + piece
        else:
            entries.append(piece)
    return entries


def run_order(pieces: list[str]) -> tuple[list[str], set[str]] | None:
    """The waves that hold tests, in run order, and the divided ones; None if an entry with a brace has not the form of the README."""
    waves: list[str] = []
    divided: set[str] = set()
    for entry in joined(pieces):
        if "{" not in entry and "}" not in entry:
            waves.append(entry)
            continue
        form = re.fullmatch(r"\s*([^{}/]*[^{}/\s])/\{([^{}/]+)\}\s*", entry)
        if form is None:
            return None
        names = [name.strip() for name in form[2].split(",")]
        if len(names) > 1 and not names[-1]:
            names.pop()  # a comma after the last subwave
        if any(len(name.split()) != 1 for name in names):
            return None
        divided.add(form[1])
        waves.extend(f"{form[1]}/{name}" for name in names)
    return waves, divided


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
        for name, config_name, head, write in CONFIG_FILES:
            code, out = run(installed, project(TEST_WITH_WAVES, config_name, head + write(*SETTINGS)))
            check(f"read from {name}", code == 0 and EXPECTED in out)
        code, out = run(installed, project(TEST_WITH_WAVES, "pyproject.toml", "[tool.pytest]\n" + toml_str(*SETTINGS)))
        check("pyproject.toml [tool.pytest]: pytest rejects a string (a list is required)",
              code != 0 and EXPECTED not in out)

        # 3. The case for a separate option to turn the plugin off
        using = project(TEST_WITH_WAVES, "pytest.ini", "[pytest]\n" + ini(*SETTINGS))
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
            check("the README contains all eight public names", all(name in text for name in PUBLIC_NAMES))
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

        # 7. A wave with subwaves, in the form that the README shows
        if readme.is_file():
            shown = {}
            for kind, config_name in (("toml", "pyproject.toml"), ("ini", "pytest.ini")):
                texts = [block for block in re.findall(rf"```{kind}\n(.*?)```", text, flags=re.S) if "{" in block]
                check(f"the README has one {kind} block with a divided wave", len(texts) == 1)
                for block in texts:
                    code, out = run(installed, project(TEST_PLAIN, config_name, block), "--strict-config")
                    settings = given(out) if code == 0 and "warning" not in out.lower() else None
                    order = None if settings is None else run_order(settings[0])
                    check(f"the README's {kind} block with a divided wave is read, and the wave has its form", order is not None and bool(order[1]))
                    if order is not None:
                        waves, divided = order
                        check(f"the README's {kind} block with a divided wave: every wave once, and the other settings name a wave of it",
                              len(set(waves)) == len(waves) and settings[1] in waves and set(settings[2]) <= {*waves, *divided})
                        shown[kind] = (settings, order)
            check("the README's toml and ini blocks with a divided wave give the same settings",
                  len(shown) == 2 and shown["toml"][1] == shown["ini"][1] and shown["toml"][0][1:] == shown["ini"][0][1:])
            if "toml" in shown:
                (entries, default, going_on), order = shown["toml"]
                in_pieces = " ".join(entries).split()
                check("a divided wave: the README's form has white space in it, so a string gives it in pieces",
                      joined(entries) == entries and len(in_pieces) > len(entries))
                forms = [(name, config_name, head + write(entries, default, going_on), [], entries if write is toml_list else in_pieces)
                         for name, config_name, head, write in CONFIG_FILES]
                # The same over several lines, with a comma after the last subwave.
                lines = [re.sub(r"\{\s*(.*?)\s*,?\s*\}", lambda form: "{\n        " + re.sub(r",\s*", ",\n        ", form[1]) + ",\n    }", entry)
                         for entry in entries]
                in_lines = " ".join(lines).split()
                forms += [
                    ("pytest.ini, over several lines", "pytest.ini", "[pytest]\n" + ini_lines(lines, default, going_on), [], in_lines),
                    ("pyproject.toml [tool.pytest], over several lines", "pyproject.toml",
                     "[tool.pytest]\nwaves = [\n" + "".join(f'    """{entry}""",\n' for entry in lines) + "]\n", [], lines),
                    ("pyproject.toml [tool.pytest.ini_options], string over several lines", "pyproject.toml",
                     '[tool.pytest.ini_options]\nwaves = """\n' + "\n".join(lines) + '"""\n', [], in_lines),
                    ("pyproject.toml [tool.pytest], a list that is split after the commas", "pyproject.toml",
                     f"[tool.pytest]\nwaves = {json.dumps(in_pieces)}\n", [], in_pieces),
                    ("pytest.ini, in quotes", "pytest.ini", "[pytest]\nwaves = " + " ".join(f'"{entry}"' for entry in entries) + "\n", [], entries),
                    ("-o", "pytest.ini", "[pytest]\n", ["-o", "waves=" + " ".join(entries)], in_pieces),
                ]
                for name, config_name, config_text, args, expected in forms:
                    code, out = run(installed, project(TEST_PLAIN, config_name, config_text), *args)
                    settings = given(out) if code == 0 else None
                    how = "whole" if joined(expected) == expected else "in pieces"
                    check(f"a divided wave from {name}: {how}, and the same waves",
                          settings is not None and settings[0] == expected and run_order(settings[0]) == order)

    print("result:", "all checks passed" if ok else "some checks failed")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
