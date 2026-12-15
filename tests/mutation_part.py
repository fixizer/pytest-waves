#!/usr/bin/env python3
"""Run one part of the mutation check and keep a record of it.

Usage
    python tests/mutation_part.py RECORD [--nice N] [--cores LIST] [--start-anyway] -- ARGUMENT ...
    python tests/mutation_part.py RECORD --state LABEL
    Exit codes: 0 and 1 are the check's (every entry that ran was killed, or
    not); 2 a start that is refused, a command line that is not understood, a
    RECORD that is refused or that another run of this script is writing; 3 a
    failure of this script itself, as a record that cannot be written; 4 a
    check that ended otherwise, by a signal or with another exit code than 0
    or 1; 128 + N after signal N.

The first form runs ``python tests/mutation_check.py ARGUMENT ...`` (``--part
K/N``, words from the names of entries, or both) and appends to the file
RECORD, which it creates if need be:

  * the command line of this script, with the form of the record (3)
  * the state of the repository and of the machine before the part and after it
  * the command of the check, and every line that the check prints, with the
    time at which the line came and the mark "| " in front of it, which no
    line of this script has
  * a sample of the machine at the start, every 15 seconds while the part runs,
    and at the line of the control and of each entry
  * after the line of the control and of each entry, what the samples of that
    run showed
  * the exit code of the check.

The second form appends the command line and a state alone.  The lines of the
check are printed as well.  All times are written in UTC, from the wall clock.
tests/mutation_records.py reads the records of this form only.

RECORD is refused before anything starts when it lies below /tmp or below the
temporary directory that the script found, when it is not a regular file and
cannot become one (a directory, /dev/null, a path below a file), and when
another run of this script, of either form, is writing it: that run holds a
lock on the open record, which goes with it however it ends, so after a kill
of the first run alone the second form can write.  Nothing else about RECORD is
checked, and a file system in memory such as /dev/shm is accepted.  Keep it on
a disk that outlasts the machine.  A run that finds the last line of RECORD
without its end, as a record that filled leaves it, first writes at the end of
that line the mark " <<the line was cut here>>" and ends it, and so does a run
before it writes again after a write of its own that failed; a mark that is cut
itself leaves the line still without its end, and the next write marks it
again.
The procedure of a full check (section 6 of
docs/design/pytest-waves-architecture-plan.md) gives each part a record of its
own, and each run again of a part or of entries a record of its own as well.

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

The temporary directory of the system is /tmp: the script takes TMPDIR out
first, and a part does not start when Python's tempfile module answers another
directory, as it does when /tmp is full or cannot be written.  The check finds
its own temporary directory a moment later, in the same way; that the two agree
is not checked.  docs/design/part_trials.py gives the script another directory
on purpose, for a trial: the state says so, and the directory is then no reason
to refuse.  The second form writes its state whatever directory it finds, and
says when that is not /tmp: it did not look where the check works.

Before it starts the check, the script refuses to start, with exit code 2 and
the reasons in its output and in RECORD, when the state before shows

  * a tree that is not clean: ``git status`` is not empty, or a file is hidden
    from it, being tracked and marked assume-unchanged or skip-worktree, or
    untracked and ignored other than by a .gitignore file (by .git/info/exclude
    or by the excludes file of git's configuration)
  * a file that pytest would read as its configuration in the temporary
    directory or above it
  * a directory of a check in the temporary directory
  * a process of a check, of its runs or of another run of this script
  * a temporary directory of the system that is not /tmp
  * a command of the state that could not be read.

A process of a check or of this script is told by what it runs: a Python (a
program whose name is python, with a version or without) whose script, its
first argument that is no option, is a file named mutation_check.py or
mutation_part.py.  The processes of the runs of a check are told by their
TMPDIR, which lies beside the check's control/.  A reader, an editor, a search,
a pathspec or a shell that has the name in its arguments is none.  Not told
are a Python that runs ``-m mutation_part`` or ``-c``, and
docs/design/part_trials.py, which runs the code of this script for a trial: no
trial runs beside a part or beside another trial.  This script
and its ancestors are passed over.  ``nice`` and ``taskset`` run the command in
their own process, so a run started through them shows as the one process of
the Python; ``timeout`` stays in front of it as a process of its own, which is
not listed.  ``--start-anyway`` starts the part all the same: the state says
so, and a part started with it does not count for a full check.

Start the script with the time limit of the environment and do not detach it
(no setsid, no nohup): a stop has to reach the whole process group.  When the
script is ended by a signal that it catches (SIGTERM, SIGINT or SIGHUP), it
writes to RECORD only, never to its output, which could be blocked: first what
the samples of the last run showed, if that line was still held back for the
failing tests of its entry, and "cut off by signal N"; then it sends SIGTERM to
the check and to every process of the part, the orphans of the part included,
whose subreaper it is, kills what is left after about a second, writes the
state after the part and exits with 128 + N.  The commands of a state run in a
process group of their own, so that a second signal to the group of the script
does not end them.  The state takes about half a second, so a time limit that
kills soon after its SIGTERM may cut it off as well.  A record whose
"cut off by signal" line is not followed by that state gets it from the second
form, which is run before anything else is done, with the Python that ran the
part (a state that another Python writes differs from the state before):

    PYTHON tests/mutation_part.py RECORD --state "after the part was cut off"

The same holds after a kill of the whole group, which writes nothing.  A kill
of this script alone does not stop the part: the check goes on to the end of
the run in progress, which is up to one run (6 to 17 minutes for the full
suite at the raised priority), and then ends and removes its directory.  After
every other cut-off the check's directory, the one that holds control/, is
left in the temporary directory, unless the check had ended already, after its
last entry.  It is removed, when no process of a check is running, before the
next part starts, since the script does not start beside it.  When a signal
comes right after the line of an entry, its failing tests that still wait to be
read are lost: the line then has none listed, and tests/mutation_records.py
does not count it.  Once the check has ended, and at the start, before the
script holds RECORD, a signal ends the script as it ends any Python: SIGINT,
SIGTERM and SIGHUP by the signal, without a line in RECORD.

When RECORD cannot be written any more, in the main thread or in the one that
samples, the script ends the processes of the part as the handler does, says in
its output what failed, without a traceback, and exits with 3, as for any other
failure of the script itself.  When the check ends by a signal or with another
exit code than 0 or 1 (2 when Python cannot open it), the record has its exit
code and says so, and the script exits with 4.

What the state holds
    the commit; ``git status --porcelain --untracked-files=all``, which has to
    be empty, and the files hidden from it; the Python and ``python -m pip
    list``; the names of the variables taken out (for a state alone, those of
    the list that are set in the environment of the command); in the state
    before a part, the niceness, the cores and whether it was started with
    --start-anyway; the temporary directory; the files in it and above it that
    pytest would read as its configuration, whatever they hold; ``df -h`` of
    the temporary directory; the number of out-of-memory kills; and what an
    earlier part left behind: directories of a check in the temporary
    directory, and processes of a check, of its runs or of this script.  A
    command of the state that cannot be started, ends with another exit code
    than 0 or is ended by a signal is named, with how it ended, where its
    answer would stand ("not read: ..."): a state never says what it has not
    read.  A clean tree is what git says of it; the clone made for a full
    check has no file marked assume-unchanged or skip-worktree and nothing in
    its .git/info/exclude, and the state looks for both.

A sample holds the 1-minute load average, the time that tasks have waited for
a processor (the total of "some" in /proc/pressure/cpu), the memory that is
available, the number of out-of-memory kills, the free space of the temporary
directory, and the files named above.  The gaps between samples and the
seconds of a run are measured with CLOCK_BOOTTIME, a clock that only goes
forward and also counts the time for which the machine was suspended.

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
import fcntl
import math
import os
import queue
import re
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[1]
CHECK = Path(__file__).resolve().with_name("mutation_check.py")
SCRIPT = Path(__file__).resolve()

#: The form of the record that this script writes, in its first line; tests/mutation_records.py reads this form.
FORM = 3
HEADER = f"tests/mutation_part.py, form {FORM}, "
#: The mark in front of every line of the check in the record.
MARK = "| "
#: The mark at the end of a line that a run found without its end.
CUT = " <<the line was cut here>>"
#: Where the answer of a command of the state would stand when it could not be read.
UNREAD = "not read: "

#: The temporary directory of the system for a part.
TEMPORARY = Path("/tmp")
#: The temporary directory that docs/design/part_trials.py gives this script on purpose, for a trial.
GIVEN_TEMPORARY: Path | None = None
GIVEN = " (given by docs/design/part_trials.py tempdir)"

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

#: The reasons why a run does not count, in the order of the "this run" line; the first takes the files.
FILE_REASON = "a file that pytest would read ({})"
REASONS = (
    f"less than {LEAST_SPACE} MB free in the temporary directory",
    f"less than {LEAST_MEMORY} MB of memory available",
    "an out-of-memory kill",
    f"a load of {MOST_LOAD:g} or more",
    f"two samples more than {LONGEST_GAP} s apart",
    f"its first sample came less than {AFTER_GAP:g} s after the first sample that followed a gap of more than "
    f"{LONGEST_GAP} s: the script stood still",
)

#: Seconds that the handler of a signal gives the check and the processes below it to end, before it kills them.
GRACE = 1.0

#: The signals after which the script ends the part itself.
SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)

#: The option that starts a part whatever the state before shows.
ANYWAY = "--start-anyway"

#: The words with which the check begins the line of its control and of an entry.
VERDICTS = ("ok", "FAILED", "killed", "SURVIVED", "STALE", "BROKEN")

#: The exit codes of the script that are its own (0 and 1 are the check's, 128 + N after signal N).
REFUSED = 2
FAILED = 3
OTHERWISE = 4

#: The keys of a state, in the order in which they are written.
COMMIT = "commit:"
STATUS = "git status --porcelain --untracked-files=all:"
HIDDEN = "hidden from git status (assume-unchanged, skip-worktree, ignored other than by a .gitignore file):"
PYTHON = "python:"
PIP = "python -m pip list:"
TAKEN_OUT = "variables taken out of the environment:"
SET_HERE = "variables of the list that are set in the environment of this command:"
NICENESS = "niceness:"
OPTION = f"started with {ANYWAY}:"
DIRECTORY = "temporary directory:"
FILES = "files that pytest would read as its configuration, there and above:"
DF = "df -h"
KILLS = "out-of-memory kills (oom_kill in /proc/vmstat):"
DIRECTORIES = "directories of a check in the temporary directory:"
PROCESSES = "processes of a check, of its runs or of tests/mutation_part.py:"


class Sample(NamedTuple):
    #: The wall clock, which is written.
    time: float
    #: CLOCK_BOOTTIME, with which the gaps and the seconds of a run are measured.
    clock: float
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

    #: Whether the tree is clean; None when git could not say (a command of the state was not read).
    clean: bool | None
    files: list[str]
    directories: list[str]
    processes: list[str]
    #: The temporary directory, when it is not /tmp and was not given by the helper.
    elsewhere: str
    unread: list[str]


class RecordError(Exception):
    """The record cannot be written."""


def main(argv: list[str], shown: list[str] | None = None) -> int:
    """Run the script with the arguments of ``argv``; ``shown`` is the command line that the record names."""
    try:
        return _main(argv, shown or argv)
    except (SystemExit, KeyboardInterrupt):
        raise  # SIGINT where the script does not catch it ends it as it ends any Python: by the signal
    except BaseException as error:  # a failure of the script itself, which the check's exit codes must not hide
        traceback.print_exc()
        print(f"tests/mutation_part.py failed: {error!r}", flush=True)
        return FAILED


def _main(argv: list[str], shown: list[str]) -> int:
    if not sys.platform.startswith("linux"):
        print("this script needs Linux: it reads /proc and sets the priority and the cores of its process")
        return REFUSED
    try:
        record, label, nice, cores, anyway, arguments = _arguments(argv[1:])
    except ValueError as error:
        print(error)
        print(__doc__.split("\n\n")[1])
        return REFUSED
    unset = _clean_environment()
    temporary = Path(GIVEN_TEMPORARY) if GIVEN_TEMPORARY is not None else Path(tempfile.gettempdir())
    refused = _record_refused(record, temporary)
    if refused:
        print(f"the record is refused: {refused}")
        return REFUSED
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
            return REFUSED
    try:
        record.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(record, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_CLOEXEC, 0o644)
    except OSError as error:
        print(f"the record is refused: it cannot be opened: {error}")
        return REFUSED
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        print("the record is refused: it is not a regular file")
        return REFUSED
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(descriptor)
        print(f"another run of tests/mutation_part.py is writing {record}: nothing was written into it")
        return REFUSED
    sys.stdout.flush()
    writer = _Writer(descriptor)

    def early(number: int, _frame: object) -> None:
        """A signal before the check has started: there is nothing to end."""
        writer.quiet = True
        writer.owner = threading.get_ident()
        try:
            writer.write(f"cut off by signal {number}")
        except RecordError:
            pass
        os._exit(128 + number)

    previous = {number: signal.signal(number, early) for number in SIGNALS}
    try:
        writer.end_cut_line()
        kind = "a part" if label is None else "a state alone"
        writer.write(HEADER + f"{kind}: {shlex.join([sys.executable, *shown])}")
        if label is not None:
            writer.state(label, unset, temporary, "alone")
            _say(f"the state is in {record}")
            return 0
        niceness = os.getpriority(os.PRIO_PROCESS, 0)
        state = writer.state("before", unset, temporary, "before", niceness=niceness, anyway=anyway)
        hindrances = _hindrances(state)
        if hindrances and not anyway:
            writer.write("start refused, exit code 2: " + "; ".join(hindrances), show=True)
            _say(f"Deal with it and start the part again, or start it with {ANYWAY} if it is no part of a full check.")
            return REFUSED
        if hindrances:
            writer.write(f"started with {ANYWAY} although: " + "; ".join(hindrances), show=True)
        return _part(writer, arguments, unset, temporary, previous)
    except RecordError as error:
        _fail(writer, f"the record cannot be written: {error}")
        return FAILED  # not reached: _fail exits


def _arguments(arguments: list[str]) -> tuple[Path, str | None, int | None, set[int] | None, bool, list[str]]:
    """The record, the label of a state alone, the niceness, the cores, the option and the arguments of the check."""
    if any(re.search(r"[\x00-\x1f\x7f]", argument) for argument in arguments):
        raise ValueError("an argument holds a character that would end or break a line of the record")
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


def _record_refused(record: Path, temporary: Path) -> str:
    """Why RECORD is refused before anything starts, or nothing."""
    resolved = record.resolve()
    for directory in (TEMPORARY, temporary):
        if resolved.is_relative_to(directory.resolve()):
            return f"it lies below the temporary directory {directory}: keep it on a disk"
    if resolved.exists() and not resolved.is_file():
        return "it is not a regular file"
    for parent in resolved.parents:
        if parent.exists():
            if not parent.is_dir():
                return f"{parent} is no directory"
            break
    return ""


def _clean_environment() -> list[str]:
    """Take out of the environment what is known to change the runs of the tests; return the names."""
    names = sorted(name for name in os.environ if name in VARIABLES or name.startswith(PREFIXES))
    for name in names:
        del os.environ[name]
    return names


def _say(text: str) -> None:
    """Print a line straight to the output."""
    try:
        _write_all(1, (text + "\n").encode("utf-8", "replace"))
    except OSError:
        pass


def _write_all(descriptor: int, data: bytes) -> None:
    while data:
        data = data[os.write(descriptor, data) :]


def _plain(text: str) -> str:
    """A text with no character that would end or break a line of the record."""
    return re.sub(r"[\x00-\x1f\x7f\x85  ]", "?", text)


class _Writer:
    """Writes the record, and shows the lines of the check in the output as well.

    The record is written without a buffer, one write for each line, under a reentrant lock: the handler of a
    signal runs in the main thread, which may hold it.  The output is written after the record, outside the lock,
    and never by the handler, so that an output that is blocked keeps nothing waiting.  Once the handler has
    taken the record (``owner``), the lines of the other threads are left out.  After a write that failed, the
    next write first marks and ends the line that it may have left without its end, as a run does at its start.
    """

    def __init__(self, descriptor: int) -> None:
        self._descriptor = descriptor
        self._lock = threading.RLock()
        self.owner: int | None = None
        self.quiet = False
        self._failed = False

    def _record(self, data: bytes) -> None:
        try:
            if self._failed:
                self._end_cut_line()
            _write_all(self._descriptor, data)
        except OSError as error:
            self._failed = True
            raise RecordError(str(error)) from error

    def _end_cut_line(self) -> None:
        size = os.fstat(self._descriptor).st_size
        if size and os.pread(self._descriptor, 1, size - 1) != b"\n":
            _write_all(self._descriptor, (CUT + "\n").encode())
        self._failed = False

    def end_cut_line(self) -> None:
        """Mark and end a last line that has no end."""
        try:
            self._end_cut_line()
        except OSError as error:
            self._failed = True
            raise RecordError(str(error)) from error

    def write(self, text: str, *, show: bool = False, moment: float | None = None, check: bool = False) -> None:
        line = f"{_utc(time.time() if moment is None else moment)} {MARK if check else ''}{text}"
        with self._lock:
            if self.owner is not None and threading.get_ident() != self.owner:
                return
            self._record((line + "\n").encode("utf-8", "replace"))
        if show and not self.quiet:
            _say(line)

    def state(
        self, label: str, unset: list[str], temporary: Path, form: str, *, niceness: int | None = None,
        anyway: bool = False,
    ) -> State:
        """The state of the repository and of the machine; ``form`` is before, after or alone."""
        unread: list[str] = []

        def answer(key: str, value: str, failure: str | None) -> str:
            if failure is not None:
                unread.append(f"{key} {failure}")
                return f"{key} {UNREAD}{failure}"
            return key + value if not value or value.startswith("\n") else f"{key} {value}"

        commit, failure = _command("git", "rev-parse", "HEAD")
        lines = [f"state {label}", answer(COMMIT, commit, failure)]
        status, failure = _command("git", "status", "--porcelain", "--untracked-files=all", errors_matter=True)
        lines.append(answer(STATUS, "empty" if not status else "NOT EMPTY\n" + status, failure))
        hidden, failure = _hidden()
        lines.append(answer(HIDDEN, "none" if not hidden else "\n" + "\n".join(hidden), failure))
        lines.append(f"{PYTHON} {sys.executable} {sys.version.split()[0]}")
        packages, failure = _command(
            sys.executable, "-m", "pip", "list", extra={"PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1"}
        )
        lines.append(answer(PIP, "\n" + packages if packages else "", failure))
        lines.append(f"{TAKEN_OUT if form != 'alone' else SET_HERE} {', '.join(unset) or 'none'}")
        if form == "before":
            lines += [
                f"{NICENESS} {niceness}; cores: {_listed(os.sched_getaffinity(0))}",
                f"{OPTION} " + ("yes: the lines of this part do not count for a full check" if anyway else "no"),
            ]
        if GIVEN_TEMPORARY is not None:
            where = GIVEN
        elif temporary == TEMPORARY:
            where = ""
        else:
            where = " (not /tmp)" if form != "alone" else " (not /tmp: this state did not look where the check works)"
        lines.append(f"{DIRECTORY} {temporary}{where}")
        files = _configuration_files(temporary)
        lines.append(f"{FILES} {', '.join(files) or 'none'}")
        space, failure = _command("df", "-h", str(temporary))
        lines.append(answer(f"{DF} {temporary}:", "\n" + space if space else "", failure))
        try:
            kills, failure = str(_kills()), None
        except (OSError, ValueError) as error:
            kills, failure = "", f"/proc/vmstat could not be read: {error}"
        lines.append(answer(KILLS, kills, failure))
        directories = _directories(temporary)
        lines.append(f"{DIRECTORIES} {', '.join(directories) or 'none'}")
        processes = _processes()
        lines.append(PROCESSES + (" none" if not processes else "\n" + "\n".join(processes)))
        self.write("\n    ".join(_plain(part) for text in lines for part in text.split("\n")))
        clean = None if any(item.startswith((STATUS, HIDDEN)) for item in unread) else not status and not hidden
        if not self.quiet:
            tree = "not read" if clean is None else "clean" if clean else "NOT CLEAN"
            _say(f"{_utc(time.time())} state {label}: {lines[1]}; tree {tree}")
        elsewhere = str(temporary) if where.startswith(" (not") else ""
        return State(clean, files, directories, processes, elsewhere, unread)


def _command(*command: str, extra: dict[str, str] | None = None, errors_matter: bool = False) -> tuple[str, str | None]:
    """The answer of a command of the state, or how it failed.

    It runs in a process group of its own, so that a signal to the group of the script does not end it.
    """
    shown = shlex.join(command)
    try:
        done = subprocess.run(
            command, cwd=REPO, capture_output=True, text=True, errors="replace",
            env={**os.environ, **(extra or {})}, process_group=0,
        )
    except OSError as error:
        return "", f"`{shown}` could not be started: {error}"
    first = next((line for line in done.stderr.splitlines() if line.strip()), "")
    if done.returncode < 0:
        return "", f"`{shown}` was ended by signal {-done.returncode}"
    if done.returncode > 0:
        return "", f"`{shown}` ended with exit code {done.returncode}" + (f": {first}" if first else "")
    if errors_matter and first:
        return "", f"`{shown}` wrote to its error output: {first}"
    return done.stdout.strip("\n"), None


def _hidden() -> tuple[list[str], str | None]:
    """The files that git status does not show: tracked and marked, or ignored other than by a .gitignore file."""
    listed, failure = _command("git", "ls-files", "-v", "-z")
    if failure is not None:
        return [], failure
    marked = [
        f"{entry[:1]} {entry[2:]}" for entry in listed.split("\0") if entry and (entry[:1].islower() or entry[:1] == "S")
    ]
    every, failure = _command("git", "ls-files", "-z", "--others", "--ignored", "--exclude-standard")
    if failure is not None:
        return [], failure
    usual, failure = _command("git", "ls-files", "-z", "--others", "--ignored", "--exclude-per-directory=.gitignore")
    if failure is not None:
        return [], failure
    ignored = sorted(set(every.split("\0")) - set(usual.split("\0")) - {""})
    return marked + [f"ignored {path}" for path in ignored], None


def _hindrances(state: State) -> list[str]:
    """Why a part may not start in this state."""
    return [
        reason
        for reason, holds in (
            ("the tree is not clean", state.clean is False),
            ("a file that pytest would read as its configuration: " + ", ".join(state.files), bool(state.files)),
            ("a directory of a check: " + ", ".join(state.directories), bool(state.directories)),
            (
                "a process of a check, of its runs or of tests/mutation_part.py: "
                + ", ".join(line.split()[0] for line in state.processes),
                bool(state.processes),
            ),
            (f"the temporary directory of the system is {state.elsewhere}, not /tmp", bool(state.elsewhere)),
            ("a command of the state could not be read: " + "; ".join(state.unread), bool(state.unread)),
        )
        if holds
    ]


class _Samples:
    """The samples of a part, in the order of their clocks, and the moments at which the script stood still."""

    def __init__(self, writer: _Writer, temporary: Path) -> None:
        self.taken: list[Sample] = []
        #: The clocks of the first samples that followed a gap of more than LONGEST_GAP seconds.
        self.resumed: list[float] = []
        self._writer = writer
        self._temporary = temporary
        self._lock = threading.Lock()

    def take(self) -> int:
        """Take a sample, write it and return its index."""
        with self._lock:
            sample = _sample(self._temporary)
            if self.taken and sample.clock - self.taken[-1].clock > LONGEST_GAP:
                self.resumed.append(sample.clock)
            self.taken.append(sample)
            self._writer.write("sample: " + _shown(sample), moment=sample.time)
            return len(self.taken) - 1

    def run(self, first: int, last: int) -> str:
        """What the samples from ``first`` to ``last`` showed."""
        with self._lock:
            return _run(self.taken[first : last + 1], list(self.resumed))


def _fail(writer: _Writer, reason: str) -> None:
    """The script itself failed: end the processes of the part, say what failed, and exit with 3."""
    writer.quiet = True
    writer.owner = threading.get_ident()
    _end_processes()
    try:
        writer.write(f"tests/mutation_part.py failed: {_plain(reason)}")
    except RecordError:
        pass
    _say(f"tests/mutation_part.py failed: {reason}")
    os._exit(FAILED)


def _part(
    writer: _Writer, arguments: list[str], unset: list[str], temporary: Path, previous: dict[int, object]
) -> int:
    command = [sys.executable, str(CHECK), *arguments]
    ending: list[int] = []
    #: What the samples of the last run showed, held back for a moment: the check lists the failing tests
    #: of an entry right after its line, and they come first.  The handler of a signal writes it as well.
    pending: list[str] = []

    def cut_off(number: int, _frame: object) -> None:
        # A stop often signals the process group after the process (GNU timeout does): the handler runs once, and a
        # second signal that comes while it runs is passed over.  It writes to the record only.
        if ending:
            return
        ending.append(number)
        writer.quiet = True
        writer.owner = threading.get_ident()
        try:
            if pending:
                writer.write(pending.pop())
            writer.write(f"cut off by signal {number}")
        except RecordError:
            pass
        _end_processes()
        try:
            writer.state("after the part was cut off", unset, temporary, "after")
        except RecordError:
            pass
        os._exit(128 + number)

    for number in SIGNALS:
        signal.signal(number, cut_off)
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
        try:
            while not done.wait(max(0.0, following - time.monotonic())):
                samples.take()
                following += INTERVAL
                if following < time.monotonic():  # the machine stood still: the gap shows in the record
                    following = time.monotonic() + INTERVAL
        except RecordError as error:
            _fail(writer, f"the record cannot be written: {error}")
        except BaseException as error:  # a sample that cannot be taken: the part is not watched any more
            _fail(writer, f"a sample cannot be taken: {error!r}")

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    lines: queue.Queue[str | None] = queue.Queue()

    def read() -> None:
        assert check.stdout is not None
        for line in check.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    code = None
    try:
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
            text = _plain(line.rstrip("\n"))
            writer.write(text, show=True, check=True)
            if text[:9].strip() in VERDICTS and text[9:10] == " ":
                end = samples.take()
                pending.append("this run: " + samples.run(start, end))
                start = end
        code = check.wait()
    except RecordError as error:
        _fail(writer, f"the record cannot be written: {error}")
    except BaseException as error:  # a failure of the script while the check runs
        _fail(writer, repr(error))
    assert code is not None
    for number, handler in previous.items():
        signal.signal(number, handler)
    done.set()
    sampler.join()
    try:
        writer.write(f"exit code: {code}", show=True)
        if code not in (0, 1):
            how = f"by signal {-code}" if code < 0 else f"with exit code {code}"
            writer.write(f"the check ended otherwise, {how}: tests/mutation_part.py exits with {OTHERWISE}", show=True)
        writer.state("after", unset, temporary, "after")
    except RecordError as error:
        _fail(writer, f"the record cannot be written: {error}")
    return code if code in (0, 1) else OTHERWISE


def _clock() -> float:
    return time.clock_gettime(time.CLOCK_BOOTTIME)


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
    return Sample(
        time.time(), _clock(), load, stalled, memory, _kills(), space, tuple(_configuration_files(temporary))
    )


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
    gap = max((later.clock - earlier.clock for earlier, later in zip(samples, samples[1:])), default=0.0)
    files = sorted({file for sample in samples for file in sample.files})
    kills = last.kills - first.kills
    load = max(sample.load for sample in samples)
    memory = min(sample.memory for sample in samples)
    space = min(sample.space for sample in samples)
    stalled = "not known" if first.stalled is None or last.stalled is None else f"{last.stalled - first.stalled:.1f} s"
    text = (
        f"{last.clock - first.clock:.0f} s, {len(samples)} samples at most {math.ceil(gap * 10) / 10:.1f} s apart, "
        f"load at most {load:.2f}, "
        f"waited for a processor {stalled}, memory available at least {memory} MB, out-of-memory kills {kills}, "
        f"temporary directory at least {space} MB free, configuration files: {', '.join(files) or 'none'}"
    )
    holds = (
        space < LEAST_SPACE,
        memory < LEAST_MEMORY,
        kills > 0,
        load >= MOST_LOAD,
        gap > LONGEST_GAP,
        any(0 <= first.clock - moment < AFTER_GAP for moment in resumed),
    )
    reasons = [FILE_REASON.format(", ".join(files))] if files else []
    reasons += [reason for reason, held in zip(REASONS, holds) if held]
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
    """Every process that can be read: its parent, its state, its arguments and the TMPDIR of its environment.

    Read as bytes: the name of a process is cut to 15 bytes, also inside a character, and its arguments and its
    environment may hold any bytes.
    """
    found = {}
    for directory in Path("/proc").iterdir():
        if not directory.name.isdigit():
            continue
        try:
            fields = (directory / "stat").read_bytes().rsplit(b")", 1)[1].split()
            parent, state = int(fields[1]), fields[0].decode("ascii", "replace")
            arguments = (directory / "cmdline").read_bytes().decode(errors="replace").split("\0")
            environment = (directory / "environ").read_bytes().split(b"\0")
        except (OSError, IndexError, ValueError):  # it has ended, or it is another user's
            continue
        own = next((value[7:].decode(errors="replace") for value in environment if value.startswith(b"TMPDIR=")), "")
        found[int(directory.name)] = (parent, state, arguments, own)
    return found


def _runs_a_script(arguments: list[str]) -> bool:
    """Whether the arguments are those of a Python that runs tests/mutation_check.py or tests/mutation_part.py.

    The script is the first argument that is no option; ``-c``, ``-m`` and ``-`` run none.
    """
    if not arguments or re.fullmatch(r"python[0-9.]*", Path(arguments[0]).name) is None:
        return False
    rest = iter(arguments[1:])
    for argument in rest:
        if argument == "-":
            return False
        if argument.startswith("--"):
            if argument == "--check-hash-based-pycs":
                next(rest, None)
            continue
        if argument.startswith("-"):
            for index, letter in enumerate(argument[1:], 1):
                if letter in "cm":
                    return False
                if letter in "WX":
                    if index == len(argument) - 1:
                        next(rest, None)
                    break
            continue
        return Path(argument).name in (CHECK.name, SCRIPT.name)
    return False


def _processes() -> list[str]:
    """The processes of a check, of the runs of the tests that a check started, and of this script.

    Not this process and its ancestors: a ``timeout`` in front of the script is a process of its own, and ``nice``
    and ``taskset`` run it in theirs.
    """
    table = _table()
    ancestors, parent = {os.getpid()}, os.getppid()
    while parent > 1 and parent not in ancestors:
        ancestors.add(parent)
        parent = table[parent][0] if parent in table else 0
    found = []
    for pid, (_parent, state, arguments, own) in sorted(table.items()):
        # The check gives every run of the tests a temporary directory beside its copies.
        if pid not in ancestors and state != "Z" and (
            _runs_a_script([argument for argument in arguments if argument])
            or (own and (Path(own).parent / "control").is_dir())
        ):
            found.append(_plain(f"{pid} {' '.join(arguments).strip()[:160]}"))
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
        return Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()[0] != b"Z"
    except (OSError, IndexError, ValueError):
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


def _utc(moment: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
