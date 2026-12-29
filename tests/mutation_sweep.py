#!/usr/bin/env python3
"""Sweep the list of the mutation check: does a test still notice every entry?

Usage
    python -B tests/mutation_sweep.py [--jobs N] [--known FILE ...] [-- WORD ...]

tests/mutation_check.py runs all tests for every entry of its list, which takes
one computer about 46 hours for the whole list.  This script takes a few
minutes, since it runs an entry only against tests that failed under it before.
Run it before a commit that changes the code, a test or the list, after a run of
all tests on the same files that passed: it takes every test that fails for a
kill.

It is no part of a full check, and no line of it counts for one: it says of an
entry that a test notices it, not which tests do.  Section 6 of
docs/design/pytest-waves-architecture-plan.md says when each of the two runs.

Which tests are known comes from the lines of killed entries, with their failing
tests, in the records of the full checks (docs/design/mutation-records/) and in
each FILE, which is read before them: a record of tests/mutation_part.py, or the
output of tests/mutation_check.py or of this script.  So keep the output of a
sweep for the next one, and give the output of the runs by name of new entries
with it.  A test that the suite no longer has is left out, and where one with
other parameters has its name, that one is taken.  An entry for which no test is
known runs with all tests (step 3).  Without a FILE, until the records of a full
check are in the repository, so does every entry.

The steps
  1. Each entry that a test is known for runs against at most 16 of these tests,
     those without -n first, in one process and up to the first that fails, and
     that one once more alone, as in tests/mutation_check.py, since it can fail
     for what ran before it.  N entries run at the same time (8 without --jobs).
  2. Each test that failed runs once more alone, as in step 1, but against a copy
     without a change: the control of step 1.  When one fails there as well, the
     sweep ends.
  3. The entries that are left run by name through tests/mutation_check.py, with
     a control run of its own and all tests for each.

The lines of the output are those of tests/mutation_check.py.  Each comes as
soon as it is known, so those of step 1 hold only once its control has passed.
The exit code is 0 when every entry was killed, 1 when not, and 2 for a command
line that is not understood, or when a full check runs on the machine.

The commands of the runs, the copies and their environment are those of
tests/mutation_check.py, so what its introduction says of them holds here.  A
sweep does not start beside a part of a full check, whose processors it would
take, nor beside the queue of a machine, which starts the next one.  Its
directory in /tmp looks like that of a check, so that no part starts beside it
either, nor after a sweep that was killed until the directory is removed.
"""
from __future__ import annotations

import argparse
import contextlib
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutation_check as check  # noqa: E402

#: How many of the tests that are known an entry runs against at most.
MOST = 16


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Sweep the list of the mutation check.")
    parser.add_argument("--jobs", type=int, default=8, metavar="N")
    parser.add_argument("--known", type=Path, action="extend", nargs="+", default=[], metavar="FILE")
    parser.add_argument("words", nargs="*", metavar="WORD")
    told = parser.parse_args(argv[1:])
    entries = [entry for entry in check.MUTATIONS if not told.words or any(word in entry.name for word in told.words)]
    if told.jobs < 1 or not entries:
        parser.error("no entry has one of these words in its name" if told.jobs > 0 else "--jobs takes a number from 1 on")
    if missing := [str(file) for file in told.known if not file.is_file()]:
        parser.error(f"no such file: {', '.join(missing)}")
    if process := _full_check():
        print(f"a full check runs on this machine: {process}")
        return 2

    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        control = _copy(tmp, "control")
        if not check._is_used(control):
            print("the tests would not run against the copy of src/: PYTHONPATH does not come first here")
            return 1
        records = sorted((check.REPO / "docs/design/mutation-records").rglob("*.txt"))
        known = _known([*told.known, *records], _suite(control))
        noticed, rest = [], []
        with ThreadPoolExecutor(told.jobs) as pool:
            for entry, failed in zip(entries, pool.map(lambda entry: _notice(tmp, entry, known.get(entry.name, [])), entries)):
                noticed += failed
                if failed:
                    print(f"{'killed':9} {entry.name}: tests failed: {len(failed)}", *failed, sep="\n" + " " * 12, flush=True)
                else:
                    rest.append(entry.name)
        tests = sorted({*noticed})
        shares = [tests[number :: told.jobs] for number in range(min(told.jobs, len(tests)))]
        with ThreadPoolExecutor(told.jobs) as pool:
            for run in pool.map(lambda number: _unchanged(tmp, number, shares[number]), range(len(shares))):
                if run:
                    print(f"{'FAILED':9} control (no change): tests that noticed an entry do not pass as they are, so no "
                          "line above holds")
                    print(run.output[-3000:])
                    return 1
    print(f"{len(entries) - len(rest)} of {len(entries)} entries were noticed by a test that is known", flush=True)
    return check.main(["tests/mutation_check.py", *rest]) if rest else 0


def _full_check() -> str:
    """The part of a full check that runs on this machine, or the queue that starts the next one, if there is one."""
    if sys.platform != "linux":  # the only system on which tests/mutation_part.py runs, and can look
        return ""
    import mutation_part

    parts = [process for process in mutation_part._processes() if "mutation_part.py" in process]
    # As arguments of their own: the command of a shell can have the same words.
    queues = [f"{pid} {' '.join(arguments)}" for pid, (_, _, arguments, _) in mutation_part._table().items()
              if "mutation_machines.py\0--here\0queue\0" in "\0".join(arguments)]
    return next(iter(parts + queues), "")


def _copy(tmp: Path, name: str) -> Path:
    """A copy of src/ in a directory of its own, where the temporary files of its runs lie as well."""
    (tmp / name).mkdir()
    return check._copy(tmp / name / "src")


def _suite(source: Path) -> list[str]:
    """The node ids of all tests."""
    run = subprocess.run(
        [*check._pytest(0), "--collect-only", *check.TESTS], cwd=check.REPO, env=check._environment(source),
        capture_output=True, text=True,
    )
    return [line for line in run.stdout.splitlines() if line.startswith("tests/") and "::" in line]


def _known(files: Iterable[Path], suite: list[str]) -> dict[str, list[str]]:
    """For each entry, the tests of the suite that failed under it, in the order in which the files name them."""
    there, by_name = set(suite), {}
    for nodeid in suite:
        by_name.setdefault(nodeid.partition("[")[0], []).append(nodeid)
    known: dict[str, dict[str, None]] = {}
    for file in files:
        into = None
        for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
            time = re.match(r"\d{4}-\d\d-\d\dT[\d:]+Z ", line)
            if time and not line.startswith("| ", time.end()):
                continue  # a line of tests/mutation_part.py itself, such as "this run", which can stand before the tests
            text = line[time.end() + 2:] if time else line
            if found := re.fullmatch(r"killed +(.+): tests failed: \d+", text):
                into = known.setdefault(found[1], {})
            elif into is not None and text.startswith(" " * 12):
                nodeid = text.strip()
                into |= dict.fromkeys([nodeid] if nodeid in there else by_name.get(nodeid.partition("[")[0], []))
            else:
                into = None
    return {name: list(tests) for name, tests in known.items()}


@contextlib.contextmanager
def _changed(tmp: Path, entry: check.Mutation) -> Iterator[Path | None]:
    """A copy with the change of the entry, or nothing when the text to change is not there exactly once."""
    source = _copy(tmp, str(check.MUTATIONS.index(entry)))
    module = source / "pytest_waves" / entry.file
    text = module.read_text(encoding="utf-8")
    once = text.count(entry.old) == 1
    if once:
        module.write_text(text.replace(entry.old, entry.new), encoding="utf-8")
    try:
        yield source if once else None
    finally:
        shutil.rmtree(source.parent)


def _unchanged(tmp: Path, number: int, tests: list[str]) -> check.Run | None:
    """Run each of the tests alone, as the last run of _notice does, against a copy without a change: the first that fails."""
    source = _copy(tmp, f"control-{number}")
    runs = (check._run([*check._pytest(0), test], source) for test in tests)
    return next((run for run in runs if not run.passed), None)


def _notice(tmp: Path, entry: check.Mutation, tests: list[str]) -> list[str]:
    """The test that is known to notice the entry and does so again, or nothing."""
    if not tests:
        return []
    with _changed(tmp, entry) as source:
        if source is None:
            return []
        first = sorted(tests, key=lambda nodeid: "parallel" in nodeid)[:MOST]
        run = check._run([*check._pytest(0), "-x", *first], source)
        if run.tests_failed:
            run = check._run([*check._pytest(0), *run.failed], source)
        return run.failed if run.tests_failed else []


if __name__ == "__main__":
    sys.exit(main(sys.argv))
