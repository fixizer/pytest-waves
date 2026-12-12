#!/usr/bin/env python3
"""Run one part of the mutation check and keep a record of it.

Usage
    python tests/mutation_part.py RECORD [--nice N] [--cores LIST] -- ARGUMENT ...
    python tests/mutation_part.py RECORD --state LABEL

The first form runs ``python tests/mutation_check.py ARGUMENT ...`` (``--part
K/N``, or words from the names of entries) and appends to the file RECORD

  * the state of the repository and of the machine before the part and after it
  * every line that the check prints, with the time at which it came
  * a sample of the machine every 15 seconds while the part runs
  * after the line of the control and of each entry, what the samples showed
    since the line before, which is the time of that run
  * the exit code of the check.

The lines of the check are printed as well.  All times are in UTC.

The check passes its environment on to every run of the tests, so this script
first takes out of its own environment what would change those runs: CI,
TMPDIR, TEMP, TMP and every variable whose name begins with PYTEST or PYTHON.
The record names the variables that were set, never their values or the rest
of the environment.

``--nice N`` runs the part at that niceness (a negative one needs the right
to raise the priority), and ``--cores LIST`` on those cores only, for example
``--nice -10 --cores 4-7``.  Section 6 of
docs/design/pytest-waves-architecture-plan.md gives the command of a part on
the machine of the check, and the whole procedure of a full check.

RECORD is a file of one part, on a disk that outlasts the machine: the script
refuses a path below the temporary directory.  Start the script with the time
limit of the environment and do not detach it (no setsid, no nohup), so that
whatever stops it stops every process of the part.  When the script is ended
by a signal that it can catch, it ends the processes that it started and
writes the state after the part; when it is killed, the second form writes
that state, and it is run before anything else:

    python tests/mutation_part.py RECORD --state "after the part was cut off"

What the state holds
    the commit and ``git status --porcelain --untracked-files=all``, which
    has to be empty; the Python and ``python -m pip list``; the names of the
    variables taken out; the files, in the temporary directory and above it,
    that pytest would read as its configuration, whatever they hold;
    ``df -h`` of the temporary directory; the number of out-of-memory kills;
    and what an earlier part left behind: directories of the check in the
    temporary directory, and processes of a check or of its runs.

A sample holds the 1-minute load average, the time that tasks have waited for
a processor (the total of "some" in /proc/pressure/cpu), the memory that is
available, the number of out-of-memory kills, the free space of the temporary
directory, and the files named above.

After each line of the check, the script says what the samples of that run
showed, and "DOES NOT COUNT" with the reason when one of them is outside the
limits below.  Such an entry runs again by name (plan section 6).  A failure
at the time limit of a test reads like any failed assertion, so the output of
the check alone cannot show that load or a full disk killed an entry.

The script needs Linux: it reads /proc and sets the priority and the cores
of its own process, which the check and its runs inherit.
"""
from __future__ import annotations

import os
import queue
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import NamedTuple, TextIO

REPO = Path(__file__).resolve().parents[1]
CHECK = Path(__file__).resolve().with_name("mutation_check.py")

#: Seconds between two samples.
INTERVAL = 15

#: The files that pytest's search for its root directory reads (_pytest/config/findpaths.py in pytest 9.0.0
#: and 9.2.0).  One of them in the temporary directory or above it changes what four cases of
#: tests/test_node_ids.py do, so no such file may be there, whatever it holds.
CONFIGURATION_FILES = (
    "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "pyproject.toml", "tox.ini", "setup.cfg", "setup.py"
)

#: When a line of the check does not count (plan section 6).  The limits are those of the machine of the
#: check, far from where a test would reach its time limit of 20 seconds.
MOST_LOAD = 16.0  # the 1-minute load average stays below it
LEAST_MEMORY = 1024  # MB available
LEAST_SPACE = 500  # MB free in the temporary directory
LONGEST_GAP = 60  # seconds between two samples

#: The words with which the check begins the line of its control and of an entry.
VERDICTS = ("ok", "FAILED", "killed", "SURVIVED", "STALE", "BROKEN")


class Sample(NamedTuple):
    time: float
    load: float
    #: Seconds that tasks have waited for a processor since the machine started, or None without /proc/pressure.
    stalled: float | None
    #: MB.
    memory: int
    kills: int
    #: MB.
    space: int
    files: tuple[str, ...]


def main(argv: list[str]) -> int:
    if not sys.platform.startswith("linux"):
        print("this script needs Linux: it reads /proc and sets the priority and the cores of its process")
        return 2
    try:
        record, label, nice, cores, arguments = _arguments(argv[1:])
    except ValueError as error:
        print(error)
        print(__doc__.split("\n\n")[1])
        return 2
    unset = _clean_environment()
    temporary = Path(tempfile.gettempdir())
    if record.resolve().is_relative_to(temporary.resolve()):
        print(f"the record must not be below the temporary directory ({temporary}): keep it on a disk")
        return 2
    record.parent.mkdir(parents=True, exist_ok=True)
    with open(record, "a", encoding="utf-8") as out:
        writer = _Writer(out)
        if label is not None:
            writer.state(label, unset, temporary)
            print(f"the state is in {record}")
            return 0
        try:
            if cores is not None:
                os.sched_setaffinity(0, cores)
            if nice is not None:
                os.setpriority(os.PRIO_PROCESS, 0, nice)
        except OSError as error:
            print(f"the priority or the cores cannot be set: {error}")
            return 2
        return _part(writer, arguments, unset, temporary, nice, cores)


def _arguments(arguments: list[str]) -> tuple[Path, str | None, int | None, set[int] | None, list[str]]:
    """The record, the label of a state alone, the niceness, the cores and the arguments of the check."""
    if not arguments or arguments[0].startswith("-"):
        raise ValueError("the first argument is the file of the record")
    record, rest = Path(arguments[0]), arguments[1:]
    if rest[:1] == ["--state"]:
        if len(rest) != 2:
            raise ValueError("--state takes one label, and nothing follows it")
        return record, rest[1], None, None, []
    if "--" not in rest:
        raise ValueError("the arguments of the check follow --")
    options, check = rest[: rest.index("--")], rest[rest.index("--") + 1 :]
    nice: int | None = None
    cores: set[int] | None = None
    while options:
        if len(options) < 2 or options[0] not in ("--nice", "--cores"):
            raise ValueError(f"not understood: {' '.join(options)}")
        try:
            if options[0] == "--nice":
                nice = int(options[1])
            else:
                cores = _cores(options[1])
        except ValueError:
            raise ValueError(f"--nice takes a number and --cores a list such as 4-7 or 0,2: not {options[1]!r}")
        options = options[2:]
    return record, None, nice, cores, check


def _cores(text: str) -> set[int]:
    cores: set[int] = set()
    for piece in text.split(","):
        first, _, last = piece.partition("-")
        cores.update(range(int(first), int(last or first) + 1))
    if not cores:
        raise ValueError(text)
    return cores


def _clean_environment() -> list[str]:
    """Take out of the environment what would change the runs of the tests; return the names."""
    names = sorted(
        name
        for name in os.environ
        if name in ("CI", "TMPDIR", "TEMP", "TMP") or name.startswith(("PYTEST", "PYTHON"))
    )
    for name in names:
        del os.environ[name]
    return names


class _Writer:
    """Writes the record, and the lines of the check to the output as well."""

    def __init__(self, out: TextIO) -> None:
        self._out = out
        self._lock = threading.Lock()

    def write(self, text: str, *, show: bool = False, moment: float | None = None) -> None:
        line = f"{_utc(time.time() if moment is None else moment)} {text}"
        with self._lock:
            self._out.write(line + "\n")
            self._out.flush()
            if show:
                print(line, flush=True)

    def state(
        self, label: str, unset: list[str], temporary: Path, nice: int | None = None, cores: set[int] | None = None
    ) -> None:
        """The state of the repository and of the machine; before a part, with the priority and the cores."""
        status = _output("git", "status", "--porcelain", "--untracked-files=all")
        processes = _processes()
        lines = [
            f"state {label}",
            f"commit: {_output('git', 'rev-parse', 'HEAD')}",
            "git status --porcelain --untracked-files=all: " + ("empty" if not status else "NOT EMPTY\n" + status),
            f"python: {sys.executable} {sys.version.split()[0]}",
            "python -m pip list:\n" + _output(sys.executable, "-m", "pip", "list"),
            "variables taken out of the environment: " + (", ".join(unset) or "none"),
        ]
        if nice is not None or cores is not None:
            lines.append(
                f"niceness: {'as it was' if nice is None else nice}; "
                f"cores: {'as they were' if cores is None else ','.join(map(str, sorted(cores)))}"
            )
        lines += [
            f"temporary directory: {temporary}",
            "files that pytest would read as its configuration, there and above: "
            + (", ".join(_configuration_files(temporary)) or "none"),
            f"df -h {temporary}:\n" + _output("df", "-h", str(temporary)),
            f"out-of-memory kills (oom_kill in /proc/vmstat): {_kills()}",
            "directories of a check in the temporary directory: " + (", ".join(_directories(temporary)) or "none"),
            "processes of a check or of its runs: " + ("\n" + "\n".join(processes) if processes else "none"),
        ]
        self.write("\n    ".join("\n".join(lines).splitlines()))
        clean = "empty" if not status else "NOT EMPTY"
        print(f"{_utc(time.time())} state {label}: {lines[1]}; git status {clean}", flush=True)


def _part(
    writer: _Writer, arguments: list[str], unset: list[str], temporary: Path, nice: int | None, cores: set[int] | None
) -> int:
    writer.state("before", unset, temporary, nice, cores)
    command = [sys.executable, str(CHECK), *arguments]
    writer.write("command: " + " ".join(command), show=True)
    check = subprocess.Popen(
        command, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace"
    )

    def cut_off(number: int, _frame: object) -> None:
        writer.write(f"cut off by signal {number}", show=True)
        _end_processes(check.pid)
        writer.state("after the part was cut off", unset, temporary)
        os._exit(128 + number)

    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, cut_off)

    samples: list[Sample] = [_sample(temporary)]
    done = threading.Event()

    def sample() -> None:
        following = time.monotonic() + INTERVAL
        while not done.wait(max(0.0, following - time.monotonic())):
            taken = _sample(temporary)
            samples.append(taken)
            writer.write("sample: " + _shown(taken), moment=taken.time)
            following += INTERVAL
            if following < time.monotonic():  # the machine stood still: the gap shows in the record
                following = time.monotonic() + INTERVAL

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    lines: queue.Queue[str | None] = queue.Queue()

    def read() -> None:
        assert check.stdout is not None
        for line in check.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    start = 0
    #: What the samples of the last run showed, held back for a moment: the check lists the failing tests
    #: of an entry right after its line, and they come first.
    held: str | None = None
    while True:
        try:
            line = lines.get() if held is None else lines.get(timeout=1)
        except queue.Empty:
            line = ""
        if held is not None and not (line or "").startswith(" " * 12):
            writer.write(held, show=True)
            held = None
        if line is None:
            break
        if not line:
            continue
        writer.write(line.rstrip("\n"), show=True)
        if line[:9].strip() in VERDICTS and line[9:10] == " ":
            taken = _sample(temporary)
            samples.append(taken)
            held = "this run: " + _run(samples[start:])
            start = len(samples) - 1
    code = check.wait()
    done.set()
    sampler.join()
    writer.write(f"exit code: {code}", show=True)
    writer.state("after", unset, temporary)
    return code


def _sample(temporary: Path) -> Sample:
    with open("/proc/loadavg", encoding="ascii") as file:
        load = float(file.read().split()[0])
    stalled = None
    try:
        with open("/proc/pressure/cpu", encoding="ascii") as file:
            for line in file:
                if line.startswith("some "):
                    stalled = int(line.rsplit("total=", 1)[1]) / 1e6
    except OSError:
        pass
    with open("/proc/meminfo", encoding="ascii") as file:
        memory = next(int(line.split()[1]) // 1024 for line in file if line.startswith("MemAvailable:"))
    usage = os.statvfs(temporary)
    space = usage.f_bavail * usage.f_frsize // (1024 * 1024)
    return Sample(time.time(), load, stalled, memory, _kills(), space, tuple(_configuration_files(temporary)))


def _shown(sample: Sample) -> str:
    stalled = "not known" if sample.stalled is None else f"{sample.stalled:.1f} s"
    return (
        f"load {sample.load:.2f}, waited for a processor {stalled}, memory available {sample.memory} MB, "
        f"out-of-memory kills {sample.kills}, temporary directory {sample.space} MB free, "
        f"configuration files: {', '.join(sample.files) or 'none'}"
    )


def _run(samples: list[Sample]) -> str:
    """What the samples of one run showed: the first is the last one of the run before, or the start."""
    first, last = samples[0], samples[-1]
    gap = max((later.time - earlier.time for earlier, later in zip(samples, samples[1:])), default=0.0)
    files = sorted({file for sample in samples for file in sample.files})
    kills = last.kills - first.kills
    load = max(sample.load for sample in samples)
    memory = min(sample.memory for sample in samples)
    space = min(sample.space for sample in samples)
    stalled = "not known" if first.stalled is None or last.stalled is None else f"{last.stalled - first.stalled:.1f} s"
    text = (
        f"{last.time - first.time:.0f} s, {len(samples)} samples at most {gap:.0f} s apart, load at most {load:.2f}, "
        f"waited for a processor {stalled}, memory available at least {memory} MB, out-of-memory kills {kills}, "
        f"temporary directory at least {space} MB free, configuration files: {', '.join(files) or 'none'}"
    )
    reasons = [
        reason
        for reason, holds in (
            (f"a file that pytest would read ({', '.join(files)})", bool(files)),
            (f"less than {LEAST_SPACE} MB free in the temporary directory", space < LEAST_SPACE),
            (f"less than {LEAST_MEMORY} MB of memory available", memory < LEAST_MEMORY),
            ("an out-of-memory kill", kills > 0),
            (f"a load of {MOST_LOAD:g} or more", load >= MOST_LOAD),
            (f"two samples more than {LONGEST_GAP} s apart", gap > LONGEST_GAP),
        )
        if holds
    ]
    return text + ("; DOES NOT COUNT: " + "; ".join(reasons) if reasons else "")


def _configuration_files(temporary: Path) -> list[str]:
    """The files that pytest would read as its configuration, in the temporary directory and above it."""
    return [
        str(directory / name)
        for directory in (temporary, *temporary.parents)
        for name in CONFIGURATION_FILES
        if (directory / name).is_file()
    ]


def _kills() -> int:
    with open("/proc/vmstat", encoding="ascii") as file:
        return next((int(line.split()[1]) for line in file if line.startswith("oom_kill ")), 0)


def _directories(temporary: Path) -> list[str]:
    """The directories that a check made in the temporary directory: each holds the copy for its control."""
    return sorted(str(path.parent) for path in temporary.glob("*/control") if path.is_dir())


def _processes() -> list[str]:
    """The processes of a check, and of the runs of the tests that a check started, except this script's own."""
    found = []
    for directory in Path("/proc").iterdir():
        if not directory.name.isdigit() or int(directory.name) == os.getpid():
            continue
        try:
            arguments = (directory / "cmdline").read_bytes().decode(errors="replace").split("\0")
            environment = (directory / "environ").read_bytes().split(b"\0")
        except OSError:  # it has ended, or it is another user's
            continue
        own = next((value[7:].decode(errors="replace") for value in environment if value.startswith(b"TMPDIR=")), "")
        # The check gives every run of the tests a temporary directory beside its copies.
        if any(argument.endswith(CHECK.name) for argument in arguments) or (
            own and (Path(own).parent / "control").is_dir()
        ):
            found.append(f"{directory.name} {' '.join(arguments).strip()[:160]}")
    return sorted(found, key=lambda line: int(line.split()[0]))


def _end_processes(pid: int) -> None:
    """End a process and every process below it."""
    parents: dict[int, int] = {}
    for directory in Path("/proc").iterdir():
        if directory.name.isdigit():
            try:
                parents[int(directory.name)] = int((directory / "stat").read_text().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError, ValueError):
                continue
    below, grew = {pid}, True
    while grew:
        more = {child for child, parent in parents.items() if parent in below} - below
        below |= more
        grew = bool(more)
    for number in (signal.SIGTERM, signal.SIGKILL):
        for process in below:
            try:
                os.kill(process, number)
            except OSError:
                pass
        time.sleep(2)


def _output(*command: str) -> str:
    done = subprocess.run(command, cwd=REPO, capture_output=True, text=True)
    return (done.stdout + done.stderr).strip("\n")


def _utc(moment: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
