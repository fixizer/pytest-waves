#!/usr/bin/env python3
"""Run one part of the mutation check and keep a record of it.

Usage
    python tests/mutation_part.py RECORD [--nice N] [--cores LIST] [--start-anyway] -- ARGUMENT ...
    python tests/mutation_part.py RECORD --state LABEL
    Exit codes: 0 and 1 are the check's (every entry that ran was killed, or
    not); 2 a start that is refused, a command line that is not understood or
    that holds a control character or a byte that is not UTF-8, a RECORD that
    is refused or that another run of this script is writing, a priority or
    cores that cannot be set; 3 a failure of this script itself, which from
    the command: line until the check has ended first ends the processes of the
    part, and whose traceback stands in the error output, but when the record
    cannot be written; 4 a check that ended otherwise, by a signal or with
    another exit code than 0 or 1; 128 + N after signal N.

The first form runs ``python tests/mutation_check.py ARGUMENT ...`` (``--part
K/N``, words from the names of entries, ``--workers N``) and appends to the file
RECORD, which it creates if need be:

  * the command line of this script, with the form of the record (4)
  * the state of the repository and of the machine before the part and after it
  * the command of the check, and every line that the check prints, with the
    time at which the script took the line and the mark "| " in front of it,
    which no line of this script has
  * a sample of the machine at the start, every 15 seconds while the part runs,
    and at the line of the control and of each entry
  * after the line of the control and of each entry, what the samples of its
    runs of the tests showed
  * the exit code of the check.

The second form appends its command line and a state alone.  All times are
written in UTC, from the wall clock.  tests/mutation_records.py reads records
of form 4 of the record only, which both forms write.  The lines of the check
are shown in the output as well, but the script never waits for its output: it
writes a terminal or a pipe through a descriptor of its own, opened anew in a
mode in which no write waits (the descriptor that it shares with the shell
keeps its mode), and another output only when select says that it can take a
write; a line that the output cannot take at once (a pipe or a terminal that
nobody reads, a terminal that is stopped) is left out of the output, or the
rest of it, never out of the record, and a terminal that cannot be opened anew
(another user's) gets no output at all.  Run in the background of a shell
whose terminal has tostop set, the script is stopped by its first write to the
terminal, as any process is: start it in the foreground or with its output
elsewhere.  In the values of the record each name, path and process is made
plain by itself, a character that would end or break a line (a control
character of ASCII, U+0085, U+2028 or U+2029) standing as "?", so that a value
keeps its lines; the command lines are written as they are, since
tests/mutation_records.py reads their words, so a command line, or a path of
the Python or of the clone, that holds such a character, or bytes that are not
UTF-8 (which the record could only show as "?"), is refused before anything is
written.

RECORD is refused before anything starts when it lies below /tmp or below the
temporary directory that the script found, when it is not a regular file and
cannot become one (a directory, /dev/null, a path below a file), and when
another run of this script, of either form, is writing it: that run holds a
lock on the open record, which goes with it however it ends, so after a kill
of the first run alone the second form can write.  Nothing else about RECORD is
checked, and a file system in memory such as /dev/shm is accepted.  Keep it on
a disk, which a restart does not empty.  A run that finds the last line of
RECORD without its end, as a record that filled leaves it, first writes at the
end of that line the mark " <<the line was cut here>>" and ends it, and so does
a run before it writes again after a write of its own that failed; a mark that
is cut itself leaves the line still without its end, and the next write marks
it again.  Nothing else of a run is written before its command line.  The
procedure of a full check (section 6 of
docs/design/pytest-waves-architecture-plan.md) gives each part a record of its
own, and each run again of a part or of entries a record of its own as well.

The check passes its environment on to every run of the tests, so this script
first takes out of its own environment what is known to change those runs: CI,
TMPDIR, TEMP, TMP, every variable whose name begins with PYTEST, PYTHON or GIT_
(those of git would change what the state reads of the clone; the session of an
agent sets GIT_EDITOR, which each state of a part that comes from one then
names), and FORCE_COLOR, PY_COLORS and NO_COLOR, which pytest reads for colour.
With FORCE_COLOR set, for example, pytest colours its summary, the check finds
no failing test in it, and every entry is BROKEN.  A variable that changes the
runs and is not in this list shows in the line of the control or in a line
BROKEN.  The record names the variables that were set, never their values or
the rest of the environment.

``--nice N`` runs the part at that niceness (a negative one needs the right
to raise the priority), and ``--cores LIST`` on those cores only, for example
``--nice -10 --cores 0-7``.  Section 6 of the plan document gives the command
of a part on each machine of the check.

The temporary directory of the system is /tmp: the script takes TMPDIR out
first, and a part does not start when Python's tempfile module answers another
directory, as it does when /tmp is full or cannot be written.  The check finds
its own temporary directory a moment later, in the same way; that the two agree
is not checked.  docs/design/part_trials.py gives the script another directory
on purpose, for a trial, by setting it in the code of this script: the state
says so, and the directory is then no reason to refuse.  The second form writes
its state whatever directory it finds, and says when that is not /tmp: it did
not look where the check works.

Before it starts the check, the script refuses to start, with exit code 2 and
the reasons in its output and in RECORD, when the state before shows

  * a tree that is not clean: ``git status`` is not empty, or a file is hidden
    from it, being tracked and marked assume-unchanged or skip-worktree, or
    untracked and ignored by git, whatever ignores it, but for those below a
    __pycache__/ directory and below src/pytest_waves.egg-info/, which Python
    and ``pip install -e .`` make.  A .pytest_cache/, the cache of a tool with
    a .gitignore of its own (.mypy_cache/, .ruff_cache/), an environment inside
    the clone, a .claude/settings.local.json that a global ignore file of git
    hides, and an untracked .gitignore that ignores itself and what lies beside
    it, all refuse a start.  A directory that git names as one entry counts as
    a whole: a directory that git ignores, empty or not (an empty dist/, a
    build/ that holds only a __pycache__/), and an untracked directory all of
    whose content git ignores (one that holds only a __pycache__/, as a
    checkout that removes a directory leaves it), refuse a start until they
    are removed (the user's decision of 2026-12-16); an empty directory that
    nothing ignores is not named, and a directory whose __pycache__/ stands
    beside an empty directory is named by its __pycache__/ alone, which passes
  * a file that pytest would read as its configuration in the temporary
    directory or above it
  * a directory of a check in the temporary directory
  * a process of a check, of its runs or of another run of this script
  * a temporary directory of the system that is not /tmp
  * no setpriv (util-linux) on the PATH, with which every command of the state
    runs
  * a command of the state that could not be read.

A process of a check or of this script is told by what it runs: a Python (a
program whose name is python, with a version or without, and with the letters
of its build, as python3.15t and python3.15d) whose script, its first argument
that is no option, is a file named mutation_check.py, mutation_part.py,
mutation_sweep.py or part_trials.py.  The sweep of the list makes a directory
like that of a check, which nobody may remove while it runs.  The helper of the
trials runs the code of this script: a part does not start beside a trial, nor
a trial beside a part.  The processes of the runs of a check are told by their
TMPDIR, which lies beside the check's control/.  A reader, an editor, a search,
a pathspec or a shell that has the name in its arguments is none, and a Python
that runs ``-m mutation_part`` or ``-c`` is not told.  This script and its
ancestors are passed over.  ``nice`` and ``taskset`` run the command in their
own process, so a run started through them shows as the one process of the
Python; ``timeout`` stays in front of it as a process of its own, which is not
listed.  ``--start-anyway`` starts the part all the same: the state says so,
and a part started with it does not count for a full check.

A stop has to reach the whole process group of the script.  In a full check
tests/mutation_machines.py starts every part in the group of the queue of its
machine, and a SIGTERM to that group ends the part.  Do not detach a part that
is started by hand (no setsid, no nohup), so that what stops the command that
started it reaches it as well.  When the script is ended by a signal that it
catches (SIGTERM, SIGINT or SIGHUP) while the check runs, it writes to RECORD
only: first what the samples of the last run showed, if that line was still
held back for the failing tests of its entry, and "cut off by signal N"; then
it sends SIGTERM to the check and to every process of the part, the orphans of
the part included, whose subreaper it is, kills what is left after about a
second, writes the state after the part and exits with 128 + N.  From the first
line of a run until its command: line, the handler writes only "cut off by
signal N" and exits with 128 + N: nothing runs that it could end, and the run
has no state after.  After the check has ended, a signal ends nothing and
writes no state: the script writes the exit code and the state after as at a
normal end, then the line "signal N came after the end of the check:
tests/mutation_part.py exits with 128 + N", and exits with that code.  Before
the first line of a run, and after its last line, a signal ends the script as
it ends any Python: SIGINT, SIGTERM and SIGHUP by the signal, without a line in
RECORD.  So that a run has its handler from its first line on and none after
its last line, the three signals wait from right before the first line until
its handler is set, from right before the last line of a state alone or of a
refused start, and from the state after of a part (until then a signal is
noted), until the handlers are given back; the script has no other thread then,
so the wait of its main thread holds a signal sent to the process.  They do not
wait while the commands of a state run, which would inherit them waiting.

The commands of a state run in a process group of their own, so that a second
signal to the group of the script does not end them, and through ``setpriv
--pdeathsig KILL``, started by the thread that then waits for the command, so
that a command ends with the script, also when the script is killed.  Each has
60 seconds: one that has not ended by then is ended with its whole process
group, waited for 5 seconds more at most, in the same thread (a process that it
started in a session of its own can hold its output, which is then given up;
such a process is not ended, and no state names it), and named "not read: ...
did not end within 60 s", so that a command of the state takes 65 seconds at
most.  A command that is started in the moment before its parent-death signal
is set can outlive a script that is killed in that moment; the signal reaches
the command and not what that starts (git, pip and df start nothing here); a
state in which git hangs takes three limits and their waits, 195 seconds, and
the rest of the state about a second more, since the files hidden from git
status are not looked for further once the first command of them has failed;
and where a part has a time limit that kills soon after its SIGTERM, as only
one that is started by hand can have, a command that hangs leaves the state
after cut off, and the second form then writes it with "not read" for that
command.  Otherwise the state takes about half a second, so such a time limit
may cut off the state after a cut-off as well, which the handler writes after up
to a second of ending the processes.  A record whose "cut off by signal" line
is not followed by that state gets it from the second form, which is run before
anything else is done, with the Python that ran the part (a state that another
Python writes differs from the state before):

    PYTHON tests/mutation_part.py RECORD --state "after the part was cut off"

The same holds after a kill of the whole group, which writes nothing, and after
a kill in the moment after the check has ended.  A kill of this script alone
does not stop the part: the check goes on to the end of the control run, or of
the runs of the entry in progress, two as a rule and four at most (section 6 of
the plan document says how long they take), and then ends and removes its
directory.  After every other cut-off the check's directory, the one that holds
control/, is left in the temporary directory, unless the check had ended
already, after its last entry.  It is removed, when no process of a check is
running, before the next part starts, since the script does not start beside
it.  When a signal or a failure comes, the lines of the check that the script
has not taken yet, in its queue or still in the pipe, are lost; so, when a
signal comes right after the line of an entry, its failing tests can be lost:
the line then has none listed, and tests/mutation_records.py does not count it.

From the command: line until the check has ended, whatever fails in the script,
also in the thread that samples and in the one that reads the lines of the
check, ends the processes of the part as the handler does: the record gets the
lines that the script had taken, the "this run" line that it held, the line
"tests/mutation_part.py failed: ..." and the state after; the script says in
its output what failed, with the traceback in its error output unless the
record could not be written, and exits with 3.  After the check has ended, a
failure ends no process: what the part left stays for the state after, which
is written as at a normal end, unless the failure came in it, and then the
second form writes it.  From the first line of a run until its command: line,
a failure of any kind writes the line "tests/mutation_part.py failed: ..." as
well, where the record can be written (the user's decision of 2026-12-16), with
its traceback in the error output, and the exit code is 3; nothing runs then
that could be ended, and the run has no state after.  A signal is no failure:
SIGINT after the handlers are given back ends the script by the signal, without
a line.  Of a signal and a failure, whichever comes first ends a part, and the
other does nothing (a failure in another thread waits for the end of the
script meanwhile, so that nothing of the script goes on as if the check had
ended), so a record gets one state after at most.  When the check ends by a signal or with another exit
code than 0 or 1 (2 when Python cannot open it), the record has its exit code
and says so, and the script exits with 4.

What the state holds
    the commit; ``git status --porcelain --untracked-files=all``, which has to
    be empty, and the files hidden from it (above); the Python and ``python -m
    pip list``; the names of the variables taken out (for a state alone, those
    of the list that are set in the environment of the command); in the state
    before a part, the niceness, the cores and whether it was started with
    --start-anyway; the temporary directory; the files in it and above it that
    pytest would read as its configuration, whatever they hold; ``df -h`` of
    the temporary directory; the number of out-of-memory kills; and what an
    earlier part left behind: directories of a check in the temporary
    directory, and processes of a check, of its runs or of this script.  The
    commands of git run with ``-c core.fsmonitor=false``, so that no hook of
    the configuration hides a change.  A command of the state that cannot be
    started, ends with another exit code than 0, is ended by a signal or does
    not end within its limit, and ``git status`` that writes to its error
    output (the user's decision of 2026-12-15), is named, with how it ended,
    where its answer would stand ("not read: ..."): a state never says what it
    has not read.

A sample holds the 1-minute load average, the time that tasks have waited for
a processor (the total of "some" in /proc/pressure/cpu), the memory that is
available, the number of out-of-memory kills, the free space of the temporary
directory, and the files named above.  The gaps between samples and the
seconds of a run are measured with CLOCK_BOOTTIME, a clock that only goes
forward and also counts the time for which the machine was suspended.

After the line of the control and of each entry, the script says what the
samples of that run showed, from the sample at the line before (or at the
start) to the sample at that line, and "DOES NOT COUNT" with the reasons when a
sample of the run shows one of the following.  For an entry that run is every
run of the tests that the check made for its line, two as a rule and four at
most (tests/mutation_check.py): the script does not tell them apart.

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
the other conditions can make a test fail, not pass.  A
failure at the time limit of a test reads like any failed assertion, so the
output of the check alone cannot show that load or a full disk killed an entry.
The limits do not catch a condition shorter than the 15 seconds between two
samples, such as a file that comes and goes between them or a short burst of
load; and the load and the waiting for a processor are those of the whole
machine, so busy processes on other cores mark a part as well.  The script
tells the line of an entry by its first nine characters, which without their
spaces are the word of a verdict, followed by a space, as the check writes it,
so a line of pytest's output that begins so, as can follow a line BROKEN, gets
a sample and a "this run" line as well; no verdict and no mark changes by it,
since tests/mutation_records.py reads such a "this run" line as none, and the
next run begins in the same moment.

The script needs Linux: it reads /proc and sets the priority and the cores
of its own process, which the check and its runs inherit; and setpriv of
util-linux, with which the commands of its state run.
"""
from __future__ import annotations

import ctypes
import fcntl
import math
import os
import queue
import re
import select
import shlex
import shutil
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
FORM = 4
HEADER = f"tests/mutation_part.py, form {FORM}, "
#: The mark in front of every line of the check in the record.
MARK = "| "
#: The mark at the end of a line that a run found without its end.
CUT = " <<the line was cut here>>"
#: Where the answer of a command of the state would stand when it could not be read.
UNREAD = "not read: "
#: The characters that would end or break a line of the record: in a value of the record each stands as "?".
CONTROL = re.compile("[\x00-\x1f\x7f\x85\u2028\u2029]")
#: What a command line or a path that the record names as it is may not hold: a character of CONTROL, or one of the
#: lone surrogates that Python makes of bytes that are not UTF-8, which the record could not show as they are.
UNWRITABLE = re.compile("[\x00-\x1f\x7f\x85\u2028\u2029\ud800-\udfff]")

#: The temporary directory of the system for a part.
TEMPORARY = Path("/tmp")
#: The temporary directory that docs/design/part_trials.py gives this script on purpose, for a trial.
GIVEN_TEMPORARY: Path | None = None
GIVEN = " (given by docs/design/part_trials.py tempdir)"
#: The notes after a temporary directory that is not /tmp, in a part and in a state alone.
ELSEWHERE = " (not /tmp)"
ELSEWHERE_ALONE = " (not /tmp: this state did not look where the check works)"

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
PREFIXES = ("PYTEST", "PYTHON", "GIT_")

#: git as the state runs it: without a hook of the configuration that could hide a change from it.
GIT = ("git", "-c", "core.fsmonitor=false")
#: Seconds that a command of the state may take: well above what ``pip list`` takes on a loaded machine.
LIMIT = 60
#: The seconds that the script waits for a command of the state after it has ended its group at the limit: a process
#: that the command started in a session of its own can hold its output, which is then given up.
AFTER_KILL = 5
#: The tool of util-linux that ends a command of the state with the script (its parent-death signal).
SETPRIV = "setpriv"
#: The file of the helper of the trials, whose runs run the code of this script.
HELPER = "part_trials.py"
#: The file of the sweep of the list, whose directory in /tmp looks like that of a check.
SWEEP = "mutation_sweep.py"

#: When a line of the check does not count (plan section 6).  The limits are the same on every machine
#: of the check, far from where a test would reach its time limit of 20 seconds.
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
HIDDEN = (
    "hidden from git status (files marked assume-unchanged or skip-worktree, and untracked files that git ignores, "
    "but those below __pycache__/ and src/pytest_waves.egg-info/):"
)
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
    #: Whether setpriv of util-linux, with which the commands of the state run, is on the PATH.
    setpriv: bool
    #: The line that shows the state in the output: its label, the commit and whether the tree is clean.
    shown: str


class RecordError(Exception):
    """The record cannot be written."""


def main(argv: list[str], shown: list[str] | None = None) -> int:
    """Run the script with the arguments of ``argv``; ``shown`` is the command line that the record names."""
    _standard_descriptors()
    try:
        return _main(argv, shown or argv)
    except (SystemExit, KeyboardInterrupt):
        raise  # SIGINT where the script does not catch it ends it as it ends any Python: by the signal
    except BaseException as error:  # a failure before the command: line, which has nothing to end: its traceback
        _say(traceback.format_exc().rstrip("\n"), descriptor=2)
        _say(f"tests/mutation_part.py failed: {error!r}")
        return FAILED


def _standard_descriptors() -> None:
    """Open /dev/null onto a closed descriptor 0, 1 or 2: the record would take its number otherwise, and the output
    and the error output would go into the record."""
    for number in (0, 1, 2):
        try:
            os.fstat(number)
        except OSError:
            opened = os.open(os.devnull, os.O_RDWR)
            if opened != number:
                os.dup2(opened, number, inheritable=True)
                os.close(opened)
            else:
                os.set_inheritable(number, True)


def _main(argv: list[str], shown: list[str]) -> int:
    if not sys.platform.startswith("linux"):
        _say("this script needs Linux: it reads /proc and sets the priority and the cores of its process")
        return REFUSED
    try:
        record, label, nice, cores, anyway, arguments = _arguments(argv[1:])
        if any(UNWRITABLE.search(text) for text in (*shown, sys.executable, str(REPO))):
            raise ValueError(
                "the command line, the path of the Python or the path of the clone holds a character that the record "
                "cannot show as it is: one that would end or break a line, or a byte that is not UTF-8"
            )
    except ValueError as error:
        _say(str(error))
        _say(__doc__.split("\n\n")[1])
        return REFUSED
    unset = _clean_environment()
    temporary = Path(GIVEN_TEMPORARY) if GIVEN_TEMPORARY is not None else Path(tempfile.gettempdir())
    refused = _record_refused(record, temporary)
    if refused:
        _say(f"the record is refused: {_plain(refused)}")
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
            _say(f"the priority or the cores cannot be set: {error}")
            return REFUSED
    try:
        record.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(record, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_CLOEXEC, 0o644)
    except OSError as error:
        _say(f"the record is refused: it cannot be opened: {error}")
        return REFUSED
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        _say("the record is refused: it is not a regular file")
        return REFUSED
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(descriptor)
        _say(f"another run of tests/mutation_part.py is writing {_plain(str(record))}: nothing was written into it")
        return REFUSED
    writer = _Writer(descriptor)
    kind = "a part" if label is None else "a state alone"
    first = HEADER + f"{kind}: {shlex.join([sys.executable, *shown])}"
    try:
        writer.end_cut_line()  # a signal until here writes nothing: the script has no handler yet
    except RecordError as error:  # nothing of the run is in the record, and nothing runs: nothing to end
        _say(f"tests/mutation_part.py failed: the record cannot be written: {error}")
        return FAILED
    ending = _Ending(writer, unset, temporary)
    # Nothing of a run but the mark of a cut line is written before its first line, and from that line on a signal
    # writes "cut off by signal N": the signals wait from right before the line until its handler is set.  The script
    # has no other thread yet, so the wait of this one holds a signal sent to the process.
    signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
    try:
        try:
            writer.write(first)
        except RecordError as error:
            _say(f"tests/mutation_part.py failed: the record cannot be written: {error}")
            return FAILED
        try:
            previous = {number: signal.signal(number, ending.early) for number in SIGNALS}
        except BaseException as error:  # a failure from the first line on: its line in the record (fail exits)
            ending.fail(repr(error), traceback.format_exc())
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)

    def give_back() -> None:
        """After the last line of a run, a signal ends the script as it ends any Python.

        The signals wait from right before that line until the handlers are given back; the caller lets them go.
        """
        for number, handler in previous.items():
            signal.signal(number, handler)

    try:
        if label is not None:
            # The state's one write is its last line: the signals wait from right before it (last=True).
            shown = writer.state(label, unset, temporary, "alone", last=True).shown
            try:
                give_back()
            finally:
                signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)
            _say(shown)
            _say(f"the state is in {_plain(str(record))}")
            return 0
        niceness = os.getpriority(os.PRIO_PROCESS, 0)
        state = writer.state("before", unset, temporary, "before", niceness=niceness, anyway=anyway)
        _say(state.shown)
        hindrances = _hindrances(state)
        if hindrances and not anyway:
            signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
            try:
                refusal = writer.write("start refused, exit code 2: " + "; ".join(hindrances))
                give_back()
            finally:
                signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)
            _say(refusal)
            _say(f"Deal with it and start the part again, or start it with {ANYWAY} if it is no part of a full check.")
            return REFUSED
        if hindrances:
            writer.write(f"started with {ANYWAY} although: " + "; ".join(hindrances), show=True)
        return _part(writer, arguments, ending, give_back)
    except (SystemExit, KeyboardInterrupt):
        raise  # a signal is no failure: SIGINT after the handlers are given back ends the script by the signal
    except RecordError as error:
        ending.fail(f"the record cannot be written: {error}")
        return FAILED  # not reached: fail exits
    except BaseException as error:  # a failure from the first line on: its line in the record, and its traceback
        ending.fail(repr(error), traceback.format_exc())
        return FAILED  # not reached: fail exits


def _arguments(arguments: list[str]) -> tuple[Path, str | None, int | None, set[int] | None, bool, list[str]]:
    """The record, the label of a state alone, the niceness, the cores, the option and the arguments of the check."""
    if any(UNWRITABLE.search(argument) for argument in arguments):
        raise ValueError(
            "an argument holds a character that the record cannot show as it is: one that would end or break a line, "
            "or a byte that is not UTF-8"
        )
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


def _say(text: str, descriptor: int = 1) -> None:
    """Show a line in the output (or in the error output) only as far as it can take the line at once.

    The script never waits for its output.  A terminal or a pipe it writes through a descriptor of its own (_own),
    on which a write that would wait fails at once; another output, a file or a socket, through the descriptor that
    it shares with the shell, after asking ``select`` whether it can take a write, in pieces that a pipe takes whole.
    What the output does not take is left out of it; the record has every line all the same.
    """
    data = (text + "\n").encode("utf-8", "replace")
    own = _own(descriptor)
    if own == NOTHING:
        return
    try:
        if own is not None:
            while data:
                data = data[os.write(own, data) :]
            return
        while data:
            if not select.select([], [descriptor], [], 0)[1]:
                return
            data = data[os.write(descriptor, data[: select.PIPE_BUF]) :]
    except (OSError, ValueError):  # BlockingIOError among them: the output does not take the rest now
        pass


#: For each descriptor of the output that the script shares with the shell, one of its own, or None (_own).
_OWN: dict[int, int | None] = {}
#: In _OWN: a terminal that gets no output.
NOTHING = -1


def _own(descriptor: int) -> int | None:
    """A descriptor of the script's own for a terminal or a pipe of its output, whose writes never wait, or None.

    The output is opened anew through /proc/self/fd with O_NONBLOCK: a new open file description, so that the one
    that the script shares with the shell keeps its mode.  ``select`` is not enough there: it says that a terminal
    can take a write when it has any room, and the write then waits for the rest.  A regular file never makes a write
    wait, a socket cannot be opened anew, and neither can a named pipe that nobody reads: those are written through
    the shared descriptor (a pipe whose reader has gone can be opened anew, and a write to it fails at once).  A
    terminal that cannot be opened anew (another user's, or one opened for one process only) gets no output at all
    (NOTHING): the record has every line all the same.
    """
    if descriptor not in _OWN:
        own: int | None = None
        try:
            mode = os.fstat(descriptor).st_mode
            if stat.S_ISCHR(mode) or stat.S_ISFIFO(mode):
                try:
                    own = os.open(f"/proc/self/fd/{descriptor}",
                                  os.O_WRONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC)
                except OSError:
                    own = NOTHING if os.isatty(descriptor) else None
        except OSError:
            own = None
        _OWN[descriptor] = own
    return _OWN[descriptor]


def _write_all(descriptor: int, data: bytes) -> None:
    while data:
        data = data[os.write(descriptor, data) :]


def _plain(text: str) -> str:
    """A text with no character that would end or break a line of the record: each stands as "?"."""
    return CONTROL.sub("?", text)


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

    def write(self, text: str, *, show: bool = False, moment: float | None = None, check: bool = False) -> str:
        """Write a line into the record, and show it when asked; return the line."""
        line = f"{_utc(time.time() if moment is None else moment)} {MARK if check else ''}{text}"
        with self._lock:
            if self.owner is not None and threading.get_ident() != self.owner:
                return line
            self._record((line + "\n").encode("utf-8", "replace"))
        if show and not self.quiet:
            _say(line)
        return line

    def state(
        self, label: str, unset: list[str], temporary: Path, form: str, *, niceness: int | None = None,
        anyway: bool = False, last: bool = False,
    ) -> State:
        """The state of the repository and of the machine; ``form`` is before, after or alone.

        With ``last``, the state is the last line of its run (the second form): the signals wait from right before its
        write, after its commands have run, and the caller lets them go once it has given the handlers back.
        """
        unread: list[str] = []

        def answer(key: str, value: str, failure: str | None) -> str:
            if failure is not None:
                unread.append(_plain(f"{key} {failure}"))
                return f"{key} {UNREAD}{_plain(failure)}"
            return key + value if not value or value.startswith("\n") else f"{key} {value}"

        commit, failure = _command(*GIT, "rev-parse", "HEAD")
        lines = [f"state {label}", answer(COMMIT, commit, failure)]
        # git quotes a name with a control character in this form; each line is made plain all the same, below.
        status, failure = _command(*GIT, "status", "--porcelain", "--untracked-files=all", errors_matter=True)
        lines.append(answer(STATUS, "empty" if not status else "NOT EMPTY\n" + status, failure))
        hidden, failure = _hidden()
        lines.append(answer(HIDDEN, "none" if not hidden else "\n" + "\n".join(hidden), failure))
        lines.append(f"{PYTHON} {sys.executable} {sys.version.split()[0]}")
        packages, failure = _command(
            sys.executable, "-m", "pip", "list", extra={"PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1"}
        )
        lines.append(answer(PIP, "\n" + packages if packages else "", failure))
        lines.append(f"{TAKEN_OUT if form != 'alone' else SET_HERE} {_names(unset)}")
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
            where = ELSEWHERE if form != "alone" else ELSEWHERE_ALONE
        lines.append(f"{DIRECTORY} {_plain(str(temporary))}{where}")
        files = _configuration_files(temporary)
        lines.append(f"{FILES} {_names(files)}")
        space, failure = _command("df", "-h", str(temporary))
        lines.append(answer(f"{DF} {_plain(str(temporary))}:", "\n" + space if space else "", failure))
        try:
            kills, failure = str(_kills()), None
        except (OSError, ValueError) as error:
            kills, failure = "", f"/proc/vmstat could not be read: {error}"
        lines.append(answer(KILLS, kills, failure))
        directories = _directories(temporary)
        lines.append(f"{DIRECTORIES} {_names(directories)}")
        processes = _processes()
        lines.append(PROCESSES + (" none" if not processes else "\n" + "\n".join(processes)))
        text = "\n    ".join(_plain(part) for value in lines for part in value.split("\n"))
        if last:
            signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
        self.write(text)
        clean = None if any(item.startswith((STATUS, HIDDEN)) for item in unread) else not status and not hidden
        tree = "not read" if clean is None else "clean" if clean else "NOT CLEAN"
        shown = f"{_utc(time.time())} state {_plain(label)}: {_plain(lines[1])}; tree {tree}"
        elsewhere = str(temporary) if where.startswith(" (not") else ""
        return State(
            clean, files, directories, processes, elsewhere, unread, shutil.which(SETPRIV) is not None, shown
        )


def _command(*command: str, extra: dict[str, str] | None = None, errors_matter: bool = False) -> tuple[str, str | None]:
    """The answer of a command of the state, or how it failed.

    It runs in a process group of its own, so that a signal to the group of the script does not end it, and through
    ``setpriv --pdeathsig KILL`` of util-linux, which the thread that waits for it starts, so that it ends when the
    script ends; a command that has not ended within LIMIT seconds is ended with its whole process group.
    """
    shown = shlex.join(command)
    try:
        process = subprocess.Popen(
            [SETPRIV, "--pdeathsig", "KILL", "--", *command], cwd=REPO, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
            env={**os.environ, **(extra or {})}, process_group=0,
        )
    except OSError as error:
        return "", f"`{shown}` could not be started through {SETPRIV} (util-linux): {error}"
    try:
        stdout, stderr = process.communicate(timeout=LIMIT)
    except subprocess.TimeoutExpired:
        _end_group(process)
        return "", f"`{shown}` did not end within {LIMIT} s"
    first = next((line for line in stderr.splitlines() if line.strip()), "")
    if process.returncode < 0:
        return "", f"`{shown}` was ended by signal {-process.returncode}"
    if process.returncode > 0:
        return "", f"`{shown}` ended with exit code {process.returncode}" + (f": {first}" if first else "")
    if errors_matter and first:
        return "", f"`{shown}` wrote to its error output: {first}"
    return stdout.strip("\n"), None


def _end_group(process: subprocess.Popen) -> None:
    """End a command that has not ended within its limit with its whole process group, and wait for it at most
    AFTER_KILL seconds more, in this thread: a process that it started in a session of its own can hold its output,
    which is then given up, and a process that does not end is left."""
    try:
        os.killpg(process.pid, signal.SIGKILL)  # the command leads its group: what it started goes with it
    except OSError:
        pass
    deadline = time.monotonic() + AFTER_KILL
    try:
        process.communicate(timeout=AFTER_KILL)
    except subprocess.TimeoutExpired:
        for pipe in (process.stdout, process.stderr):
            try:
                if pipe is not None:
                    pipe.close()
            except OSError:
                pass
        try:
            process.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass


def _hidden(command=None) -> tuple[list[str], str | None]:
    """The files that git status does not show, each on a line of its own.

    The files that are tracked and marked assume-unchanged or skip-worktree, and the untracked files that git
    ignores, by whatever .gitignore, exclude file or ignore file, but those below a __pycache__/ directory and below
    src/pytest_waves.egg-info/, which Python and ``pip install -e .`` make.  A directory that git names as one entry
    (one that git ignores, empty or not, and an untracked one all of whose content git ignores) counts as a whole,
    so that it passes only as a __pycache__/ directory or src/pytest_waves.egg-info/ itself.  ``command`` runs a
    command and gives its answer or how it failed (_command, by default).
    """
    command = command or _command
    listed, failure = command(*GIT, "ls-files", "-v", "-z")
    if failure is not None:
        return [], failure
    marked = [
        f"{entry[:1]} {_plain(entry[2:])}"
        for entry in listed.split("\0") if entry and (entry[:1].islower() or entry[:1] == "S")
    ]
    ignored, failure = command(*GIT, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory")
    if failure is not None:
        return [], failure
    kept = sorted(path for path in ignored.split("\0") if path and not _made_by_python(path))
    return marked + [f"ignored {_plain(path)}" for path in kept], None


def _made_by_python(path: str) -> bool:
    """Whether a path lies below a __pycache__/ directory or below src/pytest_waves.egg-info/."""
    return "__pycache__" in path.split("/")[:-1] or path.startswith("src/pytest_waves.egg-info/")


def _names(names: list[str]) -> str:
    """A list of names in a value of the record, each made plain by itself."""
    return ", ".join(_plain(name) for name in names) or "none"


def _hindrances(state: State) -> list[str]:
    """Why a part may not start in this state."""
    return [
        reason
        for reason, holds in (
            ("the tree is not clean", state.clean is False),
            ("a file that pytest would read as its configuration: " + _names(state.files), bool(state.files)),
            ("a directory of a check: " + _names(state.directories), bool(state.directories)),
            (
                "a process of a check, of its runs or of tests/mutation_part.py: "
                + ", ".join(line.split()[0] for line in state.processes),
                bool(state.processes),
            ),
            (f"the temporary directory of the system is {_plain(state.elsewhere)}, not /tmp", bool(state.elsewhere)),
            (f"{SETPRIV} of util-linux, with which every command of the state runs, is not on the PATH",
             not state.setpriv),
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


class _Ending:
    """How a run of the script ends when it does not end by itself: the handlers of a signal and ``fail`` share it.

    A run is ended once: whichever starts first, a handler or ``fail``, ends it, and the other does nothing, so that
    a record gets one state after at most.  Neither takes a sample or anything out of the queue of the lines of the
    check, since the main thread may hold their locks at the moment of a signal, and neither waits for the output.
    """

    def __init__(self, writer: _Writer, unset: list[str], temporary: Path) -> None:
        self.writer = writer
        self.unset = unset
        self.temporary = temporary
        #: What the samples of the last run showed, held back for a moment: the check lists the failing tests of an
        #: entry right after its line, and they come first.
        self.pending: list[str] = []
        #: From the command: line on.
        self.started = False
        #: From the command: line until the check has ended.
        self.running = False
        #: A signal that came after the check had ended and before its state after was written.
        self.late: list[int] = []
        self._once = threading.Lock()
        self._taker: int | None = None

    def _take(self) -> bool:
        """Whether this thread ends the run: the first that asks does, and the record is then its alone."""
        if not self._once.acquire(blocking=False):
            return False
        self._taker = threading.get_ident()
        self.writer.quiet = True
        self.writer.owner = self._taker
        return True

    def wait_if_taken(self) -> None:
        """Wait for ever where another thread ends the run: it exits the process."""
        if self._once.locked() and self._taker != threading.get_ident():
            threading.Event().wait()

    def early(self, number: int, _frame: object) -> None:
        """A signal from the header of the run until its command: line: there is nothing to end."""
        if not self._take():
            return
        try:
            self.writer.write(f"cut off by signal {number}")
        except BaseException:
            pass
        finally:
            os._exit(128 + number)

    def cut_off(self, number: int, _frame: object) -> None:
        """A signal while the check runs: write what is held and the signal, end the part, write the state after."""
        # A stop often signals the process group after the process (GNU timeout does): the run is ended once, and a
        # second signal that comes meanwhile is passed over.
        if not self._take():
            return
        try:
            for text in [*self.pending[-1:], f"cut off by signal {number}"]:
                try:
                    self.writer.write(text)
                except BaseException:  # each write goes on past any failure, and the processes are ended
                    pass
            _ending_processes()
            try:
                self.writer.state("after the part was cut off", self.unset, self.temporary, "after")
            except BaseException:  # the record or the state fails: the second form writes the state
                pass
        finally:
            os._exit(128 + number)

    def note(self, number: int, _frame: object) -> None:
        """A signal after the check has ended: the state after is written all the same, and then the script exits."""
        if not self.late:
            self.late.append(number)

    def fail(self, reason: str, details: str = "", *, in_state_after: bool = False) -> None:
        """The script itself failed: end the part while the check runs, say what failed, and exit with 3.

        The record gets the "this run" line that is held, the line that says what failed and, from the command: line
        on, the state after, unless the failure came in that state; the output gets the line, and the details (a
        traceback) in the error output, as far as they can take them at once.
        """
        if not self._take():
            # Another thread ends the run and exits the process: this one waits for that, and never goes on as if
            # the check had ended, which would keep the other from ending the processes of the part.
            self.wait_if_taken()
            return
        try:
            # The held line first, as the handler writes it: the main thread may go on to take it meanwhile, and its
            # write would be left out, since the record is this thread's now.  Each write goes on past any failure.
            for text in self.pending[-1:]:
                try:
                    self.writer.write(text)
                except BaseException:
                    pass
            if self.running:
                _ending_processes()
            try:
                self.writer.write(f"tests/mutation_part.py failed: {_plain(reason)}")
            except BaseException:
                pass
            if self.started and not in_state_after:
                try:
                    self.writer.state("after the script failed", self.unset, self.temporary, "after")
                except BaseException:  # the record or the state fails as well: it stays without a state after
                    pass
            try:
                _say(f"tests/mutation_part.py failed: {reason}")
                if details:
                    _say(details.rstrip("\n"), descriptor=2)
            except BaseException:
                pass
        finally:
            os._exit(FAILED)


def _part(writer: _Writer, arguments: list[str], ending: _Ending, give_back) -> int:
    command = [sys.executable, str(CHECK), *arguments]
    pending = ending.pending
    # A process of the part whose parent ends, as a run of the tests when the check ends, then stays below this one.
    _subreaper()
    writer.write("command: " + shlex.join(command), show=True)
    # From the command: line on, a signal ends the part (cut_off).
    ending.started = ending.running = True
    for number in SIGNALS:
        signal.signal(number, ending.cut_off)
    lines: queue.Queue[str | None | BaseException] = queue.Queue()
    done = threading.Event()
    sampler: threading.Thread | None = None
    code = None
    # From the command: line until the check has ended, whatever fails ends the part (fail).
    try:
        samples = _Samples(writer, ending.temporary)
        start = samples.take()
        check = subprocess.Popen(
            command, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace"
        )

        def sample() -> None:
            following = time.monotonic() + INTERVAL
            try:
                while not done.wait(max(0.0, following - time.monotonic())):
                    samples.take()
                    following += INTERVAL
                    if following < time.monotonic():  # the machine stood still: the gap shows in the record
                        following = time.monotonic() + INTERVAL
            except RecordError as error:
                ending.fail(f"the record cannot be written: {error}")
            except BaseException as error:  # a sample that cannot be taken: the part is not watched any more
                ending.fail(f"a sample cannot be taken: {error!r}", traceback.format_exc())

        def read() -> None:
            try:
                assert check.stdout is not None
                for line in check.stdout:
                    lines.put(line)
                lines.put(None)
            except BaseException as error:  # raised by the main thread, after every line that this thread read
                lines.put(error)

        sampler = threading.Thread(target=sample, daemon=True)
        sampler.start()
        threading.Thread(target=read, daemon=True).start()
        while True:
            try:
                line = lines.get() if not pending else lines.get(timeout=1)
            except queue.Empty:
                line = ""
            if isinstance(line, BaseException):
                raise line
            if pending and not (line or "").startswith(" " * 12):
                # Written, then taken off: a signal or a failure that comes in between writes it once more, which
                # tests/mutation_records.py reads as none, where taking it off first could lose it.
                writer.write(pending[-1], show=True)
                pending.pop()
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
        ending.fail(f"the record cannot be written: {error}")
    except BaseException as error:  # a failure of the script while the check runs, also one of the reading thread
        ending.fail(repr(error), traceback.format_exc())
    # The check has ended.  Until its state after is written, a signal ends nothing and writes no state: it is noted,
    # and the script exits with 128 + N afterwards; a failure ends no process (what the part left stays for the
    # state after, as at a normal end).
    for number in SIGNALS:
        signal.signal(number, ending.note)
    ending.running = False
    done.set()
    if sampler is not None:
        sampler.join()  # a failure that the sampling thread is ending exits the process meanwhile
    ending.wait_if_taken()
    assert code is not None
    try:
        writer.write(f"exit code: {code}", show=True)
        if code not in (0, 1):
            how = f"by signal {-code}" if code < 0 else f"with exit code {code}"
            writer.write(f"the check ended otherwise, {how}: tests/mutation_part.py exits with {OTHERWISE}", show=True)
    except RecordError as error:
        ending.fail(f"the record cannot be written: {error}")
    except BaseException as error:
        ending.fail(repr(error), traceback.format_exc())
    try:
        _say(writer.state("after", ending.unset, ending.temporary, "after").shown)
    except RecordError as error:
        ending.fail(f"the record cannot be written: {error}", in_state_after=True)
    except BaseException as error:
        ending.fail(repr(error), traceback.format_exc(), in_state_after=True)
    # The signals wait while the handlers are given back, so that a signal noted until then gets its line, and one
    # that comes afterwards ends the script after it, as it ends any Python.
    late: list[int] = []
    signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
    try:
        give_back()
        late = ending.late[:1]
        if late:
            try:
                writer.write(f"signal {late[0]} came after the end of the check: tests/mutation_part.py exits with "
                             f"{128 + late[0]}", show=True)
            except RecordError:
                pass
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)
    if late:
        return 128 + late[0]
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
        f"configuration files: {_names(list(sample.files))}"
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
        f"temporary directory at least {space} MB free, configuration files: {_names(files)}"
    )
    holds = (
        space < LEAST_SPACE,
        memory < LEAST_MEMORY,
        kills > 0,
        load >= MOST_LOAD,
        gap > LONGEST_GAP,
        any(0 <= first.clock - moment < AFTER_GAP for moment in resumed),
    )
    reasons = [FILE_REASON.format(_names(files))] if files else []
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
    environment may hold any bytes.  A process that is ending has given both back already, and is read without them:
    what it started still names it as its parent, by which _family finds it.
    """
    found = {}
    for directory in Path("/proc").iterdir():
        if not directory.name.isdigit():
            continue
        try:
            fields = (directory / "stat").read_bytes().rsplit(b")", 1)[1].split()
            parent, state = int(fields[1]), fields[0].decode("ascii", "replace")
            arguments = (directory / "cmdline").read_bytes().decode(errors="replace").split("\0")
            try:
                environment = (directory / "environ").read_bytes().split(b"\0")
            except ProcessLookupError:  # it is ending; an older Linux gives nothing here, and no error
                environment = []
        except (OSError, IndexError, ValueError):  # it has ended, or it is another user's
            continue
        own = next((value[7:].decode(errors="replace") for value in environment if value.startswith(b"TMPDIR=")), "")
        found[int(directory.name)] = (parent, state, arguments, own)
    return found


def _runs_a_script(arguments: list[str]) -> bool:
    """Whether the arguments are those of a Python that runs one of the scripts of a check, its helper among them.

    The script is the first argument that is no option; ``-c``, ``-m`` and ``-`` run none.
    """
    if not arguments or re.fullmatch(r"python(?:\d+(?:\.\d+)*[a-z]*)?", Path(arguments[0]).name) is None:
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
        return Path(argument).name in (CHECK.name, SCRIPT.name, SWEEP, HELPER)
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


def _ending_processes() -> None:
    """_end_processes for a handler or a failure, which go on with the record whatever happens here."""
    try:
        _end_processes()
    except BaseException:
        pass


def _utc(moment: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
