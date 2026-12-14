#!/usr/bin/env python3
"""Helpers for the trials of tests/mutation_part.py (section 6 of pytest-waves-architecture-plan.md).

Usage, from the root of a clone of its own that is used for nothing else
    python docs/design/part_trials.py narrow NUMBER ...
    python docs/design/part_trials.py deadlock RECORD [ARGUMENT ...]
    python docs/design/part_trials.py tempdir DIRECTORY RECORD [OPTION ...] -- [ARGUMENT ...]
    python docs/design/part_trials.py limits

narrow changes tests/mutation_check.py of this clone into the narrowed check:
it runs tests/test_registration.py and tests/test_failure.py for the entries
of the given numbers only, and sleeps after each run of the tests for the
seconds that the environment variable NARROW_SLEEP gives (none without it).
Commit the change in the clone and push it nowhere, so that the tree is clean.

deadlock runs a part of the narrowed check through the real code of
tests/mutation_part.py, and sends SIGTERM to this process at the moment when
the main thread writes the line of the control into RECORD and holds the lock
of the record.  The script has to write "cut off by signal 15" and the state
after the part, and end.  If it has not ended 60 seconds after the signal,
the helper says so, ends the processes below it and exits with 3.

tempdir runs tests/mutation_part.py with DIRECTORY as the temporary directory
of the system, so that files and directories can be put there and above it
without touching /tmp or /.  The check that the script starts still uses /tmp.

limits gives the function of tests/mutation_part.py that marks a run samples
at each of its boundaries, and says for each whether the run is marked as it
should be.  The exit code is 1 when one is not.
"""
from __future__ import annotations

import importlib.util
import os
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "tests" / "mutation_check.py"
PART = ROOT / "tests" / "mutation_part.py"
NARROWED = ("tests/test_registration.py", "tests/test_failure.py")


def main(argv: list[str]) -> int:
    command, arguments = (argv[1], argv[2:]) if len(argv) > 1 else ("", [])
    if command == "narrow" and arguments and all(argument.isdigit() for argument in arguments):
        return _narrow([int(argument) for argument in arguments])
    if command == "deadlock" and arguments:
        return _deadlock(arguments)
    if command == "tempdir" and len(arguments) >= 2:
        tempfile.tempdir = str(Path(arguments[0]).resolve())
        return _script().main([str(PART), *arguments[1:]])
    if command == "limits" and not arguments:
        return _limits()
    print(__doc__.split("\n\n")[1])
    return 2


def _script():
    spec = importlib.util.spec_from_file_location("mutation_part", PART)
    module = importlib.util.module_from_spec(spec)
    sys.modules["mutation_part"] = module
    spec.loader.exec_module(module)
    return module


def _narrow(numbers: list[int]) -> int:
    spec = importlib.util.spec_from_file_location("mutation_check", CHECK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if len(set(numbers)) != len(numbers) or not all(1 <= number <= len(module.MUTATIONS) for number in numbers):
        print(f"give the numbers of distinct entries, each from 1 to {len(module.MUTATIONS)}")
        return 2
    text = CHECK.read_text(encoding="utf-8")
    anchor = "\n\ndef main(argv: list[str]) -> int:\n"
    run = '[*command, str(REPO / "tests")], cwd=REPO, env=_environment(source), capture_output=True, text=True\n    )\n'
    if text.count(anchor) != 1 or text.count(run) != 1 or "NARROWED" in text:
        print(f"{CHECK} is narrowed already, or it has changed: narrow a clone of the commit of the trials")
        return 2
    text = text.replace(
        anchor,
        "\n\n# NARROWED for the trials of tests/mutation_part.py (plan section 6): these entries and two test files.\n"
        f"MUTATIONS = [MUTATIONS[number - 1] for number in {tuple(numbers)!r}]\n"
        f"NARROWED = {NARROWED!r}\n" + anchor,
    )
    text = text.replace(
        run,
        "[*command, *(str(REPO / name) for name in NARROWED)], cwd=REPO, env=_environment(source),\n"
        "        capture_output=True, text=True,\n    )\n"
        '    time.sleep(float(os.environ.get("NARROW_SLEEP", "0")))  # NARROWED: stretches a run\n',
    )
    text = text.replace("import tempfile\n", "import tempfile\nimport time\n", 1)
    CHECK.write_text(text, encoding="utf-8")
    print(f"narrowed {CHECK}: entries {', '.join(map(str, numbers))}, {' and '.join(NARROWED)}")
    print('commit it in this clone, which is pushed nowhere: git commit -qam "narrowed check"')
    return 0


def _deadlock(arguments: list[str]) -> int:
    script = _script()
    real = script._write_all
    sent: list[float] = []

    def write_all(descriptor: int, data: bytes) -> None:
        real(descriptor, data)
        if not sent and descriptor != 1 and b" ok        control " in data:
            sent.append(time.monotonic())
            print("the main thread writes the line of the control and holds the lock: SIGTERM now", flush=True)
            os.kill(os.getpid(), signal.SIGTERM)

    script._write_all = write_all

    def watchdog() -> None:
        # 60 seconds from the signal, and at most 10 minutes for the check to reach the line of its control.
        deadline = time.monotonic() + 600
        while not sent and time.monotonic() < deadline:
            time.sleep(0.5)
        time.sleep(max(0.0, (sent[0] if sent else time.monotonic()) + 60 - time.monotonic()))
        try:
            print("WATCHDOG: the script has not ended within 60 seconds of the signal; ending the processes below it",
                  flush=True)
            script._end_processes()
        finally:
            os._exit(3)

    threading.Thread(target=watchdog, daemon=True).start()
    record, rest = arguments[0], arguments[1:]
    return script.main([str(PART), record, "--", *rest])


def _limits() -> int:
    script = _script()
    Sample = script.Sample

    def sample(moment: float, load: float = 1.0, memory: int = 4000, kills: int = 0, space: int = 3000,
               files: tuple[str, ...] = ()) -> object:
        return Sample(moment, load, 100.0 + moment / 100, memory, kills, space, files)

    base = 1_000_000.0
    cases = [
        ("a load of 15.99", [sample(base), sample(base + 10, load=15.99)], [], False),
        ("a load of 16.00", [sample(base), sample(base + 10, load=16.0)], [], True),
        ("1024 MB available", [sample(base), sample(base + 10, memory=1024)], [], False),
        ("1023 MB available", [sample(base), sample(base + 10, memory=1023)], [], True),
        ("500 MB free", [sample(base), sample(base + 10, space=500)], [], False),
        ("499 MB free", [sample(base), sample(base + 10, space=499)], [], True),
        ("no out-of-memory kill", [sample(base, kills=3), sample(base + 10, kills=3)], [], False),
        ("one out-of-memory kill", [sample(base, kills=3), sample(base + 10, kills=4)], [], True),
        ("samples 60.0 s apart", [sample(base), sample(base + 60.0)], [], False),
        ("samples 60.1 s apart", [sample(base), sample(base + 60.1)], [], True),
        ("first sample 1.0 s after the first after a gap", [sample(base + 1.0), sample(base + 10)], [base], False),
        ("first sample 0.99 s after the first after a gap", [sample(base + 0.99), sample(base + 10)], [base], True),
        ("first sample is the first after a gap", [sample(base), sample(base + 10)], [base], True),
        ("a file of the eight names", [sample(base), sample(base + 10, files=("/x/tox.ini",))], [], True),
        ("nothing", [sample(base), sample(base + 10)], [], False),
    ]
    wrong = 0
    for name, samples, resumed, marked in cases:
        text = script._run(samples, resumed)
        right = ("DOES NOT COUNT" in text) == marked
        wrong += not right
        print(f"{'right' if right else 'WRONG'}: {name}: {'marked' if 'DOES NOT COUNT' in text else 'not marked'}"
              + (": " + text.split("DOES NOT COUNT: ", 1)[1] if "DOES NOT COUNT" in text else ""))
    print(f"{len(cases) - wrong} of {len(cases)} as they should be")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
