#!/usr/bin/env python3
"""Helpers for the trials of tests/mutation_part.py (section 6 of pytest-waves-architecture-plan.md).

Usage, from the root of a clone of its own that is used for nothing else
    python docs/design/part_trials.py narrow NUMBER ...
    python docs/design/part_trials.py deadlock RECORD [ARGUMENT ...]
    python docs/design/part_trials.py tempdir DIRECTORY RECORD [OPTION ...] -- [ARGUMENT ...]
    python docs/design/part_trials.py limits
    python docs/design/part_trials.py conditions DIRECTORY RECORD [OPTION ...] -- [ARGUMENT ...]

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

tempdir runs tests/mutation_part.py with DIRECTORY as its temporary directory,
given on purpose, so that files and directories can be put there and above it
without touching /tmp or /.  The state says that the directory was given by
this helper, so that the run is taken for a trial, and the directory is no
reason to refuse it.  The check that the script starts still uses /tmp.

limits gives the function of tests/mutation_part.py that marks a run samples
at each of its boundaries, and with a wall clock that is set back or forward,
and says for each whether the run is marked as it should be and how long it
reads.  The exit code is 1 when one is not as it should be.

conditions runs a part as tempdir does, with DIRECTORY/sub as its temporary
directory, and brings about one condition of the limits in each of the runs
of entries 1 to 6, so it needs a narrowing of six entries or more and runs that
NARROW_SLEEP stretches to about 40 seconds: a tox.ini in DIRECTORY for 20
seconds, the temporary directory filled to less than 500 MB free for 20
seconds, 1023 MB of memory available for 20 seconds, one out-of-memory kill
more (which stays), nothing, and a pytest.ini in the temporary directory for 8
seconds right after a sample.  It has to run as root in a mount namespace of
its own (``unshare -m``): it mounts a tmpfs of 700 MB on DIRECTORY/sub and binds
copies of /proc/meminfo and /proc/vmstat over the real ones, keeping a second
copy of each, taken before the bind, to write them back from.  It prints what
the "this run" line of each run showed.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import signal
import subprocess
import sys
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
        return _deadlock(arguments, argv)
    if command == "tempdir" and len(arguments) >= 2:
        script = _script()
        script.GIVEN_TEMPORARY = Path(arguments[0]).resolve()
        return script.main([str(PART), *arguments[1:]], shown=argv)
    if command == "limits" and not arguments:
        return _limits()
    if command == "conditions" and len(arguments) >= 2:
        return _conditions(Path(arguments[0]).resolve(), Path(arguments[1]), arguments[2:])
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


def _deadlock(arguments: list[str], argv: list[str]) -> int:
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
    return script.main([str(PART), record, "--", *rest], shown=argv)


def _limits() -> int:
    script = _script()
    Sample = script.Sample

    def sample(moment: float, load: float = 1.0, memory: int = 4000, kills: int = 0, space: int = 3000,
               files: tuple[str, ...] = (), wall: float | None = None) -> object:
        """A sample at ``moment`` of CLOCK_BOOTTIME, and of the wall clock unless ``wall`` says otherwise."""
        return Sample(
            moment if wall is None else wall, moment, load, 100.0 + moment / 100, memory, kills, space, files
        )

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
        ("the wall clock set back 85 s in a run of 10 s", [sample(base), sample(base + 10, wall=base - 75)], [], False),
        ("the wall clock set forward 120 s in a run of 10 s",
         [sample(base), sample(base + 10, wall=base + 130)], [], False),
        ("a suspend of 70 s, which CLOCK_BOOTTIME counts", [sample(base), sample(base + 70)], [], True),
    ]
    wrong = 0
    for name, samples, resumed, marked in cases:
        text = script._run(samples, resumed)
        seconds = int(text.split(" s,", 1)[0])
        right = ("DOES NOT COUNT" in text) == marked and seconds == round(samples[-1].clock - samples[0].clock)
        wrong += not right
        print(f"{'right' if right else 'WRONG'}: {name}: {seconds} s, "
              + ("marked: " + text.split("DOES NOT COUNT: ", 1)[1] if "DOES NOT COUNT" in text else "not marked"))
    print(f"{len(cases) - wrong} of {len(cases)} as they should be")
    return 1 if wrong else 0


def _conditions(directory: Path, record: Path, rest: list[str]) -> int:
    if os.readlink("/proc/self/ns/mnt") == os.readlink("/proc/1/ns/mnt"):
        print("run it in a mount namespace of its own: unshare -m python docs/design/part_trials.py conditions ...")
        return 2
    sub, copies = directory / "sub", directory / "proc-copies"
    sub.mkdir(parents=True, exist_ok=True)
    copies.mkdir(exist_ok=True)
    subprocess.run(["mount", "-t", "tmpfs", "-o", "size=700m", "tmpfs", str(sub)], check=True)
    for name in ("meminfo", "vmstat"):
        shutil.copyfile(f"/proc/{name}", copies / name)
        shutil.copyfile(f"/proc/{name}", copies / f"{name}.real")  # taken before the bind, which hides the real one
        subprocess.run(["mount", "--bind", str(copies / name), f"/proc/{name}"], check=True)
    meminfo = (copies / "meminfo.real").read_text()
    vmstat = (copies / "vmstat.real").read_text()

    def put(name: str, text: str) -> None:
        with open(copies / name, "w") as file:  # in place: the bind holds the file, not its name
            file.write(text)

    def say(text: str) -> None:
        print(f"[{time.strftime('%H:%M:%S', time.gmtime())}] {text}", flush=True)

    def lines() -> list[str]:
        try:
            return record.read_text(errors="replace").splitlines()
        except FileNotFoundError:
            return []

    def after(count: int, wait: float) -> None:
        """Wait for the count-th line of the control or of an entry, then ``wait`` seconds."""
        while sum(re.match(r"^\S+ \| (ok|FAILED|killed|SURVIVED|STALE|BROKEN) ", line) is not None
                  for line in lines()) < count:
            if part.poll() is not None:
                raise SystemExit(f"the part ended before its line {count}")
            time.sleep(0.2)
        time.sleep(wait)

    part = subprocess.Popen([sys.executable, str(Path(__file__)), "tempdir", str(sub), str(record), *rest])
    after(1, 5)
    (directory / "tox.ini").write_text("[tox]\n")
    say(f"run 1: {directory / 'tox.ini'}, above the temporary directory, for 20 s")
    time.sleep(20)
    (directory / "tox.ini").unlink()
    after(2, 5)
    free = shutil.disk_usage(sub).free // (1024 * 1024)
    with open(sub / "fill", "wb") as file:
        for _ in range(max(0, free - 440)):
            file.write(b"\0" * (1024 * 1024))
    say(f"run 2: {shutil.disk_usage(sub).free // (1024 * 1024)} MB free in the temporary directory for 20 s")
    time.sleep(20)
    (sub / "fill").unlink()
    after(3, 5)
    put("meminfo", re.sub(r"(?m)^MemAvailable:.*$", "MemAvailable:    1048000 kB", meminfo))
    say("run 3: MemAvailable 1048000 kB (1023 MB) for 20 s")
    time.sleep(20)
    put("meminfo", meminfo)
    after(4, 5)
    put("vmstat", re.sub(r"(?m)^oom_kill (\d+)$", lambda found: f"oom_kill {int(found[1]) + 1}", vmstat))
    say("run 4: one out-of-memory kill more, which stays")
    after(5, 0)
    say("run 5: nothing new")
    after(6, 0)

    def samples_after_line_6() -> int:
        found = lines()
        at = [index for index, line in enumerate(found)
              if re.match(r"^\S+ \| (ok|FAILED|killed|SURVIVED|STALE|BROKEN) ", line)][5]
        return sum(" sample: " in line for line in found[at + 1 :])

    # The first sample after the line is the one that the line itself takes; the second is one of the samples
    # taken every 15 seconds, after which the file comes and goes before the next.
    while samples_after_line_6() < 2 and part.poll() is None:
        time.sleep(0.05)
    (sub / "pytest.ini").write_text("[pytest]\n")
    say("run 6: a pytest.ini in the temporary directory right after a sample, for 8 s")
    time.sleep(8)
    (sub / "pytest.ini").unlink()
    code = part.wait()
    say(f"the part ended with exit code {code}")
    for line in lines():
        if " this run: " in line:
            reasons = line.split("; DOES NOT COUNT: ", 1)[1] if "; DOES NOT COUNT: " in line else "not marked"
            print(f"    {line[:21]}{line.split(' this run: ', 1)[1].split(',', 1)[0]}: {reasons}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
