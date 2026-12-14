#!/usr/bin/env python3
"""Run one part of the mutation check and keep a record of it.

Usage
    python tests/mutation_part.py RECORD [--nice N] [--cores LIST] [--start-anyway] -- ARGUMENT ...
    python tests/mutation_part.py RECORD --state LABEL

The first form runs ``python tests/mutation_check.py ARGUMENT ...`` (``--part
K/N``, words from the names of entries, or both) and appends to the file
RECORD, which it creates if need be:

  * the command line of this script
  * the state of the repository and of the machine before the part and after it
  * the command of the check, and every line that it prints, with the time at
    which the line came
  * a sample of the machine at the start, every 15 seconds while the part runs,
    and at the line of the control and of each entry
  * after the line of the control and of each entry, what the samples of that
    run showed
  * the exit code of the check.

The second form appends the command line and a state alone.  The lines of the
check are printed as well.  All times are in UTC.

RECORD is refused when it lies below the temporary directory of the system,
/tmp, since the script takes TMPDIR out of its environment first; nothing
else about it is checked, and a file system in memory such as /dev/shm is
accepted.  Keep it on a disk that
outlasts the machine.  The procedure of a full check (section 6 of
docs/design/pytest-waves-architecture-plan.md) gives each part a record of its
own, and each run again of a part or of entries a record of its own as well;
tests/mutation_records.py reads the records.

The check passes its environment on to every run of the tests, so this script
first takes out of its own environment what is known to change those runs: CI,
TMPDIR, TEMP, TMP, every variable whose name begins with PYTEST or PYTHON, and
FORCE_COLOR, PY_COLORS and NO_COLOR, which pytest reads for colour.  With
FORCE_COLOR set, for example, pytest colours its summary, the check finds no
failing test in it, and every entry is BROKEN.  A variable that changes the
runs and is not in this list shows in the line of the control or in a line
BROKEN.  The record names the variables that were set, never their values or
the rest of the environment.

``--nice N`` runs the part at that niceness (a negative one needs the right
to raise the priority), and ``--cores LIST`` on those cores only, for example
``--nice -10 --cores 4-7``.  Section 6 of the plan document gives the command
of a part on the machine of the check.

Before it starts the check, the script refuses to start, with exit code 2 and
the reasons in its output and in RECORD, when the state before shows a tree
that is not clean, a file that pytest would read as its configuration in the
temporary directory or above it, a directory of a check in the temporary
directory, or a process of a check, of its runs or of another run of this
script (not this one and its ancestors, such as a ``timeout`` in front of it).
``--start-anyway`` starts the part all the same: the state says so, and a part
started with it does not count for a full check.

Start the script with the time limit of the environment and do not detach it
(no setsid, no nohup): a stop has to reach the whole process group.  When the
script is ended by a signal that it catches (SIGTERM, SIGINT or SIGHUP), it
writes "cut off by signal N", sends SIGTERM to the check and to every process
below it, kills what is left after about a second, writes the state after the
part and exits with 128 + N.  The state takes about half a second, so a time
limit that kills soon after its SIGTERM may cut it off as well.  A record whose
"cut off by signal" line is not followed by that state gets it from the second
form, which is run before anything else is done, with the Python that ran the
part (a state that another Python writes differs from the state before):

    PYTHON tests/mutation_part.py RECORD --state "after the part was cut off"

The same holds after a kill of the whole group, which writes nothing.  A kill
of this script alone does not stop the part: the check goes on to the end of
the run in progress, which is up to one run (6 to 17 minutes for the full
suite at the raised priority), and then ends and removes its directory.  After
every other cut-off the check's directory, the one that holds control/, is
left in the temporary directory.  It is removed, when no process of a check is
running, before the next part starts, since the script does not start beside
it.  Once the check has ended, a signal ends the script as it would without
it.

What the state holds
    the commit and ``git status --porcelain --untracked-files=all``, which
    has to be empty; the Python and ``python -m pip list``; the names of the
    variables taken out (for a state alone, those of the list that are set
    in the environment of the command); for a part, the niceness, the cores
    and whether it was started with --start-anyway; the files in the
    temporary directory and above it that pytest would read as its
    configuration, whatever they hold; ``df -h`` of the temporary directory;
    the number of out-of-memory kills; and what an earlier part left behind:
    directories of a check in the temporary directory, and processes of a
    check, of its runs or of this script.

A sample holds the 1-minute load average, the time that tasks have waited for
a processor (the total of "some" in /proc/pressure/cpu), the memory that is
available, the number of out-of-memory kills, the free space of the temporary
directory, and the files named above.

After the line of the control and of each entry, the script says what the
samples of that run showed, from the sample at the line before (or at the
start) to the sample at that line, and "DOES NOT COUNT" with the reasons when
a sample of the run shows

  * a file that pytest would read as its configuration
  * less than 500 MB free in the temporary directory
  * less than 1024 MB of memory available
  * an out-of-memory kill
  * a 1-minute load average of 16 or more
  * two samples more than 60 seconds apart
  * a first sample taken less than a second after the first sample that
    followed such a gap: the script stood still, the lines that waited behind
    it are stamped late, and the run in progress reads shorter than it was.

Such an entry runs again by name (plan section 6).  After a line SURVIVED,
the words hold only where a file that pytest would read is among the reasons:
the other conditions can make a test fail, not pass.  A failure at the time
limit of a test reads like any failed assertion, so the output of the check
alone cannot show that load or a full disk killed an entry.  The limits do not
catch a condition shorter than the 15 seconds between two samples, such as a
file that comes and goes between them or a short burst of load; and the load
and the waiting for a processor are those of the whole machine, so busy
processes on other cores mark a part as well.

The script needs Linux: it reads /proc and sets the priority and the cores
of its own process, which the check and its runs inherit.
"""
from __future__ import annotations

import ctypes
import math
import os
import queue
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import BinaryIO, NamedTuple

REPO = Path(__file__).resolve().parents[1]
CHECK = Path(__file__).resolve().with_name("mutation_check.py")
SCRIPT = Path(__file__).resolve()

#: Seconds between two samples.
INTERVAL = 15

#: The files that pytest's search for its root directory reads (_pytest/config/findpaths.py in pytest 9.0.0
#: and 9.2.0).  One of them in the temporary directory or above it changes what four cases of
#: tests/test_node_ids.py do, so no such file may be there, whatever it holds.
CONFIGURATION_FILES = (
    "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "pyproject.toml", "tox.ini", "setup.cfg", "setup.py"
)

#: Taken out of the environment, with every variable whose name begins with one of PREFIXES: what is known to
#: change the runs of the tests.  pytest reads the last three for colour.
VARIABLES = ("CI", "TMPDIR", "TEMP", "TMP", "FORCE_COLOR", "PY_COLORS", "NO_COLOR")
PREFIXES = ("PYTEST", "PYTHON")

#: When a line of the check does not count (plan section 6).  The limits are those of the machine of the
#: check, far from where a test would reach its time limit of 20 seconds.
MOST_LOAD = 16.0  # the 1-minute load average stays below it
LEAST_MEMORY = 1024  # MB available
LEAST_SPACE = 500  # MB free in the temporary directory
LONGEST_GAP = 60  # seconds between two samples
#: A run whose first sample was taken less than this many seconds after the first sample that followed a longer
#: gap began while the script stood still.
AFTER_GAP = 1.0

#: Seconds that the handler of a signal gives the check and the processes below it to end, before it kills them.
GRACE = 1.0

#: The signals after which the script ends the part itself.
SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)

#: The option that starts a part whatever the state before shows.
ANYWAY = "--start-anyway"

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


class State(NamedTuple):
    """What a state found that decides whether a part may start."""

    status: str
    files: list[str]
    directories: list[str]
    processes: list[str]


def main(argv: list[str]) -> int:
    if not sys.platform.startswith("linux"):
        print("this script needs Linux: it reads /proc and sets the priority and the cores of its process")
        return 2
    try:
        record, label, nice, cores, anyway, arguments = _arguments(argv[1:])
    except ValueError as error:
        print(error)
        print(__doc__.split("\n\n")[1])
        return 2
    unset = _clean_environment()
    temporary = Path(tempfile.gettempdir())
    if record.resolve().is_relative_to(temporary.resolve()):
        print(f"the record must not be below the temporary directory ({temporary}): keep it on a disk")
        return 2
    if label is None:
        try:
            if cores is not None:
                os.sched_setaffinity(0, cores)
                if os.sched_getaffinity(0) != cores:
                    raise OSError(f"only cores {_listed(os.sched_getaffinity(0))} of {_listed(cores)} are there")
            if nice is not None:
                os.setpriority(os.PRIO_PROCESS, 0, nice)
        except (OSError, OverflowError, ValueError) as error:
            print(f"the priority or the cores cannot be set: {error}")
            return 2
    record.parent.mkdir(parents=True, exist_ok=True)
    sys.stdout.flush()
    # Unbuffered: every line is one write, also from the handler of a signal that comes in the middle of another.
    with open(record, "ab", buffering=0) as out:
        writer = _Writer(out)
        kind = "a part" if label is None else "a state alone"
        writer.write(f"tests/mutation_part.py, {kind}: {shlex.join([sys.executable, *argv])}")
        if label is not None:
            writer.state(label, unset, temporary)
            _say(f"the state is in {record}")
            return 0
        state = writer.state("before", unset, temporary, part=(os.getpriority(os.PRIO_PROCESS, 0), anyway))
        hindrances = _hindrances(state)
        if hindrances and not anyway:
            writer.write("start refused, exit code 2: " + "; ".join(hindrances), show=True)
            _say(f"Deal with it and start the part again, or start it with {ANYWAY} if it is no part of a full check.")
            return 2
        if hindrances:
            writer.write(f"started with {ANYWAY} although: " + "; ".join(hindrances), show=True)
        return _part(writer, arguments, unset, temporary)


def _arguments(arguments: list[str]) -> tuple[Path, str | None, int | None, set[int] | None, bool, list[str]]:
    """The record, the label of a state alone, the niceness, the cores, the option and the arguments of the check."""
    if not arguments or arguments[0].startswith("-"):
        raise ValueError("the first argument is the file of the record")
    record, rest = Path(arguments[0]), arguments[1:]
    if rest[:1] == ["--state"]:
        if len(rest) != 2:
            raise ValueError("--state takes one label, and nothing follows it")
        return record, rest[1], None, None, False, []
    if "--" not in rest:
        raise ValueError("the arguments of the check follow --")
    options, check = rest[: rest.index("--")], rest[rest.index("--") + 1 :]
    nice: int | None = None
    cores: set[int] | None = None
    anyway = False
    while options:
        option = options.pop(0)
        if option == ANYWAY:
            anyway = True
            continue
        if option not in ("--nice", "--cores") or not options:
            raise ValueError(f"not understood: {option}")
        value = options.pop(0)
        if option == "--nice":
            if re.fullmatch(r"[+-]?\d+", value) is None:
                raise ValueError(f"--nice takes a whole number, not {value!r}")
            nice = int(value)
        else:
            cores = _cores(value)
    return record, None, nice, cores, anyway, check


def _cores(text: str) -> set[int]:
    """The cores of a list such as 4-7 or 0,2: every piece is a number or a range whose end is not below its start."""
    cores: set[int] = set()
    for piece in text.split(","):
        found = re.fullmatch(r"(\d+)(?:-(\d+))?", piece)
        # A core that the machine does not have is refused after setting, but a range is first a set to build.
        if found is None or not int(found[1]) <= int(found[2] or found[1]) < 4096:
            raise ValueError(f"--cores takes a list such as 4-7 or 0,2, not {text!r}")
        cores.update(range(int(found[1]), int(found[2] or found[1]) + 1))
    return cores


def _listed(cores: set[int]) -> str:
    return ",".join(map(str, sorted(cores)))


def _clean_environment() -> list[str]:
    """Take out of the environment what is known to change the runs of the tests; return the names."""
    names = sorted(name for name in os.environ if name in VARIABLES or name.startswith(PREFIXES))
    for name in names:
        del os.environ[name]
    return names


def _say(text: str) -> None:
    """Print a line straight to the output: a signal handler may print while the main thread prints."""
    try:
        _write_all(1, (text + "\n").encode("utf-8", "replace"))
    except OSError:
        pass


def _write_all(descriptor: int, data: bytes) -> None:
    while data:
        data = data[os.write(descriptor, data) :]


class _Writer:
    """Writes the record, and the lines of the check to the output as well.

    The lock is reentrant: the handler of a signal runs in the main thread, which may hold it.
    """

    def __init__(self, out: BinaryIO) -> None:
        self._descriptor = out.fileno()
        self._lock = threading.RLock()

    def write(self, text: str, *, show: bool = False, moment: float | None = None) -> None:
        line = f"{_utc(time.time() if moment is None else moment)} {text}"
        with self._lock:
            _write_all(self._descriptor, (line + "\n").encode("utf-8", "replace"))
            if show:
                _say(line)

    def state(
        self, label: str, unset: list[str], temporary: Path, *, part: tuple[int, bool] | None = None
    ) -> State:
        """The state of the repository and of the machine; before a part, with its niceness, cores and option."""
        status = _output("git", "status", "--porcelain", "--untracked-files=all")
        processes = _processes()
        files = _configuration_files(temporary)
        directories = _directories(temporary)
        lines = [
            f"state {label}",
            f"commit: {_output('git', 'rev-parse', 'HEAD')}",
            "git status --porcelain --untracked-files=all: " + ("empty" if not status else "NOT EMPTY\n" + status),
            f"python: {sys.executable} {sys.version.split()[0]}",
            "python -m pip list:\n" + _output(sys.executable, "-m", "pip", "list"),
            (
                "variables taken out of the environment: "
                if part is not None
                else "variables of the list that are set in the environment of this command: "
            )
            + (", ".join(unset) or "none"),
        ]
        if part is not None:
            niceness, anyway = part
            lines += [
                f"niceness: {niceness}; cores: {_listed(os.sched_getaffinity(0))}",
                f"started with {ANYWAY}: "
                + ("yes: the lines of this part do not count for a full check" if anyway else "no"),
            ]
        lines += [
            f"temporary directory: {temporary}",
            "files that pytest would read as its configuration, there and above: " + (", ".join(files) or "none"),
            f"df -h {temporary}:\n" + _output("df", "-h", str(temporary)),
            f"out-of-memory kills (oom_kill in /proc/vmstat): {_kills()}",
            "directories of a check in the temporary directory: " + (", ".join(directories) or "none"),
            "processes of a check, of its runs or of tests/mutation_part.py: "
            + ("\n" + "\n".join(processes) if processes else "none"),
        ]
        self.write("\n    ".join("\n".join(lines).splitlines()))
        _say(f"{_utc(time.time())} state {label}: {lines[1]}; git status {'empty' if not status else 'NOT EMPTY'}")
        return State(status, files, directories, processes)


def _hindrances(state: State) -> list[str]:
    """Why a part may not start in this state."""
    return [
        reason
        for reason, holds in (
            ("the tree is not clean", bool(state.status)),
            ("a file that pytest would read as its configuration: " + ", ".join(state.files), bool(state.files)),
            ("a directory of a check: " + ", ".join(state.directories), bool(state.directories)),
            (
                "a process of a check, of its runs or of tests/mutation_part.py: "
                + ", ".join(line.split()[0] for line in state.processes),
                bool(state.processes),
            ),
        )
        if holds
    ]


class _Samples:
    """The samples of a part, in the order of their times, and the moments at which the script stood still."""

    def __init__(self, writer: _Writer, temporary: Path) -> None:
        self.taken: list[Sample] = []
        #: The times of the first samples that followed a gap of more than LONGEST_GAP seconds.
        self.resumed: list[float] = []
        self._writer = writer
        self._temporary = temporary
        self._lock = threading.Lock()

    def take(self) -> int:
        """Take a sample, write it and return its index."""
        with self._lock:
            sample = _sample(self._temporary)
            if self.taken and sample.time - self.taken[-1].time > LONGEST_GAP:
                self.resumed.append(sample.time)
            self.taken.append(sample)
            self._writer.write("sample: " + _shown(sample), moment=sample.time)
            return len(self.taken) - 1

    def run(self, first: int, last: int) -> str:
        """What the samples from ``first`` to ``last`` showed."""
        with self._lock:
            return _run(self.taken[first : last + 1], list(self.resumed))


def _part(writer: _Writer, arguments: list[str], unset: list[str], temporary: Path) -> int:
    command = [sys.executable, str(CHECK), *arguments]
    ending: list[int] = []
    #: What the samples of the last run showed, held back for a moment: the check lists the failing tests
    #: of an entry right after its line, and they come first.  The handler of a signal writes it as well.
    pending: list[str] = []

    def cut_off(number: int, _frame: object) -> None:
        # A stop often signals the process group after the process (GNU timeout does): the handler runs once, and a
        # second signal that comes while it runs is passed over.
        if ending:
            return
        ending.append(number)
        if pending:  # what the samples of the last run showed, held back for its failing tests
            writer.write(pending.pop(), show=True)
        writer.write(f"cut off by signal {number}", show=True)
        _end_processes()
        writer.state("after the part was cut off", unset, temporary)
        os._exit(128 + number)

    previous = {number: signal.signal(number, cut_off) for number in SIGNALS}
    # A process of the part whose parent ends, as a run of the tests when the check ends, then stays below this one.
    _subreaper()
    writer.write("command: " + shlex.join(command), show=True)
    samples = _Samples(writer, temporary)
    start = samples.take()
    check = subprocess.Popen(
        command, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace"
    )
    done = threading.Event()

    def sample() -> None:
        following = time.monotonic() + INTERVAL
        while not done.wait(max(0.0, following - time.monotonic())):
            samples.take()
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
    while True:
        try:
            line = lines.get() if not pending else lines.get(timeout=1)
        except queue.Empty:
            line = ""
        if pending and not (line or "").startswith(" " * 12):
            writer.write(pending.pop(), show=True)
        if line is None:
            break
        if not line:
            continue
        writer.write(line.rstrip("\n"), show=True)
        if line[:9].strip() in VERDICTS and line[9:10] == " ":
            end = samples.take()
            pending.append("this run: " + samples.run(start, end))
            start = end
    code = check.wait()
    for number, handler in previous.items():
        signal.signal(number, handler)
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


def _run(samples: list[Sample], resumed: list[float]) -> str:
    """What the samples of one run showed: the first is the one at the line before, or at the start."""
    first, last = samples[0], samples[-1]
    gap = max((later.time - earlier.time for earlier, later in zip(samples, samples[1:])), default=0.0)
    files = sorted({file for sample in samples for file in sample.files})
    kills = last.kills - first.kills
    load = max(sample.load for sample in samples)
    memory = min(sample.memory for sample in samples)
    space = min(sample.space for sample in samples)
    stalled = "not known" if first.stalled is None or last.stalled is None else f"{last.stalled - first.stalled:.1f} s"
    text = (
        f"{last.time - first.time:.0f} s, {len(samples)} samples at most {math.ceil(gap * 10) / 10:.1f} s apart, "
        f"load at most {load:.2f}, "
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
            (
                f"its first sample came less than {AFTER_GAP:g} s after the first sample that followed a gap of more "
                f"than {LONGEST_GAP} s: the script stood still",
                any(0 <= first.time - moment < AFTER_GAP for moment in resumed),
            ),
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


def _table() -> dict[int, tuple[int, str, list[str], str]]:
    """Every process that can be read: its parent, its state, its arguments and the TMPDIR of its environment."""
    found = {}
    for directory in Path("/proc").iterdir():
        if not directory.name.isdigit():
            continue
        try:
            fields = (directory / "stat").read_text().rsplit(")", 1)[1].split()
            arguments = (directory / "cmdline").read_bytes().decode(errors="replace").split("\0")
            environment = (directory / "environ").read_bytes().split(b"\0")
        except (OSError, IndexError):  # it has ended, or it is another user's
            continue
        own = next((value[7:].decode(errors="replace") for value in environment if value.startswith(b"TMPDIR=")), "")
        found[int(directory.name)] = (int(fields[1]), fields[0], arguments, own)
    return found


def _processes() -> list[str]:
    """The processes of a check, of the runs of the tests that a check started, and of this script.

    Not this process and its ancestors: a ``timeout``, ``nice`` or ``taskset`` in front of the script has its name
    among their arguments.
    """
    table = _table()
    ancestors, parent = {os.getpid()}, os.getppid()
    while parent > 1 and parent not in ancestors:
        ancestors.add(parent)
        parent = table[parent][0] if parent in table else 0
    names = {CHECK.name, SCRIPT.name}
    found = []
    for pid, (_parent, state, arguments, own) in sorted(table.items()):
        # The check gives every run of the tests a temporary directory beside its copies.
        if pid not in ancestors and state != "Z" and (
            any(Path(argument).name in names for argument in arguments if argument)
            or (own and (Path(own).parent / "control").is_dir())
        ):
            found.append(f"{pid} {' '.join(arguments).strip()[:160]}")
    return found


def _subreaper() -> None:
    """Make this process the one that orphans below it are given to (PR_SET_CHILD_SUBREAPER of prctl)."""
    try:
        ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0)
    except (OSError, AttributeError):  # without it, a run whose check has ended is told by its temporary directory
        pass


def _family(root: int, known: set[int]) -> set[int]:
    """The processes below ``root``, the known ones that are still there, and the other processes of their runs.

    Orphans of the part stay below this process, which is their subreaper.  A process of a run of the tests is also
    told by the temporary directory that the check gave the run, which lies beside the check's control/.
    """
    table = _table()
    family = {root} | (known & table.keys())
    grew = True
    while grew:
        more = {pid for pid, (parent, *_rest) in table.items() if parent in family} - family
        family |= more
        grew = bool(more)
    family.discard(root)
    runs = {table[pid][3] for pid in family if pid in table and table[pid][3]}
    runs = {own for own in runs if (Path(own).parent / "control").is_dir()}
    return family | {pid for pid, (*_rest, own) in table.items() if own in runs and pid != root}


def _running(pid: int) -> bool:
    """Whether the process is there and has not ended: one that has ended stays in the table until it is collected."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def _send(pids: set[int], number: int) -> None:
    for pid in pids:
        try:
            os.kill(pid, number)
        except OSError:
            pass


def _end_processes() -> None:
    """End every process below this one, and the processes of the check's runs: SIGTERM, then SIGKILL.

    The signal is sent here as well, since it may have reached this process alone.  The family is looked for again
    while it ends, since the check may start a run at that moment.  The check is not collected: it stays in the table
    until this process exits, which _running and _processes pass over, and so do the orphans given to this process.
    """
    signalled: set[int] = set()
    left: set[int] = set()
    for number in (signal.SIGTERM, signal.SIGKILL):
        deadline = time.monotonic() + GRACE
        while True:
            family = _family(os.getpid(), signalled)
            left = {pid for pid in family if _running(pid)}
            _send(left - signalled if number == signal.SIGTERM else left, number)
            signalled |= left
            if not left or time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        if not left:
            return


def _output(*command: str) -> str:
    done = subprocess.run(command, cwd=REPO, capture_output=True, text=True)
    return (done.stdout + done.stderr).strip("\n")


def _utc(moment: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
