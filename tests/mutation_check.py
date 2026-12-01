#!/usr/bin/env python3
"""Mutation check: do the tests notice when the implementation breaks a rule?

Usage
    python tests/mutation_check.py [WORD ...]

Every entry of MUTATIONS is one small change to the implementation that breaks
one rule of pytest-waves.  For each entry the script copies src/ to a temporary
directory, makes the change in the copy and runs the tests against the copy.
The tests have to fail then.  Nothing in the repository is changed.

The first run is the control: the copy without a change, which has to pass.
With words given, only the entries with one of the words in their name are run
after it.

What a line of the output says
    ok        the control passed
    killed    tests failed, as they should; the first of them are listed
    SURVIVED  all tests passed, so no test covers the rule.  A test is missing,
              or the changed code does nothing and can go
    STALE     the text to change is not in the source exactly once.  The source
              has changed: bring the entry up to date
    BROKEN    pytest gave no test result.  The change breaks more than a rule,
              for example the import of the plugin, and shows nothing

The exit code is 0 if the control passed and every entry that was run was
killed.

Keeping the list
    The entries follow the source line by line, so they change with it.  New
    code gets one entry for each rule it keeps: take a check out, drop a
    condition, use the value next to the right one.  Look at the killed
    entries as well.  If nearly all tests fail, the change broke the plugin as
    a whole and not one rule.

The tests run against the copy because PYTHONPATH names it: Python looks there
before it looks where "pip install -e ." put the package.  The script checks
this before the first run.

The plugin is loaded into the run of the tests itself as well.  That run gets
--no-waves, so that a change shows only in the runs the tests start themselves
and it is a test that has to notice it.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[1]


class Mutation(NamedTuple):
    #: The rule that is broken.
    name: str
    #: The module of src/pytest_waves that is changed.
    file: str
    #: Text that stands in the module exactly once, and the text that takes its place.
    old: str
    new: str


MUTATIONS = [
    # plugin.py: turning off, order, blocking
    Mutation(
        "--no-waves ignored",
        "plugin.py",
        '    if not config.getoption("no_waves"):\n        config',
        "    if True:\n        config",
    ),
    Mutation(
        "order applied after other plugins have seen the tests (collection_finish without tryfirst)",
        "plugin.py",
        "    @pytest.hookimpl(tryfirst=True)\n    def pytest_collection_finish",
        "    def pytest_collection_finish",
    ),
    Mutation(
        "blocked test skipped after other setup hooks (runtest_setup without tryfirst)",
        "plugin.py",
        "    @pytest.hookimpl(tryfirst=True)\n    def pytest_runtest_setup",
        "    def pytest_runtest_setup",
    ),
    Mutation(
        "blocked tests not skipped",
        "plugin.py",
        "            if cause is not None:\n                pytest.skip(",
        "            if False:\n                pytest.skip(",
    ),
    Mutation(
        "reports not counted",
        "plugin.py",
        "            self._state.add_report(wave, report)",
        "            pass",
    ),
    Mutation(
        "tests sorted by wave only, groups not kept together",
        "plugin.py",
        "        return wave_index[group.wave], first[group]",
        "        return wave_index[group.wave], 0",
    ),
    Mutation(
        "group stands where its last test stood",
        "plugin.py",
        "        first.setdefault(classification.groups[item.nodeid], position)",
        "        first[classification.groups[item.nodeid]] = position",
    ),
    # plugin.py: the plan
    Mutation(
        "plan printed despite collection errors",
        "plugin.py",
        '    if session.testsfailed and not config.getoption("continue_on_collection_errors"):\n'
        "        return None  # pytest stops the run because of the collection errors\n",
        "",
    ),
    Mutation(
        "tests run after the plan",
        "plugin.py",
        "        write(line)\n    return True",
        "        write(line)\n    return None",
    ),
    Mutation(
        "no notice in place of the plan when turned off",
        "plugin.py",
        '        lines = ["no plan: pytest-waves is turned off (--no-waves)"]',
        "        lines = []",
    ),
    Mutation(
        "no notice in place of the plan when the run is left alone",
        "plugin.py",
        '        lines = ["no plan: this run uses none of the pytest-waves settings and markers"]',
        "        lines = []",
    ),
    Mutation(
        "notice of a run left alone given when turned off",
        "plugin.py",
        '    if run is None:\n        lines = ["no plan: pytest-waves is turned off (--no-waves)"]',
        '    if run is None:\n        lines = ["no plan: this run uses none of the pytest-waves settings and markers"]',
    ),
    Mutation(
        "notice of turned off given when the run is left alone",
        "plugin.py",
        "    elif run.classification is None:\n"
        '        lines = ["no plan: this run uses none of the pytest-waves settings and markers"]',
        "    elif run.classification is None:\n"
        '        lines = ["no plan: pytest-waves is turned off (--no-waves)"]',
    ),
    Mutation(
        "plan takes groups of the same key for one group",
        "plugin.py",
        "                tests.setdefault(group, []).append(item.nodeid)",
        "                tests.setdefault(group._replace(kind=''), []).append(item.nodeid)",
    ),
    # classify.py: the run that is left alone, the configuration errors
    Mutation(
        "every run is classified, none is left alone",
        "classify.py",
        "    if not (waves or default or continue_on_failure or any(_has_marker(item) for item in items)):\n"
        "        return None\n",
        "",
    ),
    Mutation(
        "wave_group marker alone does not make the run one to classify",
        "classify.py",
        ' or item.get_closest_marker("wave_group") is not None',
        "",
    ),
    Mutation(
        "wave declared twice accepted",
        "classify.py",
        "        if waves.count(name) > 1:",
        "        if False:",
    ),
    Mutation(
        "only the first declared wave checked for being declared twice",
        "classify.py",
        "    for name in waves:\n",
        "    for name in waves[:1]:\n",
    ),
    Mutation(
        "wave names in the settings not checked",
        "classify.py",
        '            if name not in waves:\n                raise pytest.UsageError(f"{setting}',
        '            if False:\n                raise pytest.UsageError(f"{setting}',
    ),
    Mutation(
        "wave name in the marker not checked",
        "classify.py",
        "    if marker.args[0] not in waves:",
        "    if False:",
    ),
    Mutation(
        "test without a wave marker put in the first wave, not the default",
        "classify.py",
        "        return default\n",
        "        return waves[0]\n",
    ),
    Mutation(
        "wave marker with a keyword accepted",
        "classify.py",
        "    if len(marker.args) != 1 or marker.kwargs or not isinstance(marker.args[0], str):",
        "    if len(marker.args) != 1 or not isinstance(marker.args[0], str):",
    ),
    Mutation(
        "wave_group marker with a name and a keyword accepted",
        "classify.py",
        "    elif len(marker.args) == 1 and not marker.kwargs and isinstance(marker.args[0], str):\n"
        '        return "name"',
        '    elif len(marker.args) == 1 and isinstance(marker.args[0], str):\n        return "name"',
    ),
    Mutation(
        "any value of by accepted",
        "classify.py",
        ' and marker.kwargs["by"] in ("module", "class", "function")',
        "",
    ),
    # classify.py: the groups
    Mutation(
        "kind of the group dropped, so a name equal to a module is that module",
        "classify.py",
        "Group(wave, *_group(item))",
        'Group(wave, "x", _group(item)[1])',
    ),
    Mutation(
        "function key is the node id, so each parametrized case is a group",
        "classify.py",
        '            return "function", f"{item.parent.nodeid}::{item.originalname}"',
        '            return "function", item.nodeid',
    ),
    Mutation(
        "class key cut from the node id",
        "classify.py",
        '            return "class", cls.nodeid',
        '            return "class", item.nodeid.rsplit("::", 1)[0]',
    ),
    Mutation(
        "by=class takes the outermost class",
        "classify.py",
        "        cls = item.getparent(pytest.Class)",
        "        cls = next((node for node in item.listchain() if isinstance(node, pytest.Class)), None)",
    ),
    Mutation(
        "by=class makes a group of each function outside a class",
        "classify.py",
        '    return "module", item.nodeid.split("::", 1)[0]',
        '    return ("module", item.nodeid.split("::", 1)[0]) if by != "class" else ("class", item.nodeid)',
    ),
    # state.py
    Mutation(
        "only failures of the call count, not those of setup and teardown",
        "state.py",
        "        if report.failed:",
        '        if report.failed and report.when == "call":',
    ),
    Mutation(
        "blocked wave does not block the next",
        "state.py",
        "        if cause is not None:\n"
        "            return cause  # a blocked wave blocks the next one, for the same cause\n",
        "",
    ),
    Mutation(
        "continue_on_failure ignored",
        "state.py",
        " and previous not in self._continue_on_failure",
        "",
    ),
    Mutation(
        "verdict not kept",
        "state.py",
        "        while len(self._verdicts) <= index:\n",
        "        self._verdicts = []\n        while len(self._verdicts) <= index:\n",
    ),
    Mutation(
        "failed waves shared between runs",
        "state.py",
        "        self._failed: set[str] = set()",
        "        self._failed = WaveState.add_report.__dict__.setdefault('shared', set())",
    ),
]


def main(argv: list[str]) -> int:
    words = argv[1:]
    selected = [mutation for mutation in MUTATIONS if not words or any(word in mutation.name for word in words)]
    if not selected:
        print("no entry has one of these words in its name")
        return 1
    counts = {"killed": 0, "SURVIVED": 0, "STALE": 0, "BROKEN": 0}

    with tempfile.TemporaryDirectory() as tmp:
        control = _copy(Path(tmp) / "control")
        if not _is_used(control):
            print("the tests would not run against the copy of src/: PYTHONPATH does not come first here")
            return 1
        code, failed, output = _run_tests(control)
        if code != 0:
            print(f"{'FAILED':9} control (no change): the tests do not pass as they are")
            print(output[-3000:])
            return 1
        print(f"{'ok':9} control (no change): {_passed(output)} tests passed", flush=True)

        for number, mutation in enumerate(selected):
            source = _copy(Path(tmp) / str(number))
            module = source / "pytest_waves" / mutation.file
            text = module.read_text(encoding="utf-8")
            if text.count(mutation.old) != 1:
                verdict, detail = "STALE", f"the text stands {text.count(mutation.old)} times in {mutation.file}"
            else:
                module.write_text(text.replace(mutation.old, mutation.new), encoding="utf-8")
                code, failed, output = _run_tests(source)
                if code == 0:
                    verdict, detail = "SURVIVED", "all tests passed"
                elif code == 1 and failed:
                    verdict, detail = "killed", f"tests failed: {len(failed)}"
                else:
                    verdict, detail = "BROKEN", f"pytest ended with exit code {code} and no test result"
            counts[verdict] += 1
            print(f"{verdict:9} {mutation.name}: {detail}")
            if verdict == "killed":
                for nodeid in failed[:4]:
                    print(" " * 12 + nodeid)
                if len(failed) > 4:
                    print(" " * 12 + "...")
            elif verdict == "BROKEN":
                print(output[-3000:])
            sys.stdout.flush()
            shutil.rmtree(source)

    print(", ".join(f"{count} {verdict}" for verdict, count in counts.items()))
    return 0 if counts["killed"] == len(selected) else 1


def _copy(target: Path) -> Path:
    """Copy src/ to ``target``."""
    shutil.copytree(REPO / "src", target, ignore=shutil.ignore_patterns("*.egg-info", "__pycache__"))
    return target


def _environment(source: Path) -> dict[str, str]:
    """The environment in which Python takes the package from ``source``."""
    path = os.pathsep.join(filter(None, [str(source), os.environ.get("PYTHONPATH")]))
    return {**os.environ, "PYTHONPATH": path, "PYTHONDONTWRITEBYTECODE": "1"}


def _is_used(source: Path) -> bool:
    """Whether Python takes the package from ``source`` and not from where it is installed."""
    done = subprocess.run(
        [sys.executable, "-c", "import pytest_waves.plugin as module; print(module.__file__)"],
        env=_environment(source), capture_output=True, text=True,
    )
    return done.returncode == 0 and source.resolve() in Path(done.stdout.strip()).resolve().parents


def _run_tests(source: Path) -> tuple[int, list[str], str]:
    """Run the tests against the package in ``source``: pytest's exit code, the failed tests, the output."""
    command = [sys.executable, "-m", "pytest", "--no-waves", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE"]
    done = subprocess.run(
        [*command, str(REPO / "tests")], cwd=REPO, env=_environment(source), capture_output=True, text=True
    )
    failed = re.findall(r"^(?:FAILED|ERROR) (.+?)(?: - .*)?$", done.stdout, flags=re.M)
    return done.returncode, failed, done.stdout + done.stderr


def _passed(output: str) -> str:
    found = re.search(r"(\d+) passed", output)
    return found.group(1) if found else "?"


if __name__ == "__main__":
    sys.exit(main(sys.argv))
