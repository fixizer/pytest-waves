#!/usr/bin/env python3
"""Helpers for the trials of tests/mutation_part.py (section 6 of pytest-waves-architecture-plan.md).

Usage, from the root of a clone of its own that is used for nothing else
    python -B docs/design/part_trials.py narrow NUMBER ...
    python -B docs/design/part_trials.py ways NUMBER NUMBER NUMBER NUMBER NUMBER
    python -B docs/design/part_trials.py elsewhere
    python -B docs/design/part_trials.py deadlock RECORD [ARGUMENT ...]
    python -B docs/design/part_trials.py part RECORD [OPTION ...] -- [ARGUMENT ...]
    python -B docs/design/part_trials.py tempdir DIRECTORY RECORD [OPTION ...] -- [ARGUMENT ...]
    python -B docs/design/part_trials.py limits
    python -B docs/design/part_trials.py conditions DIRECTORY RECORD [OPTION ...] -- [ARGUMENT ...]
    python -B docs/design/part_trials.py inject POINT RECORD [ARGUMENT ...]
    python -B docs/design/part_trials.py blocked pipe|pty WAIT RECORD -- COMMAND ...
    python -B docs/design/part_trials.py blockmark RECORD [ARGUMENT ...]
    python -B docs/design/part_trials.py output pipe|pty|stopped
    python -B docs/design/part_trials.py standin SECONDS

Run it with ``-B``, so that Python writes no __pycache__/ into the clone.  A
run of tests/mutation_part.py that the helper makes is a trial: its record
begins with the command line of the helper that was typed (conditions, blocked
and blockmark hand it to the command of the helper that they start, through
the environment variable PART_TRIALS_SHOWN), and tests/mutation_records.py
takes every such run for a trial.  A Python that runs
this helper is a process of tests/mutation_part.py to that script, so a trial
does not start beside a part, nor a part beside a trial.

narrow changes tests/mutation_check.py of this clone into the narrowed check:
its runs of all tests run tests/test_registration.py and tests/test_failure.py,
for the entries of the given numbers only, with the workers that --workers
gives (four without it) and with the second look as the real check does, and it
sleeps once for the control and for each entry, after the first run, for the
seconds that the environment variable NARROW_SLEEP gives (none without it).
Commit the change in the clone and push it nowhere, so that the tree is clean.

ways narrows the check to five entries and adds tests of its own to
tests/test_registration.py, so that the entries go through the ways of
tests/mutation_check.py to a verdict that a kill by the usual tests does not
show.  Each of these tests fails under its own entry only, which it tells by
the directory of the copy that it runs against, since the control has to pass:
  first entry   a test fails only in a worker of an outer run: SURVIVED, with
                the line "not again"
  second entry  a test fails in every run of the two files and not when it runs
                alone: SURVIVED, with that line
  third entry   a test fails once, as by chance, and another one only in a run
                without workers, there each time: killed, with that line, which
                names the first
  fourth entry  tests/test_registration.py cannot be collected: BROKEN, with
                that line
  fifth entry   eight tests fail: killed, with the first four of them listed
The first three have to be entries that the two test files do not kill by
themselves.  elsewhere makes the workers of the runs import the package from
where it is installed: tests/conftest.py takes the copy out of the search path
that pytest-xdist gives them.  The check has to say so, to show the file that
each worker imported, and to end with exit code 1 before its control.  Commit
the changes in the clone as those of narrow.

deadlock runs a part of the narrowed check through the real code of
tests/mutation_part.py, and sends SIGTERM to this process at the moment when
the main thread writes the line of the control into RECORD and holds the lock
of the record.  The script has to write "cut off by signal 15" and the state
after the part, and end.  If it has not ended 60 seconds after the signal,
the helper says so, ends the processes below it and exits with 5, a code of
its own (3 is that of a failure of the script).

part runs tests/mutation_part.py in this process, as the command of a part
runs it, but with the command line of the helper at the start of RECORD: a
trial.  blockmark starts its part with it, and blocked a part that is given to
it so.

tempdir runs tests/mutation_part.py with DIRECTORY as its temporary directory,
given on purpose, so that files and directories can be put there and above it
without touching /tmp or /.  The state says that the directory was given by
this helper, so that the run is taken for a trial, and the directory is no
reason to refuse it.  The check that the script starts finds its own
temporary directory, as Python's tempfile module does: /tmp where it can be
used, otherwise another, such as /var/tmp.

limits gives the function of tests/mutation_part.py that marks a run samples
at each of its boundaries, and with a wall clock that is set back or forward,
and says for each whether the run is marked as it should be and how long it
reads.  The exit code is 1 when one is not as it should be.

conditions runs a part as tempdir does, with DIRECTORY/sub as its temporary
directory, and brings about one condition of the limits in each of the runs of
entries 1 to 6, so it needs a narrowing of six entries or more, and entries
that NARROW_SLEEP stretches to about 40 seconds: a tox.ini in DIRECTORY for 20
seconds, the temporary directory filled to less than 500 MB free for 20
seconds, 1023 MB of memory available for 20 seconds, one out-of-memory kill
more (which stays), nothing, and a pytest.ini in the temporary directory for 8
seconds right after a sample.  It has to run as root in a mount namespace of
its own (``unshare -m``): it mounts a tmpfs of 700 MB on DIRECTORY/sub and
binds copies of /proc/meminfo and /proc/vmstat over the real ones, keeping a
second copy of each, taken before the bind, to write them back from (the copy
of /proc/vmstat is not written back: the kill stays).  It refuses a DIRECTORY
that is a temporary directory of the system (/tmp, /var/tmp and /usr/tmp, which
Python's tempfile module tries once TMPDIR is taken out, and the one that it
answers now) or a directory below or above one of them, / among them, since it
writes DIRECTORY/tox.ini on the real file system.  It starts the part with
``python -B``, and the record names the command of the helper that was typed.
It prints what the "this run" line of each run showed.

inject runs a part of the narrowed check through the real code of
tests/mutation_part.py, as deadlock does, and brings about one fault or one
signal at POINT; everything else happens for real.  POINT is
  early         SIGTERM when the run looks for a cut line at the end of RECORD,
                which every run does before its first line
  header        SIGTERM right after the first line of the run
  stateafter    SIGTERM at the first command of the state after a normal end
  afterlast     SIGINT once the handlers are given back after the state after
                of a normal end
  betweenloop   the sampling thread cannot be started, after the command: line
                and the start of the check
  reader        the thread that reads the lines of the check fails at its third
                line
  stateafterfail  at the state after a normal end a stand-in of a process of
                the script is started below it, and the list of the processes
                fails; the stand-in sleeps for 60 seconds, and until it has
                ended no part starts
  failinside    the sampling thread fails at its second sample, and the write
                of the line that says so fails as well
  signalinfail  the sampling thread fails at its second sample, and SIGTERM
                comes when that failure begins to end the processes
  samplerfail   the sampling thread fails at its second sample
  bothfail      after the line of the control the sampling thread fails at its
                next sample, its failure waits 20 seconds once it has taken the
                run, and the main thread fails at its next line of the check
                meanwhile
  failbefore    the list of the processes of the state before fails
  failcmd       the write of the command: line fails
  cutoffwrite   SIGTERM right after the line of the control is written, and the
                write of the line "cut off by signal 15" fails, with another
                error than one of the record
  afteralone    SIGTERM right after the last line of a state alone (the --state
                form, which this point runs in place of a part)
  afterrefusal  SIGTERM right after the line of a refused start; the reason of
                the refusal is one of the helper.
Its own lines, "INJECT ...", go to the error output as the script writes its
output, never waiting.  Its watchdog blocks SIGTERM, SIGINT and SIGHUP, so that
a signal to the process goes to the main thread, as in the script.  If the
script has not ended 120 seconds after the moment, it ends the processes below
it, writes the stacks of the threads into RECORD.stacks, and exits with 5.

blocked starts COMMAND, a command line of this helper that writes RECORD (part
or inject, so that the run is a trial), with its output a pipe that nobody
reads, filled but for 400 bytes (pipe), or a terminal (pty, a pseudo-terminal)
that nobody reads, filled to the brim.  COMMAND runs in a process group of its
own, so that a signal can go to its process alone: blocked passes on to that
group SIGTERM, SIGINT and SIGHUP that it gets itself, and kills the group when
it ends before COMMAND, so that a stop of blocked reaches the part.  WAIT
seconds after the line of the control in RECORD, or 300 seconds after the
start when no such line comes, it sends SIGTERM to the process of COMMAND alone
(none: no signal).  When COMMAND has not ended 200 seconds after the signal, or
after its start without one, it kills the group.  It prints the exit code, what
ran below the process at the signal, the lines of RECORD from the line of the
control on, but samples and states, and how much of the output reached the
pipe or terminal.

blockmark, as root in a mount namespace of its own (``unshare -m``), runs a
part of the narrowed check through part, in a process group of its own as
blocked does, with NARROW_SLEEP=20 and its output a pipe that it reads until
the "this run" line of the control, then fills and stops reading; during the
first run of the second entry it sets the memory available to 1023 MB for 20
seconds in a copy of /proc/meminfo bound over the real one, and when the first
run of the fourth entry has started it reads the pipe again.  It tells the
first runs of the control and of the entries by their processes, which have -n
and the two test files, and not by the lines in RECORD, whose times are what
the trial looks at.  It prints when each first run really started and ended,
the lines of the check with their times in RECORD, and the "this run" lines:
that of the second entry has to be marked for memory, and the others not.  It
keeps the copy of /proc/meminfo in a directory beside RECORD, which it removes
at its end, and refuses, before it writes anything, a RECORD whose directory is
a temporary directory of the system or lies below or above one, / among them,
as conditions refuses its DIRECTORY.

output writes 2000 lines of 150 bytes through the function with which
tests/mutation_part.py writes its output into a pipe that nobody reads (pipe),
a terminal that nobody reads (pty), or a terminal whose output is stopped, as
by Ctrl-S (stopped), and says how long the longest write took and how much went
through: the script never waits for its output; the exit code is 1 when a write
waited, or when the descriptor that the script shares ended up not blocking.  A
terminal that nobody reads takes a write while it has any room, and a write of
more than that room waits, which select alone does not see.

standin sleeps for SECONDS: a Python that runs this helper, which the command
of a part tells as a process of itself, for trials (v) and (w).
"""
from __future__ import annotations

import faulthandler
import fcntl
import importlib.util
import json
import os
import pty
import queue
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "tests" / "mutation_check.py"
PART = ROOT / "tests" / "mutation_part.py"
NARROWED = ("tests/test_registration.py", "tests/test_failure.py")
#: The command line of the helper that was typed, which conditions, blocked and blockmark hand to the command of the
#: helper that they start, so that its record names the command that was typed.
SHOWN = "PART_TRIALS_SHOWN"


def main(argv: list[str]) -> int:
    command, arguments = (argv[1], argv[2:]) if len(argv) > 1 else ("", [])
    # The command line that the record of a run names: the one that was typed, handed down by the command of the
    # helper that started this one, or this one.
    shown = json.loads(os.environ.pop(SHOWN)) if SHOWN in os.environ else argv
    if command == "narrow" and arguments and all(argument.isdigit() for argument in arguments):
        return _narrow([int(argument) for argument in arguments])
    if command == "ways" and len(arguments) == 5 and all(argument.isdigit() for argument in arguments):
        return _ways([int(argument) for argument in arguments])
    if command == "elsewhere" and not arguments:
        return _elsewhere()
    if command == "deadlock" and arguments:
        return _deadlock(arguments, shown)
    if command == "part" and arguments:
        return _script().main([str(PART), *arguments], shown=shown)
    if command == "tempdir" and len(arguments) >= 2:
        script = _script()
        script.GIVEN_TEMPORARY = Path(arguments[0]).resolve()
        return script.main([str(PART), *arguments[1:]], shown=shown)
    if command == "limits" and not arguments:
        return _limits()
    if command == "conditions" and len(arguments) >= 2:
        return _conditions(Path(arguments[0]).resolve(), Path(arguments[1]), arguments[2:], shown)
    if command == "inject" and len(arguments) >= 2 and arguments[0] in POINTS:
        return _inject(arguments[0], Path(arguments[1]), arguments[2:], shown)
    if (command == "blocked" and len(arguments) >= 5 and arguments[0] in ("pipe", "pty") and arguments[3] == "--"
            and (arguments[1] == "none" or re.fullmatch(r"\d+(\.\d+)?", arguments[1]))):
        return _blocked(arguments[0], None if arguments[1] == "none" else float(arguments[1]), Path(arguments[2]),
                        arguments[4:], shown)
    if command == "blockmark" and arguments:
        return _blockmark(Path(arguments[0]), arguments[1:], shown)
    if command == "output" and len(arguments) == 1 and arguments[0] in ("pipe", "pty", "stopped"):
        return _output(arguments[0])
    if command == "standin" and len(arguments) == 1 and re.fullmatch(r"\d+", arguments[0]):
        time.sleep(int(arguments[0]))
        return 0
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
    anchor = "\n\n#: The workers of pytest-xdist over which a run of all tests spreads them.\n"
    tests = 'TESTS = (str(REPO / "tests"),)\n'
    run = "    return _run([*_pytest(workers), *TESTS], source)\n"
    if any(text.count(piece) != 1 for piece in (anchor, tests, run)) or "NARROWED" in text:
        print(f"{CHECK} is narrowed already, or it has changed: narrow a clone of the commit of the trials")
        return 2
    text = text.replace(
        anchor,
        "\n\n# NARROWED for the trials of tests/mutation_part.py (plan section 6): these entries and two test files.\n"
        f"MUTATIONS = [MUTATIONS[number - 1] for number in {tuple(numbers)!r}]\n"
        f"NARROWED = {NARROWED!r}\n" + anchor,
    )
    text = text.replace(tests, "TESTS = tuple(str(REPO / name) for name in NARROWED)\n")
    text = text.replace(
        run,
        "    run = _run([*_pytest(workers), *TESTS], source)\n"
        "    if workers:\n"
        '        time.sleep(float(os.environ.get("NARROW_SLEEP", "0")))  # NARROWED: once for the control and each entry\n'
        "    return run\n",
    )
    text = text.replace("import tempfile\n", "import tempfile\nimport time\n", 1)
    CHECK.write_text(text, encoding="utf-8")
    print(f"narrowed {CHECK}: entries {', '.join(map(str, numbers))}, {' and '.join(NARROWED)}")
    print('commit it in this clone, which is pushed nowhere: git commit -qam "narrowed check"')
    return 0


#: What ways adds to tests/test_registration.py: COPY at its top, and the tests at its end.  A test tells the entry by the
#: directory of the copy, which the check names "control" or by the entry's place, counted from 0.
_COPY = """
# Added by docs/design/part_trials.py ways, for a trial.
import os
import tempfile

import pytest_waves.plugin

COPY = Path(pytest_waves.plugin.__file__).parents[1].name
"""
_WAYS = {
    "tests/test_registration.py": """

def test_fails_only_in_a_worker_of_an_outer_run():
    assert not (COPY == "0" and "PYTEST_XDIST_WORKER" in os.environ)


def test_fails_only_beside_other_tests(request):
    assert not (COPY == "1" and len(request.session.items) > 1)


def test_fails_once():
    once = Path(tempfile.gettempdir()) / "failed-once"
    if COPY == "2" and not once.exists():
        once.touch()
        pytest.fail("this test fails the first time only")


def test_fails_only_without_workers():
    assert not (COPY == "2" and "PYTEST_XDIST_WORKER" not in os.environ)


if COPY == "3":
    raise RuntimeError("this module cannot be collected")


@pytest.mark.parametrize("number", range(8))
def test_fails_eight_times(number):
    assert COPY != "4"
""",
}
_ELSEWHERE = """

# Added by docs/design/part_trials.py elsewhere, for a trial: the workers of a run do not get the path of the package
# that this process has imported, which is that of the copy of src/.
import pytest_waves
import xdist.plugin

_copy = Path(pytest_waves.__file__).parents[1]
xdist.plugin._sys_path = [path for path in xdist.plugin._sys_path if Path(path) != _copy]
"""


def _ways(numbers: list[int]) -> int:
    code = _narrow(numbers)
    if code:
        return code
    for name, tests in _WAYS.items():
        file = ROOT / name
        text = file.read_text(encoding="utf-8")
        anchor = "from __future__ import annotations\n"
        if text.count(anchor) != 1 or "from pathlib import Path\n" not in text or "import pytest\n" not in text:
            print(f"{file} has changed: the tests of the trial cannot be added")
            return 2
        head, rest = text.split("\nimport pytest\n", 1)
        file.write_text(f"{head}\nimport pytest\n{_COPY}{rest}{tests}", encoding="utf-8")
        print(f"added tests to {file}")
    return 0


def _elsewhere() -> int:
    file = ROOT / "tests" / "conftest.py"
    text = file.read_text(encoding="utf-8")
    anchor = 'pytest_plugins = "pytester"\n'
    if text.count(anchor) != 1 or "part_trials.py elsewhere" in text:
        print(f"{file} has changed: the search path of the workers cannot be changed there")
        return 2
    file.write_text(text.replace(anchor, "from pathlib import Path\n\n" + anchor + _ELSEWHERE), encoding="utf-8")
    print(f"changed {file}: the workers of a run import the package from where it is installed")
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
        # It blocks the signals of a stop, as the script's main thread has no other thread to take them while it
        # blocks them itself: a signal to the process goes to the main thread.
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT, signal.SIGHUP})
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
            os._exit(5)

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


def _refused_directory(directory: Path) -> str:
    """Why conditions does not take DIRECTORY, whose tox.ini it writes on the real file system, or nothing.

    Not a temporary directory of the system, nor one below or above it: /tmp, /var/tmp and /usr/tmp, which Python's
    tempfile module tries once TMPDIR is taken out, as the command of a part takes it out, and the one that it
    answers now (the current directory, which it tries last, is not refused).
    """
    resolved = directory.resolve()
    for place in (Path("/tmp"), Path("/var/tmp"), Path("/usr/tmp"), Path(tempfile.gettempdir())):
        place = place.resolve()
        if resolved == place or resolved in place.parents or place in resolved.parents:
            return (f"{directory} is {place}, or a directory below or above it: the files of the trial would be put "
                    "there")
    return ""


def _conditions(directory: Path, record: Path, rest: list[str], shown: list[str]) -> int:
    refused = _refused_directory(directory)
    if refused:
        print(refused)
        return 2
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

    part = subprocess.Popen(
        [sys.executable, "-B", str(Path(__file__)), "tempdir", str(sub), str(record), *rest],
        env={**os.environ, SHOWN: json.dumps(shown)},  # the record names the command that was typed
    )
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

#: The moments of inject.
POINTS = ("early", "header", "stateafter", "afterlast", "betweenloop", "reader", "stateafterfail", "failinside",
          "signalinfail", "samplerfail", "bothfail", "failbefore", "failcmd", "cutoffwrite", "afteralone",
          "afterrefusal")


def _inject(point: str, record: Path, rest: list[str], argv: list[str]) -> int:
    script = _script()
    real_end_processes = script._end_processes  # taken before any point patches it
    moment: list[float] = []
    armed = {"after": False, "done": False, "puts": 0, "samples": 0}

    def say(text: str) -> None:
        script._say(f"INJECT {text}", descriptor=2)

    def fire(what: str) -> None:
        moment.append(time.monotonic())
        say(f"{what}: SIGTERM to this process now")
        os.kill(os.getpid(), signal.SIGTERM)

    def fault(what: str) -> None:
        moment.append(time.monotonic())
        say(f"{what}: it fails now")
        raise RuntimeError(f"brought about by part_trials.py inject: {what}")

    if point == "early":
        real_end = script._Writer.end_cut_line

        def end_cut_line(self):
            if not armed["done"]:
                armed["done"] = True
                fire("the run ends a cut line, before its first line")
            return real_end(self)

        script._Writer.end_cut_line = end_cut_line
    elif point in ("header", "failcmd", "bothfail"):
        real_write = script._Writer.write

        def write(self, text, **options):
            if point == "failcmd" and text.startswith("command: ") and not armed["done"]:
                armed["done"] = True
                moment.append(time.monotonic())
                say("the write of the command: line fails now")
                raise ValueError("brought about by part_trials.py inject: the write of the command: line")
            if (point == "bothfail" and armed.get("mainfail") and options.get("check") and not armed.get("mainfailed")
                    and threading.current_thread() is threading.main_thread()):
                armed["mainfailed"] = True
                fault("the main thread at its next line of the check, while the failure of the sampling thread waits")
            line = real_write(self, text, **options)
            if point == "header" and text.startswith(script.HEADER) and not armed["done"]:
                armed["done"] = True
                fire("the first line of the run is written")
            if point == "bothfail" and options.get("check") and text.startswith("ok ") and not armed["done"]:
                armed["done"] = True  # after the line of the control, the sampling thread fails at its next sample
            return line

        script._Writer.write = write
        if point == "bothfail":
            real_sample, real_take = script._sample, script._Ending._take

            def sample(temporary):
                if (armed["done"] and not armed.get("sampled")
                        and threading.current_thread() is not threading.main_thread()):
                    armed["sampled"] = True
                    fault("a sample of the sampling thread")
                return real_sample(temporary)

            def take(self):
                taken = real_take(self)
                if taken and threading.current_thread() is not threading.main_thread():
                    armed["mainfail"] = True
                    say("the failure of the sampling thread has taken the run, and waits 20 s before it goes on")
                    time.sleep(20)
                    say(f"the failure of the sampling thread goes on: the check runs (running) is {self.running}")
                return taken

            script._sample, script._Ending._take = sample, take
    elif point in ("cutoffwrite", "afteralone", "afterrefusal"):
        real_write = script._Writer.write
        last = {"cutoffwrite": "ok ", "afteralone": "state ", "afterrefusal": "start refused, "}[point]

        def write(self, text, **options):
            if point == "cutoffwrite" and text.startswith("cut off by signal "):
                say("the write of the line of the cut-off fails now")
                raise ValueError("brought about by part_trials.py inject: the write of the line of the cut-off")
            line = real_write(self, text, **options)
            if text.startswith(last) and not armed["done"]:
                armed["done"] = True
                fire({"cutoffwrite": "the line of the control is written",
                      "afteralone": "the last line of a state alone is written",
                      "afterrefusal": "the line of a refused start is written"}[point])
            return line

        script._Writer.write = write
        if point == "afterrefusal":
            script._hindrances = lambda state: ["one that part_trials.py inject brought about"]
    elif point == "failbefore":
        real_processes = script._processes

        def processes():
            if not armed["done"]:
                armed["done"] = True
                fault("the list of the processes in the state before")
            return real_processes()

        script._processes = processes
    elif point == "afterlast":
        real_state = script._Writer.state
        real_mask = signal.pthread_sigmask

        def state(self, label, *more, **options):
            result = real_state(self, label, *more, **options)
            if label == "after":
                armed["after"] = True
            return result

        def mask(how, signals):
            result = real_mask(how, signals)
            if armed["after"] and how == signal.SIG_UNBLOCK and not armed["done"]:
                armed["done"] = True
                moment.append(time.monotonic())
                say("the handlers are given back after the last line of the run: SIGINT to this process now")
                os.kill(os.getpid(), signal.SIGINT)
            return result

        script._Writer.state = state
        script.signal = types.SimpleNamespace(**{name: getattr(signal, name) for name in dir(signal)
                                                 if not name.startswith("__")})
        script.signal.pthread_sigmask = mask
    elif point in ("stateafter", "stateafterfail"):
        real_write, real_command, real_processes = script._Writer.write, script._command, script._processes

        def write(self, text, **options):
            line = real_write(self, text, **options)
            if text.startswith("exit code: "):
                armed["after"] = True
            return line

        def command(*words, **options):
            if point == "stateafter" and armed["after"] and not armed["done"]:
                armed["done"] = True
                fire(f"the first command of the state after a normal end, {' '.join(words[:4])}")
            return real_command(*words, **options)

        def processes():
            if point == "stateafterfail" and armed["after"] and not armed["done"]:
                armed["done"] = True
                standin = subprocess.Popen([sys.executable, "-B", str(Path(__file__)), "standin", "60"],
                                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL)
                say(f"{standin.pid}, a stand-in of a process of the script, runs below it")
                fault("the list of the processes in the state after a normal end")
            return real_processes()

        script._Writer.write, script._command, script._processes = write, command, processes
    elif point == "betweenloop":
        class Thread(threading.Thread):
            def start(self):
                if getattr(self, "_target", None) is not None and self._target.__name__ == "sample":
                    fault("the start of the sampling thread, after the check has started")
                return super().start()

        script.threading = types.SimpleNamespace(**{name: getattr(threading, name) for name in dir(threading)
                                                    if not name.startswith("__")})
        script.threading.Thread = Thread
    elif point == "reader":
        class Queue(queue.Queue):
            def put(self, item, *more, **options):
                if threading.current_thread() is not threading.main_thread() and isinstance(item, str):
                    armed["puts"] += 1
                    if armed["puts"] == 3 and not armed["done"]:
                        armed["done"] = True
                        fault("the thread that reads the lines of the check, at its third line")
                return super().put(item, *more, **options)

        script.queue = types.SimpleNamespace(Queue=Queue, Empty=queue.Empty)
    else:  # failinside, signalinfail, samplerfail
        real_sample, real_write, real_end = script._sample, script._Writer.write, script._end_processes

        def sample(temporary):
            if threading.current_thread() is not threading.main_thread():
                armed["samples"] += 1
                if armed["samples"] == 2 and not armed["done"]:
                    armed["done"] = True
                    fault("the second sample of the sampling thread")
            return real_sample(temporary)

        def write(self, text, **options):
            if point == "failinside" and text.startswith("tests/mutation_part.py failed"):
                say("the write of the line of the failure fails now")
                raise ValueError("brought about by part_trials.py inject: the write of the line of the failure")
            return real_write(self, text, **options)

        def end_processes():
            if point == "signalinfail" and threading.current_thread() is not threading.main_thread():
                say("the failure begins to end the processes: SIGTERM to this process now")
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(0.5)
            return real_end()

        script._sample, script._Writer.write, script._end_processes = sample, write, end_processes

    def watchdog() -> None:
        # It blocks the signals of a stop, so that a signal to the process goes to the main thread, as in the script,
        # which has no other thread where it blocks them itself (around its first and its last line).
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT, signal.SIGHUP})
        deadline = time.monotonic() + 900
        while not moment and time.monotonic() < deadline:
            time.sleep(0.2)
        time.sleep(max(0.0, (moment[0] if moment else time.monotonic()) + 120 - time.monotonic()))
        try:
            real_end_processes()
            say(f"WATCHDOG: the script had not ended 120 seconds after the moment; its processes are ended, and the "
                f"stacks of its threads are in {record}.stacks")
            with open(f"{record}.stacks", "w") as file:  # never the output, which may be blocked
                faulthandler.dump_traceback(file, all_threads=True)
        finally:
            os._exit(5)

    threading.Thread(target=watchdog, daemon=True).start()
    if point == "afteralone":
        return script.main([str(PART), str(record), "--state", "alone, for a trial"], shown=argv)
    return script.main([str(PART), str(record), "--", *rest], shown=argv)


def _family(root: int) -> list[str]:
    """What runs below the process ``root``: the check, runs of the tests, workers and others."""
    table = {}
    for directory in Path("/proc").iterdir():
        if directory.name.isdigit():
            try:
                fields = (directory / "stat").read_bytes().rsplit(b")", 1)[1].split()
                words = (directory / "cmdline").read_bytes().decode(errors="replace").replace("\0", " ")
            except (OSError, IndexError):
                continue
            table[int(directory.name)] = (int(fields[1]), fields[0].decode(), words)
    family, grew = {root}, True
    while grew:
        more = {pid for pid, (parent, *_rest) in table.items() if parent in family} - family
        family |= more
        grew = bool(more)
    return sorted(("check" if "mutation_check.py" in table[pid][2] else "run" if "-m pytest" in table[pid][2]
                   else "worker" if " -c " in table[pid][2] else "other") + (" (ended)" if table[pid][1] == "Z" else "")
                  for pid in family - {root} if pid in table)


def _blocked(how: str, wait: float | None, record: Path, command: list[str], shown: list[str]) -> int:
    if how == "pipe":
        reader, output = os.pipe()
        size = fcntl.fcntl(output, fcntl.F_GETPIPE_SZ)
        os.set_blocking(output, False)
        filled = 0
        while filled < size - 400:
            try:
                filled += os.write(output, b"x" * min(4096, size - 400 - filled))
            except BlockingIOError:
                break
        os.set_blocking(output, True)
        print(f"the output: a pipe of {size} bytes that holds {filled}, and nobody reads it", flush=True)
    else:
        reader, output = pty.openpty()
        filler = os.open(os.ttyname(output), os.O_WRONLY | os.O_NONBLOCK | os.O_NOCTTY)
        filled = 0
        try:
            while True:
                filled += os.write(filler, b"x" * 1024)
        except BlockingIOError:
            pass
        os.close(filler)
        print(f"the output: a terminal that holds {filled} bytes, to the brim, and whose other side nobody reads",
              flush=True)
    size = record.stat().st_size if record.exists() else 0
    start = time.monotonic()
    process = _grouped(command, stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                       env={**os.environ, SHOWN: json.dumps(shown)})  # its record names the command that was typed
    os.close(output)
    try:
        return _watched(process, wait, record, size, start, reader, filled)
    finally:
        _end_group(process)


def _grouped(command: list[str], **options) -> subprocess.Popen:
    """COMMAND in a process group of its own, to which SIGTERM, SIGINT and SIGHUP of this helper are passed on."""
    process = subprocess.Popen(command, process_group=0, **options)

    def passed_on(number: int, _frame: object) -> None:
        try:
            os.killpg(process.pid, number)
        except OSError:
            pass

    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, passed_on)
    return process


def _end_group(process: subprocess.Popen) -> None:
    """Kill what is left of the process group of COMMAND."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        pass
    process.wait()


def _watched(process: subprocess.Popen, wait: float | None, record: Path, size: int, start: float, reader: int,
             filled: int) -> int:
    def lines() -> list[str]:
        try:
            return record.read_bytes()[size:].decode(errors="replace").splitlines()
        except FileNotFoundError:
            return []

    signalled = None
    if wait is not None:
        while not any(re.match(r"^\S+ \| (ok|FAILED) +control ", line) for line in lines()):
            if process.poll() is not None:
                break
            if time.monotonic() > start + 300:
                print("no line of the control 300 seconds after the start", flush=True)
                wait = 0
                break
            time.sleep(0.2)
        time.sleep(wait)
        if process.poll() is None:
            print(f"below the process of the command: {_family(process.pid)}; SIGTERM to it alone", flush=True)
            process.send_signal(signal.SIGTERM)
            signalled = time.monotonic()
    try:
        code = process.wait(timeout=max(0.0, (signalled or start) + 200 - time.monotonic()))
        print(f"the command ended with exit code {code}, {time.monotonic() - (signalled or start):.1f} s after "
              f"{'the signal' if signalled else 'its start'}", flush=True)
    except subprocess.TimeoutExpired:
        _end_group(process)
        print("the command had not ended 200 seconds later: SIGKILL to its process group", flush=True)
    found = lines()
    first = next((index for index, line in enumerate(found) if re.match(r"^\S+ \| (ok|FAILED) +control ", line)), 0)
    print("the lines of the record from the line of the control on, but samples and states:")
    for line in found[first:]:
        if " sample: " not in line and not line.startswith("    ") and not line[21:].startswith("state "):
            print("    " + line[:150])
    os.set_blocking(reader, False)
    got = b""
    try:
        while True:
            chunk = os.read(reader, 65536)
            if not chunk:
                break
            got += chunk
    except OSError:
        pass
    os.close(reader)
    print(f"what reached the output after the {filled} bytes put in first: {len(got) - filled} bytes, the last of "
          f"them {got[filled:][-200:]!r}")
    return 0


def _blockmark(record: Path, rest: list[str], shown: list[str]) -> int:
    # Its copies go beside RECORD: not in a temporary directory of the system, nor below or above one, / among them,
    # as for conditions; refused before anything is written.
    refused = _refused_directory(record.resolve().parent)
    if refused:
        print(f"the record is refused: {refused}")
        return 2
    if os.readlink("/proc/self/ns/mnt") == os.readlink("/proc/1/ns/mnt"):
        print("run it in a mount namespace of its own: unshare -m python docs/design/part_trials.py blockmark ...")
        return 2
    started = time.monotonic()

    def say(text: str) -> None:
        print(f"[{time.monotonic() - started:6.1f}] {text}", flush=True)

    copies = record.parent / "proc-copies-blockmark"
    copies.mkdir(exist_ok=True)
    shutil.copyfile("/proc/meminfo", copies / "meminfo")
    real = (copies / "meminfo").read_text()
    subprocess.run(["mount", "--bind", str(copies / "meminfo"), "/proc/meminfo"], check=True)

    def put(text: str) -> None:
        with open(copies / "meminfo", "r+") as file:  # in place: the bind holds the file, not its name
            file.write(text)
            file.truncate()

    reader, output = os.pipe()
    reading = threading.Event()
    reading.set()
    got: list[bytes] = []

    def read() -> None:
        while True:
            if not reading.is_set():
                time.sleep(0.05)
                continue
            if not select.select([reader], [], [], 0.1)[0]:
                continue
            data = os.read(reader, 65536)
            if not data:
                return
            got.append(data)

    threading.Thread(target=read, daemon=True).start()
    size = record.stat().st_size if record.exists() else 0
    part = _grouped([sys.executable, "-B", str(Path(__file__)), "part", str(record), "--", *rest], cwd=ROOT,
                    stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                    env={**os.environ, "NARROW_SLEEP": "20", SHOWN: json.dumps(shown)})
    runs: dict[int, list[float | None]] = {}

    def first_run(words: bytes) -> bool:
        """Whether a process is a first run: not a second look nor a run without workers, nor the check's run for them."""
        return (b"-m\0pytest" in words and b"\0-n\0" in words and b"mutation_check_probe" not in words
                and all(name.encode() in words for name in NARROWED))

    def watch() -> None:
        while part.poll() is None:
            table = {}
            for directory in Path("/proc").iterdir():
                if directory.name.isdigit():
                    try:
                        fields = (directory / "stat").read_bytes().rsplit(b")", 1)[1].split()
                        words = (directory / "cmdline").read_bytes()
                    except (OSError, IndexError):
                        continue
                    table[int(directory.name)] = (int(fields[1]), fields[0], words)
            family, grew = {part.pid}, True
            while grew:
                more = {pid for pid, (parent, *_rest) in table.items() if parent in family} - family
                family |= more
                grew = bool(more)
            alive = {pid for pid in family if pid in table and first_run(table[pid][2]) and table[pid][1] != b"Z"}
            for pid in alive:
                runs.setdefault(pid, [time.time(), None])
            for pid, times in runs.items():
                if times[1] is None and pid not in alive:
                    times[1] = time.time()
            time.sleep(0.05)

    threading.Thread(target=watch, daemon=True).start()
    try:
        while b"this run: " not in b"".join(got):
            if part.poll() is not None:
                print(f"the part ended before the 'this run' line of its control, with exit code {part.returncode}")
                return 1
            time.sleep(0.05)
        reading.clear()
        time.sleep(0.3)
        os.set_blocking(output, False)
        filled = 0
        for piece in (4096, 1):
            try:
                while True:
                    filled += os.write(output, b"#" * piece)
            except BlockingIOError:
                pass
        os.set_blocking(output, True)
        say(f"the 'this run' line of the control was read; the pipe is full now ({filled} bytes of this helper)")

        def run(count: int) -> None:
            while len(runs) < count and part.poll() is None:
                time.sleep(0.05)

        run(3)
        time.sleep(1)
        put(re.sub(r"(?m)^MemAvailable:.*$", "MemAvailable:    1048000 kB", real))
        say("the third first run of the tests, that of the second entry, runs: MemAvailable 1048000 kB for 20 s")
        time.sleep(20)
        put(real)
        say("MemAvailable is back")
        run(5)
        time.sleep(2)
        say("the first run of the fourth entry has started: the pipe is read again")
        reading.set()
        code = part.wait()
        say(f"the part ended with exit code {code}")
    finally:
        _end_group(part)
        os.close(output)
        subprocess.run(["umount", "/proc/meminfo"])
        shutil.rmtree(copies, ignore_errors=True)
    print("when each first run of the tests really started and ended (UTC):")
    for index, (_pid, (begin, end)) in enumerate(sorted(runs.items(), key=lambda item: item[1][0])):
        print(f"    {'control' if index == 0 else f'entry {index}'}: {time.strftime('%H:%M:%S', time.gmtime(begin))} "
              f"to {time.strftime('%H:%M:%S', time.gmtime(end)) if end else '?'}")
    print("the lines of the check in the record, its samples with the memory, and its 'this run' lines:")
    for line in record.read_bytes()[size:].decode(errors="replace").splitlines():
        if line[20:23] == " | " and not line[23:].startswith("    "):
            print("    " + line[:110])
        elif " sample: " in line:
            found = re.search(r"memory available (\d+) MB", line)
            print(f"    {line[:20]} sample: memory available {found[1] if found else '?'} MB")
        elif " this run: " in line:
            marked = line.split("; DOES NOT COUNT: ", 1)[1] if "; DOES NOT COUNT: " in line else "not marked"
            print(f"    {line[:20]} this run: {line.split(' this run: ', 1)[1].split(',', 1)[0]}: {marked}")
    return 0


def _output(how: str) -> int:
    script = _script()
    if how == "pipe":
        reader, output = os.pipe()
    else:
        reader, output = pty.openpty()
        if how == "stopped":
            import termios
            termios.tcflow(output, termios.TCOOFF)
    descriptor = os.dup(output)  # the script's own descriptor of the output, as 1 is in the script
    longest, written, line = 0.0, 0, "y" * 149
    for _ in range(2000):
        started = time.monotonic()
        done = threading.Event()
        threading.Thread(target=lambda: (script._say(line, descriptor), done.set()), daemon=True).start()
        if not done.wait(10):
            print(f"{how}: a write of a line waited more than 10 seconds, after {written} bytes: the output made the "
                  "script wait", flush=True)
            os._exit(1)
        longest = max(longest, time.monotonic() - started)
        written += 150
    os.set_blocking(reader, False)
    through = 0
    try:
        while True:
            chunk = os.read(reader, 65536)
            if not chunk:
                break
            through += len(chunk)
    except OSError:
        pass
    blocking = os.get_blocking(descriptor)
    print(f"{how}: {written} bytes given in 2000 lines, {through} went through, the longest write took "
          f"{longest * 1000:.2f} ms; the shared descriptor is {'blocking' if blocking else 'NOT blocking'} afterwards")
    return 0 if blocking else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
