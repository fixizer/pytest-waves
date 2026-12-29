#!/usr/bin/env python3
"""Run a full mutation check on several machines at the same time, each with a list of its own.

Usage, on the PC of the check, in CHECK/clone and with the Python of CHECK/env
    python -B tests/mutation_machines.py FILE start [--dealt-with] [MACHINE ...]
    python -B tests/mutation_machines.py FILE look [--wait [MINUTES]]
    python -B tests/mutation_machines.py FILE stop [MACHINE ...]
    python -B tests/mutation_machines.py FILE add MACHINE RECORD ENVIRONMENT ARGUMENT ...
    python -B tests/mutation_machines.py FILE dealt MACHINE
    python -B tests/mutation_machines.py FILE replace MACHINE RECORD
    Exit codes: 0 when it is done, for look when every list has run to its
    end, nothing is to be done and tests/mutation_records.py ends with 0; 1,
    for look alone, when nothing is to be done and the check goes on or has
    not passed; 2 for a command line or a FILE that is not understood, or for
    the FILE of another check; 3 when something is to be done, or when a
    machine did not do what it was told; 4, for look alone, for records that
    cannot be read; 5 for a failure of this script.

Section 6 of docs/design/pytest-waves-architecture-plan.md gives the rules of
a full check.  Every machine runs its list by itself, one part after another:
nothing of it depends on the PC, on ssh or on the session that started it.
The PC starts the lists, gathers the records and says what is to be done.

FILE is a TOML file outside of the repository, since it holds addresses:

    check = "/root/check"         # the directory CHECK, the same path on every
                                  # machine, and not below /tmp
    commit = "0123..."            # the commit of the check, in full
    tests = 2444                  # the tests of the suite at that commit
    parts = 183                   # into how many parts the list is split

    [machine.pc]                  # the PC: the first machine, and the only one
                                  # without ssh
    options = "--nice -10 --cores 16-31"
    workers = 8
    share = 115                   # how many of the parts it gets
    quiet = 30                    # after so many minutes without a line of the
                                  # check look names the part
    second = "env-xdist-3.8.0"    # its environment with pytest-xdist 3.8.0

    [machine.board-1]
    ssh = "ssh -o BatchMode=yes root@192.0.2.1"
    options = "--nice -10 --cores 0-7"
    workers = 4
    share = 23
    quiet = 90

The shares add up to "parts", that of a machine that is gone included.
"options" are --nice and --cores of tests/mutation_part.py, and no others.  The
PC alone has a "second", and always one; an empty one is for a trial without
pytest-xdist 3.8.0.  "entries" beside it is for a trial with a narrowed list: it
names the entries, one at least, that run with pytest-xdist 3.8.0 in place of
the two of plan section 6 whose effect depends on its version.  A machine with
"gone = true" is gone for good (below).  None is called replaced or lock, which
gathered/ has for itself.

CHECK holds, on every machine, clone/ and env/, and from the first start on
    list.txt    "commit COMMIT", and a line for each run of the script of a
                part: RECORD ENVIRONMENT ARGUMENT ..., quoted as for a shell
    records/    the records
    output/     what each run printed, which is all there is of one that left
                no record
    readings/   what tests/mutation_records.py printed before each run
    queue.log   what the queue of the list did, and why it stopped
    queue.lock  which the queue holds while it runs
    stop        there when the machine was told to stop
and on the PC gathered/ besides: a directory for each machine with copies of
its records; replaced/ with the copies that replace took out of their place;
state.json with the versions of the check, the words given, what the last look
found on each machine and what it told, and the entries of the lines SURVIVED
and BROKEN that were cut or that no copy holds any more; and
mutation-records-output.txt with all that tests/mutation_records.py said then.

The list of a machine.  The first start writes it: the parts that the machine
gets, those with an entry of scheduler.py first, and on the machine with a
second environment the entries of the versions with that one, whose effect
depends on the version of pytest-xdist (VERSIONS).  Whatever has to run again,
by name or with pytest-xdist 3.8.0, is a further line with a record of its own:
add writes one, for example with the arguments
    add board-1 by-name-1.txt env --part 1/1 'the name of an entry'
Each word of the line has to select one entry: a name without its quotes selects
hundreds, which would run for days.  A line without a name is a part of the
check, as FILE splits its list.  add says which entries the line selects.  A
line that is not wanted is taken out of list.txt by hand while no queue runs.
A line whose record exists has run, or has begun to, and does not run again.  A
start is refused when a list lies there that is of another commit or lacks a
line that this check gives the machine, when records lie there without a list,
and when none does although the PC has copies of its records, as when its disk
is another one: every part would run again.

The queue runs the lines one after another, in a session and a process group of
its own; a SIGTERM to that group (look gives the command where something hangs)
ends a part as tests/mutation_part.py says, and reaches every process of it.
Before each run it reads the records of its machine.  It starts nothing more by
itself when they name something to be dealt with before the next part, when they
cannot be read, when a run ended with another exit code than 0 and 1 or without
a record, when the clone is not at the commit of the check, when a line of the
list is not understood or a record name stands there twice, and when the
machine was told to stop.  An entry that runs again by name, a line that does
not count and a survivor stop nothing.

stop tells the machines named, or all, to start nothing more.  A part that runs
goes on to its end.

start starts the queues again, of the machines named or of all.  First of all
it takes back a command to stop, so one that comes while the machines are
compared holds.  Where the queue runs, nothing else happens.  It starts nothing
where a queue got a signal and has not ended yet, where a part runs whose queue
is gone, or a check whose script is gone, nor where something is named that
--dealt-with was not given for.  With that word, for one machine at a time,
whoever starts it says that what the last look told of the machine has been
dealt with.  It holds for as long as that stays named, but never for a run
without its state after, which the --state form writes at once.  The word that
dealt gives (below) is none for a start.
What the last part of a machine left, such as a directory of a check, stays
named after it was removed, since no later state of the machine shows that it is
gone.  Then start --dealt-with is given although the list has nothing left: its
queue ends at once, and look ends with exit code 0 only after that.
Before the first start all machines are compared, and none starts when one does
not answer or is not as it has to be: the clone at the commit with a clean
tree, as tests/mutation_part.py reads it, a list whose every entry applies once
and compiles, the same version of Python and the same pip list everywhere, in
the second environment but for pytest-xdist 3.8.0, /proc/locks showing the locks
of its file system, by which it is told what runs, and clocks that agree within
10 seconds.  The versions are kept on the PC.  A later start compares only the
machines that it starts, with these versions and with the clock of the PC, and
one that is not as it has to be keeps only itself from starting.  When the PC
was down since, its own clock first has to agree with that of one other machine
that answers.

look changes nothing on a machine but gathered/ on the PC.  It gathers the lists
and the records and says of each machine which part runs, since when, when its
check last wrote a line, how far the list is and what stopped it; then what is
to be done, and what tests/mutation_records.py says over the records of all
machines together, but for the record of a part that runs, which has no state
after yet.  It tells
  * first of all, a machine whose clock differs from that of the PC by more than
    10 seconds: what is written while a clock is wrong stands in the records
  * a machine that does not answer; its part counts as one that runs
  * a machine that answers with the list of another one, as when FILE has the
    wrong command of ssh for it; nothing of it is gathered
  * a queue that stopped before the end of its list; but only that it is to be
    started after that, where something to be dealt with before the next part is
    to be reported to the user, or where on its machine a part has too many
    marks or a check runs on without its script (all below)
  * a list that is of another commit, or lacks a line that this check gives the
    machine, or that is gone although the PC has copies of its records
  * a line of a list whose record holds no run that started its check, until a
    later line has the same environment and the same arguments but for --workers
  * a part whose check has written no line, or a queue that has started no part,
    for as long as FILE says
  * a part more than half of whose entries have a line that is marked "DOES NOT
    COUNT", unless the machine was started again since: stop that machine, and
    report it to the user; it is started after that, or dealt is given for it
  * a check that runs on although its script is gone.  Its state after is written
    once it has ended, so the look does not ask for that before
  * what is to be dealt with before the next part.  When it is to be reported to
    the user, the other machines are to be stopped at once
  * the entries that are to run again by name, until a line that has not run yet
    selects them with the versions of the check, or one that is to be written
    again since its record holds no run
  * the entries of the versions, and those with a line SURVIVED or BROKEN, also
    one that was cut or stood in a record that was replaced or could not be
    read, until a run with pytest-xdist 3.8.0 has a line of them that only this
    version keeps from counting, or a line that has not run yet selects them with
    it.  Where such a line does not say any more whose it is, the line itself is
    told.  Every look that can read the records names the entries of a line that
    was cut or that no copy holds any more, for the report to the user.
    A run of theirs that did not start, was cut off or had a control that failed
    is named besides, and the one line that look gives as an example then serves
    for that run and for all its entries
  * to be reported to the user: a line SURVIVED or BROKEN with 3.8.0,
    unless one of the entry counts with the versions of the check, and an entry
    of which a second line with 3.8.0 meets the rule of the five tests
  * an entry that keeps the check from passing and that no rule sends back any
    more: one that survived its run again, with its lines with 3.8.0, or one
    whose lines differ, for example
  * once no list has anything left and nothing else is to be done, a part of
    which no run counts as one, or none of whose entries has a line that counts,
    which then runs again as a whole, and the other entries of which no line
    counts
  * a record that its machine has lost, or that lost lines there (below); while
    its copy waits for the run again, nothing that it shows is to be done but a
    report to the user.
--wait looks every minute and answers at once when it has something to tell of
which the look before did not, or when nothing runs on any machine, and after so
many minutes (100, and not more) at the latest.  Before its end it tells of a
machine that does not answer only when two looks in a row found it so.  Whoever
starts it in the background gives it a longer limit than those minutes.

dealt says without a start that what the last look told of a machine is dealt
with, and only look goes by it.  It is given on the word of the user alone, for
what is reported to them, and on a machine that is gone for good for everything
that is named of it.  It holds neither for records that cannot be read, since no
verdict of any machine is told before they are taken away, nor for what goes
into the list of another machine.

A copy on the PC is replaced only by a record that begins with what the copy
holds.  A machine that lost its power can leave a shorter record, a damaged one,
or none.  A copy with its state after then stays, and when its line has run
again, the new record is kept beside it as RECORD~2.  A copy without one gives
way to the record of the machine by the command replace, once that has its state
after or its line has run again; the command keeps the old copy in
gathered/replaced/ and prints every line SURVIVED, BROKEN or STALE that only the
old copy holds, which is to be reported to the user.
A record that cannot be read is taken out of records/ on its machine by hand,
and its copy out of the directory of the machine in gathered/ when look says
that it cannot be read either.  What is taken out goes into gathered/replaced/,
where look does not read it, each file with a name of its own.  Its lines
SURVIVED, BROKEN and STALE, which are told with it, are reported to the user.
Its line has no record then, and runs again at the next start.  All such records
of a machine are named at once, by look and by a start that is refused for them.

A machine that is gone for good, on the word of the user, gets "gone = true" in
FILE.  Its copies are then read with the others, also the one without a state
after, and look names what goes into the lists of the others by hand: the lines
of its list that have no copy here, or whose copy shows no run that started its
check or a control that failed, unless another line, a later one where it is of
the same list, has the same environment and the same arguments but for
--workers; and by name every entry without a line that counts of another part
whose copy has no state after, unless a line that has not run yet selects it.
Its list is the last one of this check that a look has found there, with every
line that this check gives the machine, also when no look has reached it.  A
line on another machine that is gone as well counts only when it has run there.

No output has an address or a host name: what ssh says is not passed on.
"""
from __future__ import annotations

import base64
import contextlib
import fcntl
import functools
import itertools
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

DONE, GOES_ON, REFUSED, TO_BE_DONE, UNREADABLE, FAILED = range(6)

#: The entries whose effect depends on the version of pytest-xdist: they run with 3.8.0 as well (plan section 6).
VERSIONS = (
    "worker ends with the configuration error itself",
    "worker writes the configuration error into the channel and ends with it as well",
)
#: The lowest supported version of pytest-xdist, that of the second environment.
LOWEST = "3.8.0"
#: The seconds that a command on a machine may take, and those that a start waits there for a queue that is about to end.
LIMIT = 300
ENDS = 120
#: By how many seconds a clock may be off: the lines of an entry on two machines are ordered by their times.
CLOCKS = 10
#: The seconds between two looks of --wait, and the minutes after which it answers at the latest.
EVERY = 60
LONGEST_WAIT = 100
#: The name of a record in a list.
RECORD = re.compile(r"[A-Za-z0-9][\w.-]*\.txt")
#: The two parts of what tests/mutation_records.py says is to be dealt with, and what names a run without a state after.
WITH_REPORT, WITHOUT = "  with a report to the user:", "  without one:"
NO_STATE = ": no state after: write it before anything else"
#: What stands before each line of a record that cannot be read which nothing shows once it is taken away.
HELD = " holds this line, report it to the user: "
#: What a queue writes when it gets a signal, after which it ends with its part, and what a start writes that takes back a
#: command to stop from a queue that runs.
SIGNAL, TAKEN_BACK = "the queue ends with its part: signal ", "the command to stop is taken back: the queue goes on"
#: A time as tests/mutation_part.py and this script write it.
TIME = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"
#: The lines of a record that this script reads by itself: the first of a run, those of the check, and what ends a run.
FIRST = re.compile(rf"({TIME}) tests/mutation_part\.py, form \d+, (a part|a state alone): ")
OF_THE_CHECK = re.compile(rf"({TIME}) \| (.*)")
OF_AN_ENTRY = re.compile(r"(killed|SURVIVED|STALE|BROKEN) +(.+)")
#: One of the check that is reported to the user, and what stands for a hole that a machine which went down has left in its record:
#: that can cover what stands before the verdict, or what stands behind it.
HOLE = "\ufffd"
TO_REPORT = re.compile(rf"(?:{TIME} \| |.*{HOLE}[\dTZ:-]* ?\|? ?)(SURVIVED|BROKEN|STALE)(?: +|(?={HOLE}))(.*)")
OF_THE_CONTROL = re.compile(r"(ok|FAILED) +control \(no change\): (?:(\d+) tests passed$)?")
CUT_OFF = "cut off by signal "
#: What tests/mutation_part.py writes behind a line that was cut, when it goes on in the record.
CUT_HERE = " <<the line was cut here>>"
END = re.compile(rf"{TIME} ({CUT_OFF}|exit code: |tests/mutation_part\.py failed: )")


# On a machine: the queue of its list, and what the PC asks for.  The PC sends this file there as the program.


class Stop(Exception):
    """The machine starts nothing more by itself, and why."""


def _log(check: Path, text: str) -> None:
    """Write one line, since the look reads the last one: what git says, for example, can have several."""
    line = " / ".join(piece.strip() for piece in text.splitlines() if piece.strip())
    with open(check / "queue.log", "ab+") as log:
        if log.tell():
            log.seek(-1, os.SEEK_END)
            if log.read(1) != b"\n":  # a full disk, or a machine that went down, has cut the last line
                log.write(b"\n")
        log.write(f"{_now()} {line}\n".encode())


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _write(file: Path, data: bytes) -> None:
    """Write a file whole or not at all, also when the machine goes down."""
    beside = file.with_name(file.name + ".new")
    with open(beside, "wb") as new:
        new.write(data)
        new.flush()
        os.fsync(new.fileno())
    beside.replace(file)


def _lines(check: Path) -> list[list[str]]:
    """The lines of the list, each as its words: the record, the environment and the arguments of the check."""
    lines, names = [], set()
    for text in (check / "list.txt").read_text(encoding="utf-8").splitlines()[1:]:
        try:
            words = shlex.split(text)
        except ValueError:
            words = []
        if not text.strip():
            continue
        if len(words) < 3 or RECORD.fullmatch(words[0]) is None or not (check / words[1] / "bin/python").exists():
            raise Stop(f"a line of its list is not understood: {text}")
        if words[0] in names:
            raise Stop(f"a record name stands twice in its list: {words[0]}")
        names.add(words[0])
        lines.append(words)
    return lines


def _locked(paths: list[Path]) -> dict[Path, int]:
    """The files on which a process holds a lock, and which one.  /proc/locks shows it: to try a lock takes it for a moment."""
    held = {}
    for line in Path("/proc/locks").read_text(encoding="ascii", errors="replace").splitlines():
        words = line.split()
        if len(words) > 5 and words[1] == "FLOCK":  # one that waits for a lock has "->" there
            held[words[5]] = int(words[4])
    found = {}
    for path in paths:
        with contextlib.suppress(FileNotFoundError):
            status = path.stat()
            file = f"{os.major(status.st_dev):02x}:{os.minor(status.st_dev):02x}:{status.st_ino}"
            if file in held:
                found[path] = held[file]
    return found


def _runs(check: Path) -> tuple[bool, list[Path], list[Path]]:
    """Whether the queue runs, the records, and those of them that a run is writing.

    The records are listed first and the locks looked up then, so that a record that is not locked is one that has
    ended; whoever reads them does so after that.
    """
    records = sorted((check / "records").glob("*.txt"))
    locked = _locked([check / "queue.lock", *records])
    return check / "queue.lock" in locked, records, [path for path in locked if path != check / "queue.lock"]


def _read(check: Path, tests: int, records: list[Path], keep: Path | None = None) -> tuple[int, str]:
    """What tests/mutation_records.py says of the records; the file ``keep`` gets what it printed, whatever that is."""
    try:
        run = subprocess.run(
            [str(check / "env/bin/python"), "-B", "tests/mutation_records.py", "--tests", str(tests), *map(str, records)],
            cwd=check / "clone", stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=LIMIT,
        )
    except subprocess.TimeoutExpired:
        raise Stop(f"the records cannot be read: tests/mutation_records.py did not end within {LIMIT} s") from None
    if keep is not None:
        keep.write_text(run.stdout + run.stderr, encoding="utf-8")
    if run.returncode not in (0, 1) or not run.stdout:
        text = (run.stdout + run.stderr).strip()[-600:] or "no output"
        raise Stop(f"the records cannot be read: {text}{_besides(check, records, text)}")
    return run.returncode, run.stdout


def _besides(check: Path, records: list[Path], text: str) -> str:
    """What this text of tests/mutation_records.py leaves out, since it names one reason alone: every other record that cannot be
    read, and what each of them holds for the user, since all of them are taken out at once."""
    sys.path.insert(0, str(check / "clone/tests"))
    try:
        import mutation_records
    except Exception:  # the script itself does not run, which the text says
        return ""
    others = held = ""
    for record in records:
        try:
            mutation_records._runs(record, 1, [])
        except Exception as error:  # Unreadable, or one that the script does not foresee and that names no record
            if f"cannot read: {error}" not in text:
                others += f"; cannot read: {error if str(record) in str(error) else f'{record}: {error!r}'}"
            held += "".join(f"; {record.name}{HELD}{line}" for line in _to_report(record.read_bytes()))
    return others + held


def _to_report(data: bytes) -> list[str]:
    """The lines of a record that are reported to the user, since nothing shows them once it is not read any more.  One that was
    cut has a hole at its end."""
    text = data.decode(errors="replace") + ("" if data.endswith(b"\n") else CUT_HERE)
    return [line for line in re.sub(rf"(?:[\0{HOLE}]|{CUT_HERE})+", HOLE, text).splitlines() if TO_REPORT.match(line)]


def _named(out: str) -> tuple[list[str], list[str]]:
    """What tests/mutation_records.py names before the next part starts: with a report to the user, and without one."""
    found: dict[str, list[str]] = {}
    into: list[str] | None = None
    for line in out.splitlines():
        if line in (WITH_REPORT, WITHOUT):
            into = found[line] = []
        elif into is not None and line.startswith("    "):
            into.append(line.strip())
        else:
            into = None
    if len(found) != 2 or not all(found.values()):
        raise Stop("the records cannot be read: the output of tests/mutation_records.py is not what this script reads")
    report, rest = ([text for text in found[key] if text != "none"] for key in (WITH_REPORT, WITHOUT))
    return report, rest


def _named_here(check: Path, tests: int, *, keep: bool = False) -> tuple[list[str], list[str]]:
    """What the records of this machine name, each by its record alone, without a path."""
    _, records, running = _runs(check)
    records = [record for record in records if record not in running]
    if not records:
        return [], []
    file = None
    if keep:
        readings = check / "readings"
        readings.mkdir(exist_ok=True)  # and behind the last of them, since some can have been taken away for a full disk
        file = readings / f"{max((int(path.stem) for path in readings.glob('[0-9]*.txt')), default=0) + 1:04}.txt"
    report, rest = _named(_read(check, tests, records, file)[1])
    here = f"{check / 'records'}/"
    return [text.replace(here, "") for text in report], [text.replace(here, "") for text in rest]


def _hindrances(check: Path, commit: str, tests: int, dealt: set[str]) -> list[str]:
    """Why the next line of the list does not start, or nothing.  ``dealt`` keeps what of it is still named."""
    told = []
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=check / "clone", capture_output=True, text=True, timeout=LIMIT)
    if head.stdout.strip() != commit:
        told.append(f"the clone is not at the commit of the check: {(head.stdout or head.stderr).strip()}")
    try:
        _lines(check)
    except Stop as stop:
        told.append(str(stop))
    try:
        report, rest = _named_here(check, tests, keep=True)
    except Stop as stop:
        told.append(str(stop))
    else:
        dealt &= {*report, *rest}
        if left := [text for text in report + rest if text not in dealt]:
            told.append(f"to be dealt with: {'; '.join(left)}")
    if (check / "stop").exists():  # last: the reading takes a while, in which the command can come or be taken back
        told.insert(0, "told to stop")
    return told


def _queue(check: Path, request: dict) -> int:
    """Run the lines of the list that have no record, one after another."""
    signals: list[int] = []

    def note(number: int, _frame: object) -> None:  # the part gets it as well, ends itself, and is waited for
        signals.append(number)
        with contextlib.suppress(OSError):
            _log(check, f"{SIGNAL}{number}")

    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, note)
    with open(check / "queue.lock", "w", encoding="ascii") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return REFUSED
        try:
            _log(check, f"the queue starts, in process group {os.getpgrp()}")
            dealt, told = set(request["dealt"]), []
            while True:
                named = _hindrances(check, request["commit"], request["tests"], dealt)
                # A signal ends the reading of the records as well, which says nothing of them then.
                told = [f"ended by signal {signals[0]}", *told] if signals else told + named
                if told:
                    raise Stop("; ".join(told))
                line = next((line for line in _lines(check) if not (check / "records" / line[0]).exists()), None)
                if line is None:
                    _log(check, "ended: every line of the list has its record")
                    return DONE
                record, environment, *arguments = line
                _log(check, f"{record} starts")
                with open(check / "output" / record, "ab") as output:
                    size = os.fstat(output.fileno()).st_size
                    part = subprocess.Popen(
                        [str(check / environment / "bin/python"), "tests/mutation_part.py",
                         str(check / "records" / record), *request["options"], *arguments],
                        cwd=check / "clone", stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                    )
                    if signals:  # one that came since they were looked at did not reach the part; a second one changes nothing
                        part.terminate()
                    code = part.wait()
                left = "" if (check / "records" / record).exists() else " and left no record"  # it would start again for ever
                _log(check, f"{record} ended with exit code {code}{left}")
                if code not in (0, 1) or left:
                    said = (check / "output" / record).read_bytes()[size:].decode(errors="replace").strip().splitlines()
                    said = said if len(said) < 5 else [said[0], "...", *said[-3:]]  # the reason can come first, before the usage
                    said = " / ".join(line[:300] for line in said) or "it printed nothing"
                    told.append(f"{record} ended with exit code {code}{left}: {said}")
        except Stop as stop:
            _log(check, f"stopped: {stop}")
        except Exception as error:  # a full disk, for example: whatever it is, nothing more starts
            _log(check, f"stopped: {type(error).__name__}: {error}")
        return TO_BE_DONE


def _part_script(check: Path):
    """tests/mutation_part.py of the clone, whose rules for a clean tree and for a process of a check hold here."""
    sys.path.insert(0, str(check / "clone/tests"))
    import mutation_part

    mutation_part._clean_environment()
    return mutation_part


def _got_a_signal(check: Path) -> bool:
    """Whether the queue that started last has written that it got a signal."""
    log = (check / "queue.log").read_text(encoding="utf-8", errors="replace") if (check / "queue.log").exists() else ""
    return SIGNAL in log.rpartition(" the queue starts, ")[2]


def _here_clock(check: Path, request: dict) -> dict:
    now = time.time()
    return {"time": now, "end": now}


def _here_resume(check: Path, request: dict) -> dict:
    """Take back a command to stop, and say when the queue runs; else say what runs without a queue.

    A command to stop that comes after this, while the machines are compared, holds.  A queue can be about to end when
    it runs no part at this moment, as one that has just seen the command to stop, or since it got a signal.  Which it
    is shows within the time that its part needs to end and that it needs to read its records.
    """
    stop = check / "stop"
    told = stop.exists()
    with contextlib.suppress(FileNotFoundError):
        stop.unlink()
    for _ in range(5 * ENDS):
        running, _, records = _runs(check)
        ends = running and _got_a_signal(check)
        if not running or records and not ends:
            break
        time.sleep(0.2)
    names = [record.name for record in records]
    if ends:
        return {"runs": False, "alone": "its queue got a signal and has not ended yet: start it once it has"}
    if running:
        if told:
            _log(check, TAKEN_BACK)
        return {"runs": True, "told": f"runs already{f', {names[0]} at this moment' if names else ''}"
                                      f"{'; the command to stop is taken back' if told else ''}"}
    if names:
        return {"runs": False, "alone": f"{names[0]} runs, and its queue is gone: end it, or wait for its end"}
    processes = _part_script(check)._processes()
    if processes:
        return {"runs": False, "alone": f"a check runs whose script or queue is gone: {'; '.join(processes)}"}
    return {"runs": False}


def _here_compare(check: Path, request: dict) -> dict:
    """Whether the machine is as it has to be, and its versions."""
    wrong = []

    def answer(*command: str) -> str:
        run = subprocess.run(command, cwd=check / "clone", stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if run.returncode:
            wrong.append(f"{shlex.join(command)} ended with exit code {run.returncode}: "
                         f"{(run.stdout + run.stderr).strip()[-600:]}")
        return run.stdout.strip()

    def versions(environment: str) -> str:
        python = str(check / environment / "bin/python")
        if not Path(python).exists():
            wrong.append(f"no Python in {environment}")
            return ""
        return f"{answer(python, '-V')}\n{answer(python, '-m', 'pip', 'list', '--disable-pip-version-check')}"

    found = {"wrong": wrong, "versions": versions("env")}
    head = answer("git", "rev-parse", "HEAD")
    if head != request["commit"]:
        wrong.append(f"its clone is not at the commit of the check: {head}")
        return found
    part = _part_script(check)
    status, failure = part._command(*part.GIT, "status", "--porcelain", "--untracked-files=all", errors_matter=True)
    hidden, failed = part._hidden()
    if tree := [text for text in (failure, *status.splitlines(), failed, *hidden) if text]:
        wrong.append(f"its tree is not clean: {'; '.join(tree)}")
    with tempfile.NamedTemporaryFile(dir=check) as probe:
        fcntl.flock(probe, fcntl.LOCK_EX)
        if not _locked([Path(probe.name)]):
            wrong.append("/proc/locks does not show the locks of its file system, so nothing would tell what runs there")
    run = subprocess.run(
        [str(check / "env/bin/python"), "-B", "tests/mutation_list.py"], cwd=check / "clone",
        stdin=subprocess.DEVNULL, capture_output=True, text=True,
    )
    if run.returncode:
        wrong.append(f"tests/mutation_list.py ended with exit code {run.returncode}: {(run.stdout + run.stderr)[-600:]}")
    if request["second"]:
        found["second"] = versions(request["second"])
    return found


def _here_start(check: Path, request: dict) -> dict:
    """Write the list, or compare the one that is there, and start the queue."""
    head, file = f"commit {request['commit']}", check / "list.txt"
    if file.exists():
        first, *rest = file.read_text(encoding="utf-8").splitlines() or [""]
        if first != head:
            return {"runs": False, "told": f"refused: a list lies there that is of another check: {first}"}
        following = iter(rest)
        lacks = [line for line in request["list"] if line not in following]
        if lacks:
            return {"runs": False, "told": "refused: the list that lies there has other parts than this check gives the "
                                           f"machine: it lacks, in this order, {lacks[0]}"}
    elif any((check / "records").glob("*.txt")):
        return {"runs": False, "told": "refused: records lie there without a list, which are not those of this check: "
                                       "each check gets a directory of its own"}
    elif request["gathered"]:
        return {"runs": False, "told": "refused: no list lies there, though the PC has copies of its records: every part would "
                                       "run again; the look says what is to be done"}
    else:
        _write(file, "\n".join([head, *request["list"], ""]).encode())
    for name in ("records", "output"):
        (check / name).mkdir(exist_ok=True)
    if told := _hindrances(check, request["commit"], request["tests"], set(request["dealt"])):
        return {"runs": False, "told": f"refused: {'; '.join(told)}"}
    log = check / "queue.log"
    size = log.stat().st_size if log.exists() else 0
    process = subprocess.Popen(
        [str(check / "env/bin/python"), "-I", "-B", str(check / "clone/tests/mutation_machines.py"), "--here", "queue",
         str(check), json.dumps(request)],
        cwd=check / "clone", stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(300):  # until a part starts or the queue has ended
        told = log.read_bytes()[size:].decode(errors="replace").splitlines() if log.exists() else []
        if process.poll() is not None or any(line.endswith(" starts") for line in told):
            break
        time.sleep(0.2)
    runs = process.poll() is None
    if not runs and _runs(check)[0]:  # that of another start, as of one that went on here when the PC gave it up
        return {"runs": True, "told": "runs already: another start came before this one"}
    return {"runs": runs, "ended": bool(told) and " ended: " in told[-1],
            "told": "; ".join(told) or "its queue ended at once, and could not write into queue.log"}


def _here_look(check: Path, request: dict) -> dict:
    """What this machine knows of its list; it changes nothing."""
    began = time.time()
    for _ in range(20):
        queue, records, running = _runs(check)
        data = {record.name: record.read_bytes() for record in records}
        if all(data.values()) or running or not queue:
            break
        time.sleep(0.2)  # a part has just made its record and not taken its lock yet
    holder, group = next(iter(_locked([*running, check / "queue.lock"]).values()), 0), 0
    with contextlib.suppress(ProcessLookupError):  # it has just ended
        group = os.getpgid(holder) if holder > 0 else 0
    log = check / "queue.log"
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.exists() else []
    file = check / "list.txt"
    found = {
        "time": began, "queue": queue, "running": [record.name for record in running],
        "stop": (check / "stop").exists(), "log": re.sub("\0+", HOLE, lines[-1]) if lines else "",
        "report": [], "rest": [], "trouble": [],
        "starts": [line.split()[0] for line in lines if " the queue starts, " in line or line.endswith(f" {TAKEN_BACK}")],
        "group": group,  # of the part that runs, or of the queue
        "list": file.read_text(encoding="utf-8") if file.exists() else "",
        "records": {name: base64.b64encode(content).decode("ascii") for name, content in data.items()},
    }
    try:
        if file.exists():
            _lines(check)
    except Stop as stop:
        found["trouble"].append(str(stop))
    if not queue:  # while it runs, nothing is named but what the word was given for
        with contextlib.suppress(FileNotFoundError):
            if not running and (check / "clone/tests/mutation_part.py").exists():
                found["alone"] = _part_script(check)._processes()
        try:
            found["report"], found["rest"] = _named_here(check, request["tests"])
        except Stop as stop:
            found["unreadable"] = str(stop)
    return found | {"end": time.time()}


def _here_stop(check: Path, request: dict) -> dict:
    (check / "stop").touch()
    told = "starts nothing more" if _runs(check)[0] else "no queue runs there"
    for _ in range(150):  # between two parts: until the queue has seen the command, or the part runs that it was starting
        queue, _, running = _runs(check)
        if running or not queue:
            break
        time.sleep(0.2)
    return {"told": told + (f" after {running[0].name}" if queue and running else "")}


def _here_add(check: Path, request: dict) -> dict:
    """Write a further line into the list."""
    file, line = check / "list.txt", request["line"]
    if not file.exists():
        raise Stop("it has no list yet: start it first")
    lines = _lines(check)
    if line[0] in [known[0] for known in lines] or (check / "records" / line[0]).exists():
        raise Stop(f"the name of the record is taken: {line[0]}")
    written = shlex.join(line)
    if RECORD.fullmatch(line[0]) is None or not (check / line[1] / "bin/python").exists():
        raise Stop(f"the line is not understood: {written}")
    text = file.read_text(encoding="utf-8")
    _write(file, f"{text}{'' if text.endswith(chr(10)) else chr(10)}{written}\n".encode())
    queue, _, _ = _runs(check)
    return {"told": "is in the list" + ("" if queue else ", whose queue does not run: start it")}


HERE: dict[str, Callable[[Path, dict], dict]] = {
    "clock": _here_clock, "resume": _here_resume, "compare": _here_compare, "start": _here_start, "look": _here_look,
    "stop": _here_stop, "add": _here_add,
}


# On the PC.


class Trouble(Exception):
    """A machine does not answer, or does not do what it is told."""


class Machine(NamedTuple):
    name: str
    ssh: list[str]
    options: list[str]
    workers: int
    share: int
    quiet: float
    second: str = ""
    entries: tuple[str, ...] = VERSIONS
    gone: bool = False


class Notice(NamedTuple):
    """Something that a look tells: of which machine, of which kind, and the text by which it is known again."""

    machine: str
    kind: str
    text: str


#: The kinds that ask for nothing, or for something that is named by itself: what is only told.
ONLY_TOLD = ("waits", "verdict", "kept")
#: The kinds for which a word can be given with a start, and without one for a machine that is not gone; and those for which none
#: can be given: a run that another machine still has to make is named until a list has it.
WITH_A_START, WITH_THE_USER, WITHOUT_A_WORD = ("report", "rest"), ("report", "marked", "lowest"), ("unreadable", "moves")


class Check:
    """What FILE says, checked as a whole, and what the PC keeps between two calls."""

    def __init__(self, file: Path) -> None:
        import tomllib

        try:
            told = tomllib.loads(file.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as error:  # its text can have the name that somebody gave a machine, such as an address
            where = re.search(r"at line \d+", str(error))
            raise ValueError(f"FILE is no TOML{f': {where[0]}' if where else ''}") from None
        self.file = file
        self.directory = Path(self._value(told, "check", str))
        self.commit = self._value(told, "commit", str)
        self.tests, self.parts = self._value(told, "tests", int), self._value(told, "parts", int)
        machines = self._value(told, "machine", dict)
        self._known(told, {"check", "commit", "tests", "parts", "machine"})
        if not self.directory.is_absolute() or self.directory.resolve().is_relative_to("/tmp"):
            raise ValueError("check has to be an absolute path that does not lie below /tmp")
        if re.fullmatch(r"[0-9a-f]{40,64}", self.commit) is None or self.tests < 1 or self.parts < 1:
            raise ValueError("commit has to be a whole hash, and tests and parts numbers from 1 on")
        self.machines = {name: self._machine(name, keys) for name, keys in machines.items()}
        if sum(machine.share for machine in self.machines.values()) != self.parts:
            raise ValueError("the shares of the machines are not the parts of the check together")
        if [machine.name for machine in self.machines.values() if not machine.ssh] != [next(iter(self.machines), "")]:
            raise ValueError("the first machine has to be the PC, the only one without ssh")
        there = [machine.ssh for machine in self.machines.values() if not machine.gone]
        if any(there.count(ssh) > 1 for ssh in there):
            raise ValueError("two machines have the same command of ssh")
        self.pc = next(iter(self.machines))
        if self.machines[self.pc].gone:
            raise ValueError("the PC is not gone, since this script runs there")
        self.gathered = self.directory / "gathered"

    @staticmethod
    def _known(told: dict, known: set[str]) -> None:
        """Refuse other keys; one that can be an address is not printed."""
        if more := sorted(set(told) - known):
            raise ValueError(f"not understood: {', '.join(key if key.isalpha() else 'a key that is no word' for key in more)}")

    @staticmethod
    def _value(told: dict, key: str, kind: type, default: object = None):
        value = told.get(key, default)
        if not isinstance(value, kind) or isinstance(value, bool) != (kind is bool):
            raise ValueError(f"{key} is missing or is no {'number' if kind in (int, float) else kind.__name__}")
        return value

    def _machine(self, name: str, keys: object) -> Machine:
        if re.fullmatch(r"[A-Za-z0-9][\w-]*", name) is None or not isinstance(keys, dict):
            raise ValueError("a machine has a name of letters, digits, _ and -, and a table: one has not")  # it can be an address
        known = {"ssh", "options", "workers", "share", "quiet", "second", "entries", "gone"}
        if name in ("replaced", "lock"):
            raise ValueError(f"a machine is not called {name}: gathered/ has something else of that name")
        try:
            self._known(keys, known)
            quiet = keys.get("quiet")
            entries = self._value(keys, "entries", list, list(VERSIONS))
            options = shlex.split(self._value(keys, "options", str))
            if {*options[::2]} - {"--nice", "--cores"}:  # with --start-anyway, for example, no line of a part counts
                raise ValueError("options takes --nice and --cores alone")
            self.script("mutation_part")._arguments(["RECORD", *options, "--"])
            machine = Machine(
                name, shlex.split(self._value(keys, "ssh", str, "")), options,
                self._value(keys, "workers", int), self._value(keys, "share", int),
                float(self._value(keys, "quiet", type(quiet) if type(quiet) in (int, float) else int)),
                self._value(keys, "second", str, ""), tuple(map(str, entries)), self._value(keys, "gone", bool, False),
            )
            if (machine.workers < 1 or machine.share < 0 or not 0 < machine.quiet < float("inf")  # nan is neither
                    or ("ssh" in keys) != bool(machine.ssh)):
                raise ValueError("workers and quiet have to be more than 0, share 0 or more, and ssh a command")
            if ("second" in keys) == bool(machine.ssh):
                raise ValueError("the PC has a second, also an empty one, and no other machine has one")
            if not machine.entries:
                raise ValueError(f"entries names one or more: without a word all of them would run with pytest-xdist {LOWEST}")
        except ValueError as error:
            raise ValueError(f"{name}: {error}") from None
        return machine

    def on(self, name: str, command: str, **request: object) -> dict:
        """What the machine answers.  Of what ssh says nothing is passed on, since it can hold an address."""
        program = [str(self.directory / "env/bin/python"), "-I", "-B", "-", "--here", command, str(self.directory),
                   json.dumps(request)]
        ssh, before = self.machines[name].ssh, time.time()
        try:
            run = subprocess.run(
                [*ssh, shlex.join(program)] if ssh else program, input=Path(__file__).read_bytes(),
                capture_output=True, timeout=LIMIT,
            )
        except subprocess.TimeoutExpired:
            raise Trouble(f"does not answer: no answer within {LIMIT} s") from None
        except OSError as error:
            raise Trouble(f"does not answer: the command could not be started: {error.strerror}") from None
        try:
            answer = json.loads(run.stdout.decode(errors="replace").splitlines()[-1])
        except (ValueError, IndexError):
            how = "ssh could not reach it, or lost it" if ssh and run.returncode == 255 else "its answer is none"
            raise Trouble(f"does not answer: exit code {run.returncode}: {how}") from None
        if "failed" in answer:
            raise Trouble(f"could not do it: {answer['failed']}")
        return answer | {"between": [before, time.time()]}  # by the clock of the PC

    def each(self, names: list[str], command: str, **request: object) -> dict[str, dict | Trouble]:
        """The answers of several machines, asked at the same time."""

        def ask(name: str) -> dict | Trouble:
            try:
                return self.on(name, command, **request)
            except Trouble as trouble:
                return trouble

        with ThreadPoolExecutor(max(len(names), 1)) as pool:
            return dict(zip(names, pool.map(ask, names)))

    def lists(self) -> dict[str, list[str]]:
        """The lines that the check gives each machine: its parts, those with an entry of scheduler.py first."""
        mutation_check = self.script("mutation_check")
        files = [entry.file for entry in mutation_check.MUTATIONS]
        width = len(str(self.parts))

        def with_the_scheduler(part: int) -> bool:
            return "scheduler.py" in files[slice(*mutation_check._bounds(len(files), part, self.parts))]

        given: dict[str, list[str]] = {name: [] for name in self.machines}
        for part in sorted(range(1, self.parts + 1), key=lambda part: not with_the_scheduler(part)):
            # to the machine that has the smallest piece of its share so far
            name = min(
                (name for name in given if len(given[name]) < self.machines[name].share),
                key=lambda name: (len(given[name]) + 1) / self.machines[name].share,
            )
            given[name].append(f"part-{part:0{width}}-of-{self.parts}.txt env --part {part}/{self.parts}")
        for name, machine in self.machines.items():
            if machine.second:
                for entry in machine.entries:
                    if sum(entry in known for known in self.names) != 1:
                        raise Trouble(f"{name}: the list has not one entry with this name: {entry}")
                given[name].append(shlex.join(
                    [f"xdist-{LOWEST}-1.txt", machine.second, "--part", "1/1", *machine.entries]))
        return given

    @functools.cached_property
    def names(self) -> list[str]:
        """The names of the entries of the list, in its order."""
        return [entry.name for entry in self.script("mutation_check").MUTATIONS]

    def script(self, name: str):
        """A script of the clone of the check on this machine."""
        tests = str(self.directory / "clone/tests")
        if tests not in sys.path:
            sys.path.insert(0, tests)
        return __import__(name)

    def head(self) -> str:
        run = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.directory / "clone", capture_output=True, text=True, timeout=LIMIT,
            env={name: value for name, value in os.environ.items() if not name.startswith("GIT_")},
        )
        return (run.stdout or run.stderr).strip()

    def keep(self, kept: dict) -> None:
        """Write down what the PC keeps."""
        _write(self.gathered / "state.json", json.dumps(kept, indent=1).encode())

    @contextlib.contextmanager
    def alone(self) -> Iterator[dict]:
        """What the PC keeps, for one command at a time; it is written down at the end."""
        self.gathered.mkdir(parents=True, exist_ok=True)
        if self.head() != self.commit:
            raise Trouble(f"the clone of this machine is not at the commit of the check: {self.head()}")
        file = self.gathered / "state.json"
        with open(self.gathered / "lock", "w", encoding="ascii") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            kept = {"commit": self.commit, "versions": {}, "boot": "", "words": {}, "told": [], "last": {}, "survived": []}
            if file.exists():
                kept = json.loads(file.read_text(encoding="utf-8"))
            if kept["commit"] != self.commit:
                raise Trouble(f"{self.gathered} is that of a check of another commit, {kept['commit']}: each check gets a "
                              "directory of its own")
            before = json.dumps(kept)
            try:
                yield kept
            finally:
                if json.dumps(kept) != before:
                    self.keep(kept)


def _addresses(ssh: list[str]) -> set[str]:
    """What of a command of ssh can name a machine: its destination, and what has the form of an address in the rest.

    Not every word: "root", as in ``ssh -l root``, and "none", as in ``ssh -F none``, stand in the names of entries.
    """
    words = iter(ssh[next((at for at, word in enumerate(ssh) if Path(word).name == "ssh"), 0) + 1:])
    found, destination = set(), ""
    for word in words:
        if word.startswith("-"):
            word = next(words, "") if re.fullmatch(r"-[BbcDEeFIiJLlmOopQRSWw]", word) else word[2:]
        elif not destination:
            destination = word.removeprefix("ssh://").rpartition("@")[2]
            found |= {word, destination, destination.partition(":")[0]}
        found |= {piece for piece in re.split("[=@,]", word) if re.search("[.:]", piece) and "/" not in piece}
    return {piece for piece in found if len(piece) > 1 and not piece.isdigit()}


def _say(check: Check, text: str) -> None:
    """Print, without an address of a machine: a second guard, since none is passed on.  Only where it stands by itself."""
    for machine in check.machines.values():
        for piece in sorted(_addresses(machine.ssh), key=len, reverse=True):
            text = re.sub(rf"(?<![\w./-]){re.escape(piece)}(?![\w/-])", machine.name, text)
    print(text, flush=True)


def _boot() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()


def _off(answer: dict) -> str:
    """How the clock of the machine that gave this answer differs from that of the PC, when by more than CLOCKS seconds.

    The machine says when it began to answer and when it ended, so that the time that it needed in between changes nothing.
    """
    before, after = answer["between"]
    most, least = answer["time"] - before, answer["end"] - after
    if least <= CLOCKS and most >= -CLOCKS:
        return ""
    return f"{(most + least) / 2:+.0f} s"


def _clock(check: Check, name: str) -> str:
    return _off(check.on(name, "clock"))


def _start(check: Check, names: list[str], dealt: bool) -> int:
    with check.alone() as kept:
        lists = check.lists()  # first of all, since it fails when the list has not the entries that FILE names
        if dealt:
            words = kept["words"].setdefault(names[0], {"start": [], "look": []})["start"]
            given = [text for machine, kind, text in kept["told"]
                     if machine == names[0] and kind in WITH_A_START and NO_STATE not in text and text not in words]
            words += given
            _say(check, "\n".join(f"{names[0]}: dealt with: {text}" for text in given) or f"{names[0]}: the last look told nothing "
                 "new of it that this word is for")
        wrong = False
        idle = []
        for name, answer in check.each(names, "resume").items():
            if isinstance(answer, Trouble) or "alone" in answer:
                wrong = True
                _say(check, f"{name}: {answer if isinstance(answer, Trouble) else 'nothing was started: ' + answer['alone']}")
            elif answer["runs"]:
                _say(check, f"{name}: {answer['told']}")
            else:
                idle.append(name)
        if not idle:
            return TO_BE_DONE if wrong else DONE
        first = not kept["versions"]
        compared = idle
        if first:  # before the first part all machines are compared, whichever start
            compared = [name for name, machine in check.machines.items() if name in idle or name not in names and not machine.gone]
        if not first and kept["boot"] != _boot():
            told = _clock_of_the_pc(check)
            if told:
                _say(check, f"{check.pc}: {told}; nothing was started")
                return TO_BE_DONE
        right, versions = _compared(check, compared, kept["versions"])
        if first and (len(right) < len(compared) or wrong):  # the next start is the first one again
            _say(check, "nothing was started: before the first part every machine has to be as it has to be")
            return TO_BE_DONE
        kept["versions"], kept["boot"] = versions, _boot()  # only now, so that a start that is interrupted before is none
        check.keep(kept)  # these and the words, before a queue starts by them, since this command can be ended at any moment
        for name in idle:
            if name not in right:
                wrong = True
                continue
            machine = check.machines[name]
            try:
                answer = check.on(
                    name, "start", list=lists[name], commit=check.commit, tests=check.tests,
                    options=[*machine.options, "--", "--workers", str(machine.workers)],
                    dealt=kept["words"].get(name, {"start": []})["start"], gathered=any((check.gathered / name).glob("*.txt")),
                )
            except Trouble as trouble:
                answer = {"runs": False, "told": str(trouble)}
            wrong |= not answer["runs"] and not answer.get("ended")
            if HELD in answer["told"]:  # the record can be taken out before a look sees it
                _survived(check, kept, answer["told"].split(HELD)[1:])
                check.keep(kept)
            _say(check, f"{name}: {_with_the_command(check, name, answer['told'])}")
        return TO_BE_DONE if wrong else DONE


def _clock_of_the_pc(check: Check) -> str:
    """Why the clock of the PC, which was down since the last start, is not right: with none of the others that answer it agrees."""
    others = [name for name, machine in check.machines.items() if machine.ssh and not machine.gone]
    told = []
    for name in others:
        with contextlib.suppress(Trouble):
            off = _clock(check, name)
            if not off:
                return ""  # another one can be off itself, which keeps that one alone from starting
            told.append(f"the clock of {name} is {off} from its own")
    if others and not told:
        told = ["no other machine answers with whose clock to compare its own"]
    return f"it was down since the last start, and {', '.join(told)}" if told else ""


def _compared(check: Check, names: list[str], versions: dict[str, str]) -> tuple[list[str], dict[str, str]]:
    """The machines that are as they have to be, and the versions of the check, which the first of them has when there are none
    yet; what is wrong with the others is told."""
    right = []
    answers = check.each(names, "compare", commit=check.commit, second="")
    pc = check.machines[check.pc]
    if pc.second and check.pc in names:
        answers |= check.each([check.pc], "compare", commit=check.commit, second=pc.second)
    for name in names:
        answer = answers[name]
        try:
            if isinstance(answer, Trouble):
                raise answer
            off = _clock(check, name)
        except Trouble as trouble:
            _say(check, f"{name}: {trouble}")
            continue
        wrong = list(answer["wrong"])
        if not versions and not wrong:
            versions = {"env": answer["versions"], "of": name}
            _say(check, f"the versions of the check, from {name}:\n    " + answer["versions"].replace("\n", "\n    "))
        if versions and answer["versions"] != versions["env"]:
            wrong.append(f"its versions are not those of the check: {_difference(versions['env'], answer['versions'])}")
        if "second" in answer and not wrong:
            wrong += _second(answer["versions"], answer["second"], check.machines[name].second)
        if off:
            wrong.append(f"its clock is {off} from that of {check.pc}")
        _say(check, f"{name}: {'; '.join(wrong) or 'is as it has to be'}")
        if not wrong:
            right.append(name)
    return right, versions


def _difference(asked: str, found: str) -> str:
    asked_lines, found_lines = ([" ".join(line.split()) for line in text.splitlines()] for text in (asked, found))
    return ", ".join(
        [f"has {line}" for line in found_lines if line not in asked_lines]
        + [f"lacks {line}" for line in asked_lines if line not in found_lines]
    ) or "in the spaces alone"


def _second(versions: str, second: str, environment: str) -> list[str]:
    """What is wrong with the second environment: it has the versions of the first but for pytest-xdist."""
    first, other = (
        [line.split() for line in text.splitlines() if line.strip("- ")] for text in (versions, second)
    )
    rest, others = ("\n".join(" ".join(line) for line in lines if line[0] != "pytest-xdist") for lines in (first, other))
    if rest != others:
        return [f"{environment} has other versions besides pytest-xdist: {_difference(rest, others)}"]
    if ["pytest-xdist", LOWEST] not in other:
        return [f"{environment} has not pytest-xdist {LOWEST}"]
    return []


def _with_the_command(check: Check, name: str, text: str) -> str:
    """A text that names a run without its state after, with the command that writes it as it works on the machine."""
    commands = []
    for record in re.findall(rf"(\S+\.txt) #\d+ \([^)]*\){re.escape(NO_STATE)}", text):
        python = re.search(rf"{re.escape(record)} #\d+ \([^)]*\){re.escape(NO_STATE)}.*?: (\S+) tests/mutation_part\.py", text)
        commands.append(
            f"\n      {name}: cd {shlex.quote(str(check.directory / 'clone'))} && {python[1] if python else 'PYTHON'} "
            f"tests/mutation_part.py {shlex.quote(str(check.directory / 'records' / record))} --state "
            "'after the part was cut off'"
        )
    text = re.sub(rf"({re.escape(NO_STATE)}), with the Python that ran the part: .*?'after the part was cut off'", r"\1", text)
    return text + "".join(commands)


def _tell(check: Check, names: list[str], command: str, **request: object) -> int:
    """Give each machine a command and print its answer."""
    code = DONE
    for name, answer in check.each(names, command, **request).items():
        if isinstance(answer, Trouble):
            code = TO_BE_DONE
        _say(check, f"{name}: {answer if isinstance(answer, Trouble) else answer['told']}")
    return code


def _add(check: Check, name: str, line: list[str]) -> int:
    """Write a further line into the list of a machine, one at a time, since each time the list is read and written anew.

    Each of its words has to select one entry: a name that the shell has taken apart selects hundreds.  One without a word has to
    be a part of the check: where a name is missing, it selects all that its part has.
    """
    records = check.script("mutation_records")
    (part, words, _), (read,) = records._check_arguments(line[2:]), _list(check, name, [shlex.join(line)])
    numbers = [number for number, entry in enumerate(check.names, 1) if entry in read.entries]
    selected = {word: [entry for entry in read.entries if word in entry] for word in words}
    wrong = [
        f"{word!r} selects {len(entries)}"
        + (f", as a part of another name: it runs alone, in a line of its own, with {shlex.join(_alone(check, word))}"
           if word in entries else "")
        for word, entries in selected.items() if len(entries) != 1
    ]
    if wrong:
        raise Trouble(f"{name}: could not do it: give each entry by its name, in quotes, since each word has to select one: "
                      + "; ".join(wrong))
    if not numbers:
        raise Trouble(f"{name}: could not do it: the line selects none of the {len(check.names)} entries")
    if not words and (part is None or part[1] != check.parts):
        raise Trouble(f"{name}: could not do it: the line names no entry and is none of the {check.parts} parts of this check: it "
                      f"selects {len(numbers)} of the {len(check.names)} entries")
    with check.alone():
        code = _tell(check, [name], "add", line=line)
    if code == DONE:
        _say(check, f"{name}: the line selects {len(numbers)} of the {len(check.names)} entries: {records._numbers(numbers)}")
    return code


def _alone(check: Check, name: str) -> list[str]:
    """The arguments with which an entry runs alone, also one whose name is part of that of another one."""
    selected = [entry for entry in check.names if name in entry]
    return ["--part", f"{selected.index(name) + 1}/{len(selected)}", name]


def _give_word(check: Check, name: str) -> int:
    """The word without a start: the look goes by it, a start of the machine does not."""
    with check.alone() as kept:
        words = kept["words"].setdefault(name, {"start": [], "look": []})["look"]
        gone = check.machines[name].gone
        given = [text for machine, kind, text in kept["told"] if machine == name and text not in words
                 and (kind in WITH_THE_USER or gone and kind not in ONLY_TOLD + WITHOUT_A_WORD)]
        words += given
        _say(check, "\n".join(f"{name}: dealt with: {text}" for text in given) or f"{name}: the last look told nothing of "
             "it that this word is for")
    return DONE if given else TO_BE_DONE


# The copies of the records on the PC.


def _survived(check: Check, kept: dict, lines: list[str]) -> list[str]:
    """Keep the entries of these lines SURVIVED and BROKEN, which no copy will hold as a line of its run: they run with
    pytest-xdist 3.8.0 too.  The lines that a hole keeps from telling whose they are come back.

    More can stand behind a line, as in a text that gives several.
    """
    unclear = []
    for line in lines:
        verdict, rest = TO_REPORT.match(line).groups()
        if verdict == "STALE":
            continue
        begins, hole, _ = rest.partition(HOLE)
        whole = sorted((name for name in check.names if rest.startswith(f"{name}: ")), key=len)
        those = {*whole[-1:], *(name for name in check.names if hole and f"{name}: ".startswith(begins))}
        if len(those) > 1 or not those:
            unclear.append(line)
        elif not those & {*kept["survived"]}:
            kept["survived"] += those
    return unclear


def _first_line(data: bytes) -> bytes:
    return data.partition(b"\n")[0]


def _readable(check: Check, data: bytes) -> bool:
    """Whether tests/mutation_records.py reads it as a record.  What a machine that went down leaves of one can be empty, or
    have zeros at its beginning or in its middle."""
    records = check.script("mutation_records")
    with tempfile.NamedTemporaryFile(dir=check.gathered) as file:
        file.write(data)
        file.flush()
        with contextlib.suppress(Exception):  # Unreadable, or one that the script does not foresee
            return bool(records._runs(Path(file.name), 1, []))
    return False


def _another_run(data: bytes, copy: bytes) -> bool:
    """Whether a record begins with the first line of another run than its copy: its line has run again."""
    first = _first_line(data)
    return FIRST.match(first.decode(errors="replace")) is not None and first != _first_line(copy)


def _complete(check: Check, data: bytes) -> bool:
    """Whether nothing more is to be written into a record: its last run has its state after, or was refused.

    What is a state is for tests/mutation_records.py to say: one with an answer that was not read is none, for example.
    """
    if not data.endswith(b"\n"):
        return False
    lines = data.decode(errors="replace").splitlines()
    begin = max((number for number, line in enumerate(lines) if FIRST.match(line)), default=None)
    if begin is None:
        return False
    kind, rest = FIRST.match(lines[begin])[2], lines[begin + 1:]
    if any(" start refused, exit code 2: " in line and not OF_THE_CHECK.match(line) for line in rest):
        return True
    records, states = check.script("mutation_records"), []
    kinds = ("before", "after") if kind == "a part" else ("alone",)
    for number, which in zip((number for number, line in enumerate(rest) if re.match(rf"{TIME} state ", line)), kinds):
        more = [*itertools.takewhile(lambda line: line.startswith("    "), rest[number + 1:])]
        item = records.Item(0, number, "", rest[number].partition(" ")[2], False, [line[4:] for line in more],
                            cut=any(line.endswith(CUT_HERE) for line in more))
        states.append(records._state(item, which))
    return len(states) == len(kinds) and None not in states


def _copied(directory: Path) -> list[str]:
    """The records of which there is a copy."""
    return sorted({re.sub(r"~\d+\.txt$", ".txt", path.name) for path in directory.glob("*.txt")})


def _copies(directory: Path, name: str) -> list[Path]:
    """The copies of a record, those of its runs again after it was lost behind it."""
    found = [directory / name] if (directory / name).exists() else []
    return found + sorted(directory.glob(f"{name.removesuffix('.txt')}~*.txt"), key=lambda path: int(path.stem.rpartition("~")[2]))


def _keep(check: Check, kept: dict, name: str, records: dict[str, bytes], running: list[str]) -> tuple[list[Notice], set[str]]:
    """Bring the copies of the records of a machine up to date, and tell which stay as they are.

    Besides, the old copies, by their records: they have no state after, and none is to be written, since the record on the
    machine has one or is that of a run again, or is gone or damaged there, so that its line runs again.
    """
    directory = check.gathered / name
    directory.mkdir(exist_ok=True)
    told, old = [], set()
    for record in sorted({*records, *_copied(directory)}):
        copies, data = _copies(directory, record), records.get(record)
        content = copies[-1].read_bytes() if copies else b""
        if data is not None and data.startswith(content):
            if data != content or not copies:
                _write(copies[-1] if copies else directory / record, data)
        elif _complete(check, content):
            if data is None:
                told.append(Notice(name, "kept", f"{record}: the record is gone from the machine; its copy here is whole and "
                                                 "stays"))
            elif _another_run(data, content):
                last = re.search(r"~(\d+)$", copies[-1].stem)
                _write(directory / f"{record.removesuffix('.txt')}~{int(last[1]) + 1 if last else 2}.txt", data)
            else:
                told.append(Notice(name, "kept", f"{record}: the record lost lines on the machine, or is damaged there; its copy "
                                                 "here is whole and stays"))
        elif data is None:
            old.add(record)
            told.append(Notice(name, "kept", f"{record}: the record is gone from the machine, and its copy here has no state "
                                             "after: it stays until the line has run again"))
        elif record not in running and not _readable(check, data):
            _survived(check, kept, held := _to_report(data))  # the machine says nothing of it while its queue runs
            old.add(record)
            told.append(Notice(name, "copy", f"{record}: the record is damaged on the machine, and its copy here has no state "
                                             "after: take the record out of the records there, and its line runs again"
                                             + "".join(f"; it{HELD}{line}" for line in held)))
        elif record not in running and (_complete(check, data) or _another_run(data, content)):
            old.add(record)
            told.append(Notice(name, "copy", f"{record}: the record on the machine lacks lines that its copy here holds: put it "
                                             f"in the place of the copy: replace {name} {record}"))
        else:
            told.append(Notice(name, "kept", f"{record}: the record on the machine lacks lines that its copy here holds: the "
                                             "copy stays until the record has its state after or its line has run again"))
    return told, old


def _is_of_another(check: Check, name: str, text: str, given: dict[str, list[str]]) -> bool:
    """Whether a list of this check is that of another machine: it has none of the lines that the check gives this one.

    One that the check gives nothing, as a board that takes the place of another, has a list of its own from ``add`` alone: it
    is that of another one when it has every line that the check gives that.
    """
    head, *lines = text.splitlines() or [""]
    if head != f"commit {check.commit}" or not lines:
        return False
    if given[name]:
        return not {*lines} & {*given[name]}
    return any({*others} <= {*lines} for other, others in given.items() if others and not check.machines[other].gone)


def _replace(check: Check, name: str, record: str) -> int:
    """Put the record of the machine in the place of a copy that has no state after."""
    with check.alone() as kept:
        try:
            found = check.on(name, "look", tests=check.tests)
        except Trouble as trouble:
            raise Trouble(f"{name}: {trouble}") from None
        if _is_of_another(check, name, found["list"], check.lists()):
            raise Trouble(f"{name}: answers with the list of another machine: see its ssh in FILE")
        copies = _copies(check.gathered / name, record)
        if record not in found["records"] or not copies:
            raise Trouble(f"{name}: there is no such record on the machine and here")
        old, data = copies[-1].read_bytes(), base64.b64decode(found["records"][record])
        if data.startswith(old) or _complete(check, old):
            raise Trouble(f"{name}: the copy of {record} is not replaced: it is the beginning of the record, or whole")
        if record not in found["running"] and not _readable(check, data):
            raise Trouble(f"{name}: the copy of {record} is not replaced: the record is damaged there")
        if record in found["running"] or not (_complete(check, data) or _another_run(data, old)):
            raise Trouble(f"{name}: the copy of {record} is not replaced yet: the record has no state after")
        replaced = check.gathered / "replaced"
        replaced.mkdir(exist_ok=True)
        names = (f"{name}-{record.removesuffix('.txt')}-{number}.txt" for number in itertools.count(1))
        place = next(replaced / one for one in names if not (replaced / one).exists())
        there = _to_report(data)
        lost = [line for line in _to_report(old) if line not in there]
        for line in lost:  # first, since nothing tells them once the copy is replaced
            _say(check, f"{name}: only the old copy has this line, report it to the user: {line}")
        _survived(check, kept, lost)
        check.keep(kept)  # before the copy goes, since this command can be ended at any moment
        _write(place, old)
        _write(copies[-1], data)
        if last := kept["last"].get(name):  # for a look that does not reach the machine
            last["old"], last["lost"] = ([one for one in last[key] if one != record] for key in ("old", "lost"))
        _say(check, f"{name}: {record} is replaced; the old copy is {place}: commit it outside of the directories of the "
             "machines, and name it in the report of the check")
        return TO_BE_DONE if lost else DONE


# The look.


class Line(NamedTuple):
    """A line of the list of a machine."""

    machine: str
    record: str
    environment: str
    arguments: tuple[str, ...]
    #: The arguments as tests/mutation_records.py compares them, without the number of workers.
    selection: tuple[str, ...]
    #: Whether it is a run by name, and the names of the entries that it selects.
    by_name: bool
    entries: frozenset[str]

    def runs_as(self, other: Line) -> bool:
        """Whether it runs the entries of another line in the same environment, with however many workers."""
        return (self.environment, self.selection) == (other.environment, other.selection)

    @property
    def text(self) -> str:
        return shlex.join([self.record, self.environment, *self.arguments])


def _list(check: Check, name: str, texts: list[str]) -> list[Line]:
    records, bounds, lines = check.script("mutation_records"), check.script("mutation_check")._bounds, []
    for text in texts:
        with contextlib.suppress(ValueError):  # a line that is not understood stops its machine and is told
            if len(words := shlex.split(text)) > 2:
                part, chosen, refused = records._check_arguments(words[2:])
                entries = [entry for entry in check.names if not chosen or any(word in entry for word in chosen)]
                entries = [] if refused else entries[slice(*bounds(len(entries), *(part or (1, 1))))]
                lines.append(Line(name, words[0], words[1], tuple(words[2:]), tuple(records._selection(words[2:])),
                                  bool(chosen), frozenset(entries)))
    return lines


class Last:
    """The last run of a record, as far as a look needs it."""

    def __init__(self, data: bytes) -> None:
        self.start = self.command = self.line = self.end = ""
        self.entries = 0
        #: How many tests its control reported as passed, 0 when it failed; None without a line of the control.
        self.control: int | None = None
        self.marks: list[str] = []
        self.lines: list[str] = []
        waiting = False
        for line in data.decode(errors="replace").split("\n")[:-1]:  # the last piece is nothing, or a line that was cut
            if line.endswith(CUT_HERE):
                continue
            if found := FIRST.match(line):
                if found[2] == "a part":
                    self.__init__(b"")
                    self.start = found[1]
            elif found := OF_THE_CHECK.match(line):
                self.line = found[1]
                if first := re.match(r"part \d+/\d+: entries (\d+) to (\d+) of ", found[2]):
                    self.entries = int(first[2]) - int(first[1]) + 1
                if entry := OF_AN_ENTRY.fullmatch(found[2]):
                    waiting = True
                    if entry[1] != "killed":
                        self.lines.append(line)
                elif control := OF_THE_CONTROL.match(found[2]):
                    waiting, self.control = False, int(control[2] or 0) if control[1] == "ok" else 0
            elif found := END.match(line):
                self.end = self.end or found[1]
            elif re.match(rf"{TIME} command: ", line):
                self.command = line.split()[0]
            elif waiting and re.match(rf"{TIME} this run: ", line):
                waiting = False
                if "; DOES NOT COUNT: " in line:
                    self.marks.append(line.split()[0])

    def failed(self, tests: int) -> bool:
        """Whether its control failed: it says so, or lacks a test, or is missing though nothing cut the run off before it."""
        return self.end not in ("", CUT_OFF) if self.control is None else self.control != tests

    @property
    def quiet_since(self) -> str:
        """The time of its last line of the check, or of what it wrote before the first."""
        return self.line or self.command or self.start

    @property
    def marked_since(self) -> str:
        """The time at which more than half of its entries had a mark, or nothing."""
        half = self.entries // 2
        return self.marks[half] if self.entries and len(self.marks) > half else ""


class Look:
    """One look at all machines: what it gathered, and what it tells."""

    def __init__(self, check: Check, kept: dict, silent: dict[str, int], patience: int) -> None:
        self.check, self.kept = check, kept
        self.status: list[str] = []
        self.notices: list[Notice] = []
        self.output = ""
        self.code = GOES_ON
        #: Whether a list has a line left or a part runs; whether anything runs, or may run on a machine that does not answer;
        #: and whether a queue runs that is not told to stop.
        self.left = self.goes_on = self.running = False
        there = [name for name, machine in check.machines.items() if not machine.gone]
        self.lists: dict[str, list[Line]] = {}
        #: What of the lists of the machines that are gone for good goes to others: lines, and entries by their names.
        self.moved: list[Line] = []
        self.by_name: set[str] = set()
        #: What tests/mutation_records.py names to run again by name, by the entry; and the queues that do not run and have a line
        #: left, or no list yet, each with its machine.
        self.named: dict[str, str] = {}
        self.stopped: list[tuple[str, str]] = []
        #: The machines on which a check runs on whose script was killed; and the lines whose record holds no run, written again.
        self.on_its_own: set[str] = set()
        self.unstarted: list[Line] = []
        #: The copies that are read: all but those of the parts that run.
        self.reading: list[Path] = []
        off: list[str] = []
        given = check.lists()
        for name, answer in check.each(there, "look", tests=check.tests).items():
            if isinstance(answer, dict) and _is_of_another(check, name, answer["list"], given):
                answer = Trouble("answers with the list of another machine, so nothing of it was gathered: see its ssh in FILE")
            if isinstance(answer, Trouble):
                silent[name] = silent.get(name, 0) + 1
                if silent[name] >= patience:
                    self.tell(name, "answer", str(answer))
            else:
                silent.pop(name, None)
                if apart := _off(answer):
                    off.append(name)
                    self.status.append(f"the clock of {name} is {apart} from that of {check.pc}")
                records = {record: base64.b64decode(data) for record, data in answer.pop("records").items()}
                # The records whose copies are old (_keep), and those of them that are gone there, whose lines run again.  Where
                # the list is none of this check, which is told below, its records are none either.
                answer["old"], answer["lost"] = _copied(check.gathered / name), []
                if self.is_ours(answer["list"]):
                    told, old = _keep(check, kept, name, records, answer["running"])
                    self.notices += told
                    answer["old"], answer["lost"] = sorted(old), sorted(old - {*records})
                # The last list of this check that a look has seen there, for a machine that is gone for good.
                answer["ours"] = answer["list"] if self.is_ours(answer["list"]) else kept["last"].get(name, {"ours": ""})["ours"]
                # From the record itself: the copy is another one when it stays as it is (_keep).
                runs = {record: Last(records[record]) for record in answer["running"]}
                answer["since"] = {record: [run.start, run.line, run.quiet_since] for record, run in runs.items()}
                kept["last"][name] = answer
        if off:  # before all else that is to be done; how much they differ changes from look to look
            self.notices.insert(0, Notice("", "clock", f"the clock of {check.pc} and that of {', '.join(off)} differ by more than "
                                          f"{CLOCKS} seconds: set right the one that is wrong before anything else is done, since "
                                          "the --state form, for example, writes its time into a record"))
        self.old = {(name, record) for name, last in kept["last"].items() for record in last["old"]}
        for name, machine in check.machines.items():
            last = kept["last"].get(name)
            copies = sorted((check.gathered / name).glob("*.txt"))
            self.lists[name] = self.lines_of(machine, last["ours" if machine.gone else "list"] if last else "", given[name])
            running = [] if machine.gone or not last else [
                _copies(check.gathered / name, record)[-1] for record in last["running"]
                if _copies(check.gathered / name, record)]
            self.reading += [copy for copy in copies if copy not in running]
            self.machine(machine, last, name in silent)
        self.read(self.reading)
        if any(notice.kind == "unreadable" for notice in self.notices):
            # Such a record is taken out, and then its line runs again by itself.
            self.notices = [notice for notice in self.notices if notice.kind != "line"]
        for what in self.gone_lines, self.gone_entries:  # first the lines of all of them, which can select an entry of another one
            for name, machine in check.machines.items():
                if machine.gone:
                    what(name)
        for notice in self.notices:
            if notice.kind == "unreadable":
                _survived(check, kept, notice.text.split(HELD)[1:])  # of the copies, and of the records there
        self.again()
        self.with_both()
        self.queues()
        if not self.left and not self.undone:
            self.net(given)

    def tell(self, machine: str, kind: str, text: str) -> None:
        notice = Notice(machine, kind, text)
        if NO_STATE in text and machine in self.on_its_own:  # it would show the check that runs
            return
        if notice not in self.notices:
            self.notices.append(notice)

    def is_ours(self, text: str) -> bool:
        """Whether a list is one of this check."""
        return text.partition("\n")[0] == f"commit {self.check.commit}"

    def lines_of(self, machine: Machine, text: str, given: list[str]) -> list[Line]:
        """The lines of the list of a machine; what a list lacks that the check gives it is told.

        One that is gone for good has all that it was given, also when no look has seen its list.
        """
        name = machine.name
        head, *lines = text.splitlines() or [""]
        if machine.gone:
            lines += [line for line in given if line not in lines]
        elif text and not self.is_ours(text):
            lines = []
            self.tell(name, "list", f"its list is that of another check: {head}")
        elif text:
            following = iter(lines)
            if lacks := [line for line in given if line not in following]:
                self.tell(name, "list", f"its list lacks a line that this check gives it, in this order: {lacks[0]}")
        return _list(self.check, name, lines)

    def last_run(self, name: str, record: str) -> Last | None:
        """The last run of the newest copy of a record, or nothing when the PC has none."""
        copies = _copies(self.check.gathered / name, record)
        return Last(copies[-1].read_bytes()) if copies else None

    def machine(self, machine: Machine, last: dict | None, silent: bool) -> None:
        """The state of one machine: which part runs, how far the list is, and what stopped it."""
        name, lines = machine.name, self.lists[machine.name]
        runs = {line.record: self.last_run(name, line.record) for line in lines}
        lost = last["lost"] if last and not machine.gone else []
        waiting = [line for line in lines if runs[line.record] is None or line.record in lost]
        far = f"{len(lines) - len(waiting)} of {len(lines)} lines of its list have a record"
        if machine.gone:
            self.status.append(f"{name}: is gone for good; {far}")
            return
        if last is None:
            self.status.append(f"{name}: no look has reached it yet")
            self.left = self.goes_on = True
            return
        # The script of a part was killed alone: its state after waits for the end of its check.
        on_its_own = bool(last.get("alone")) and not last["running"] and any(
            NO_STATE in text for kind in WITH_A_START for text in last[kind])
        busy = last["queue"] or bool(last["running"]) or on_its_own
        self.left |= bool(waiting) or busy
        self.goes_on |= silent or busy
        self.running |= last["queue"] and not last["stop"]

        def quiet(since: str, what: str, more: str = "") -> None:
            if since and not silent and last["group"] and last["time"] - _seconds(since) > 60 * machine.quiet:
                self.tell(name, "quiet", f"{what} since {since}: see what its processes do; to end it, there: "
                          f"kill -s TERM -- -{last['group']}{more}")

        status = f"{name}: "
        if silent:
            status += f"does not answer; at {_utc(last['time'])} it was so: "
        if not last["list"] and any((self.check.gathered / name).glob("*.txt")):
            self.status.append(status + "has no list any more")
            self.tell(name, "list", "its list is gone, though the PC has copies of its records, as when its disk is another one: "
                      "report it to the user; with a new disk it is another machine, with a name of its own and share = 0, and "
                      "this one is gone for good")
            return
        if not last["list"]:
            self.status.append(status + "has no list yet: start it")
            self.stopped.append((name, "has no list yet"))
            return
        if not self.is_ours(last["list"]):  # told by lines_of: nothing else that it says is of this check
            self.status.append(status + "has the list of another check")
            return
        for record in last["running"]:
            start, line, since = last["since"][record]
            status += (f"{record} runs since {start or 'this moment'}, its check wrote its last line at "
                       f"{line or 'no time yet'}; ")
            quiet(since, f"{record}: its check has written no line", "; when an entry hangs that hung before, report it to the user"
                  if any(line.record == record and line.by_name for line in lines) else "")
        if last["queue"] and not last["running"]:
            status += "no part runs at this moment; "
            quiet(last["log"][:20] if re.match(TIME, last["log"]) else "", "its queue has started nothing")
        if last["queue"]:
            status += far + ("; told to stop after it" if last["stop"] else "")
        else:
            why = last["log"].partition(" ")
            if re.match(r"(stopped|ended): ", why[2]):
                # What was named then is told by itself for as long as it holds.
                stopped = re.sub(r"to be dealt with: .*", "something was to be dealt with", why[2]) + f" (at {why[0]})"
            else:
                stopped = f"its queue is gone without a word, killed or with its machine; its log ends with: {last['log']}"
            if last["running"]:
                stopped += f"; {last['running'][0]} runs on without a queue"
            elif last.get("alone"):
                stopped += "; a check runs there whose script is gone"
            status += f"{far}; {stopped}"
            if last.get("alone") and not last["running"]:  # here alone, since they change from look to look
                status += f": {'; '.join(last['alone'])}"
            if on_its_own:
                self.on_its_own.add(name)
                self.tell(name, "alone", "a check runs there whose script is gone (above): wait until it has ended, or end it by "
                          "its id, before anything else is done there")
            if waiting:
                self.stopped.append((name, f"its queue does not run, and of the {len(lines)} lines of its list {len(waiting)} are "
                                           f"still to run: {stopped}"))
        self.status.append(status)
        for text in last["trouble"]:
            self.tell(name, "list", text)
        if "unreadable" in last:
            self.tell(name, "unreadable", last["unreadable"])
        for kind in WITH_A_START:
            for text in last[kind]:
                self.tell(name, kind, text)
        for number, line in enumerate(lines):
            run = runs[line.record]
            if line in waiting or line.record in last["running"] + last["old"]:  # one of these runs, or ran, again by itself
                continue
            if not run.command and not any(later.runs_as(line) for later in lines[number + 1:]):
                self.unstarted.append(line)
                self.tell(name, "line", f"{line.record}: its record holds no run that started its check: write a further line "
                          f"with the same environment and arguments, for example: add {name} "
                          + shlex.join([_again(line.record, lines), line.environment, *line.arguments]))
        for line in lines:
            run = runs[line.record]
            if run and not line.by_name and run.marked_since and not any(start > run.marked_since for start in last["starts"]):
                self.tell(name, "marked", f"{line.record} ({run.start}): more than half of its entries have a line marked DOES NOT "
                          f"COUNT: stop this machine (stop {name}) and report it to the user; start it after that, or, when its "
                          f"list has nothing left, give dealt {name}")

    def queues(self) -> None:
        """The queues that do not run: each is to be started, but not while something of any machine is to be reported to the user,
        lines of its own that are marked are, or a check runs on there whose script is gone."""
        undone = self.undone
        for name, text in self.stopped:
            if name in self.on_its_own:
                self.tell(name, "waits", f"{text}: start it once that check has ended")
                continue
            if any(notice.kind == "report" or notice.kind == "marked" and notice.machine == name for notice in undone):
                self.tell(name, "waits", f"{text}: start it once what is reported to the user is dealt with")
                continue
            # A start goes by what the machine itself names.  More can be told of it here: its record can be gone there.
            last, given = self.kept["last"][name], self.kept["words"].get(name, {"start": []})["start"]
            named = [text for kind in WITH_A_START for text in last[kind] if NO_STATE not in text]
            self.tell(name, "stopped", text + ("" if {*named} <= {*given} else "; its start needs --dealt-with"))

    def read(self, records: list[Path]) -> None:
        """What tests/mutation_records.py says over the records of all machines together."""
        if not records:
            return
        check, gathered = self.check, f"{self.check.gathered}/"
        try:
            self.code, out = _read(check.directory, check.tests, records)
            report, rest = _named(out)
        except Stop as stop:
            self.unreadable(records, str(stop))
            return
        for kind, texts in zip(WITH_A_START, (report, rest)):
            for text in texts:
                name = text.removeprefix(gathered).partition("/")[0]
                text, gone = self.as_there(name, text), check.machines[name].gone
                if gone and NO_STATE in text:
                    text = text.partition(NO_STATE)[0] + ": no state after, and none can be written, since the machine is gone"
                # An old copy asks for nothing but a report to the user: its line runs again, or its record takes its place.
                if gone or kind == "report" or (name, text.partition(" #")[0]) not in self.old:
                    self.tell(name, kind, text)
        self.output = out
        section = next((text for text in out.split("\n\n") if text.startswith("TO RUN AGAIN BY NAME")), "")
        self.named = {
            check.names[int(line.split()[0]) - 1]: self.short(line.strip())
            for line in section.splitlines()[1:] if line.strip() != "none"}
        _write(check.gathered / "mutation-records-output.txt", self.short(out).encode())

    def unreadable(self, records: list[Path], text: str) -> None:
        """Of which machines the records cannot be read, each read alone; or the text of all together where each can."""
        found = {}
        for name in self.check.machines:
            if own := [record for record in records if record.parent.name == name]:
                try:
                    _named(_read(self.check.directory, self.check.tests, own)[1])
                except Stop as stop:
                    found[name] = str(stop)
        every = len(found) == len({record.parent.name for record in records})
        for name, said in (found or {"": text}).items():
            clone = every and f"{self.check.gathered}/" not in said  # none can be read, and no record is named: that of the PC
            self.tell(self.check.pc if clone else name, "unreadable", self.short(said))

    def as_there(self, name: str, text: str) -> str:
        """A text as the machine itself says it: its record alone, without the quotes that a copy RECORD~2 needs in a command."""
        text = re.sub(r"'([^' ]+)~\d+\.txt'", r"\1.txt", text).replace(f"{self.check.gathered}/{name}/", "")
        return re.sub(r"~\d+\.txt", ".txt", text)

    def short(self, text: str) -> str:
        """A text in which a record is named by its machine."""
        for name in self.check.machines:
            text = text.replace(f"{self.check.gathered}/{name}/", f"{name}:")
        return text

    def numbered(self, words: str) -> list[str]:
        """The names of the entries whose numbers tests/mutation_records.py gives behind these words."""
        found, numbers = re.search(rf"{words}(\d.*)$", self.output, re.MULTILINE), set()
        for piece in found[1].split(", ") if found else ():
            first, _, last = piece.partition(" to ")
            numbers |= {*range(int(first), int(last or first) + 1)}
        return [name for number, name in enumerate(self.check.names, 1) if number in numbers]

    @property
    def without_a_line(self) -> list[str]:
        """The entries without a line that counts."""
        return self.numbered(r"names of the list without a line that counts: \d+: ") if self.output else self.check.names

    def number(self, name: str) -> int:
        return self.check.names.index(name) + 1

    def has_run(self, line: Line) -> bool:
        """Whether a line has started its check, and its control did not fail."""
        run = self.last_run(line.machine, line.record)
        return run is not None and bool(run.command) and not run.failed(self.check.tests)

    def gone_lines(self, name: str) -> None:
        """The lines of a machine that is gone for good that go into the lists of the others, each once: those that have not run."""
        others = [
            line for other, lines in self.lists.items() if other != name for line in lines
            if not self.check.machines[other].gone or self.has_run(line)
        ]
        lines = self.lists[name]
        for number, line in enumerate(lines):
            if not self.has_run(line) and not any(other.runs_as(line) for other in [*lines[number + 1:], *others, *self.moved]):
                self.moved.append(line)
                self.tell(name, "moves", f"goes into the list of another machine, its record by a name that is free there: "
                          f"{line.text}")

    def gone_entries(self, name: str) -> None:
        """The entries of such a machine that go there by their names: those of its lines that ran and have no state after, unless a
        line that has not run yet selects them."""
        missing = self.without_a_line if self.output else []  # while records cannot be read, nothing is known of them
        for line in self.lists[name]:
            if not self.has_run(line):
                continue
            run = self.last_run(name, line.record)
            if _complete(self.check, _copies(self.check.gathered / name, line.record)[-1].read_bytes()):
                continue
            for text in run.lines:
                self.tell(name, "lost", f"{line.record} has no state after, so this line does not count: report it to the user: "
                          + text)
            for entry in missing:  # one that is to run again by name for another reason is told with that (again)
                if entry in line.entries and entry not in {*self.by_name, *self.named} and not self.waits(entry):
                    self.by_name.add(entry)
                    self.tell(name, "moves", f"goes into the list of another machine by its name: {self.number(entry)} {entry!r}")

    def with_the_lowest(self, line: Line) -> bool:
        """Whether a line runs with pytest-xdist 3.8.0, whose lines count for no verdict."""
        return line.environment == self.check.machines[line.machine].second

    def waits(self, entry: str, *, lowest: bool = False) -> list[str]:
        """The lines of the lists that select the entry, with the versions of the check or with the lowest, and have not run yet, or
        run now, or of whose last run the PC has no copy yet, but an old one that waits for it.  With them those of a machine that
        is gone which are told to go into the list of another one, and those that are told to be written again."""
        return [f"{line.machine}:{line.record}, which goes to another machine" for line in self.moved
                if entry in line.entries and not lowest] + [
            f"{line.machine}:{line.record}, which is written again" for line in self.unstarted
            if entry in line.entries and not lowest and not self.with_the_lowest(line)] + [
            f"{line.machine}:{line.record}" for name, lines in self.lists.items() if not self.check.machines[name].gone
            for line in lines if entry in line.entries and self.with_the_lowest(line) == lowest
            and (line.record in self.kept["last"][name]["running"] + self.kept["last"][name]["old"]
                 or self.last_run(name, line.record) is None)
        ]

    def again(self) -> None:
        """The entries that are to run again by name, and what keeps the check from passing though nothing of it runs again."""
        for name, text in self.named.items():
            waits = self.waits(name)
            self.tell("", "waits" if waits else "again",
                      f"runs again by name: {text}" + (f" [in the list: {', '.join(waits)}]" if waits else ""))
        section = next((text for text in self.output.split("\n\n") if text.startswith("OVER ALL RECORDS")), "")
        lowest = self.of_the_lowest()
        for line in section.splitlines():
            found = re.match(r"    (\d+) .*: (?!killed$)\w+$", line)  # one whose lines that count have another verdict
            entry = self.check.names[int(found[1]) - 1] if found else ""
            if (entry and entry not in self.named
                    or line.startswith(("  REPORTED, no verdict", "  a line with a name that the list lacks"))):
                # What is done with one that is killed with that version alone is decided by its failing tests there.
                there = "".join(f"; with pytest-xdist {LOWEST}: {text}" for text in lowest[entry][0]) if entry else ""
                self.tell("", "verdict", f"report it to the user; it stops nothing: {self.short(line.strip())}{there}")

    def of_the_lowest(self) -> dict[str, tuple[list[str], list[str]]]:
        """The lines of each entry with pytest-xdist 3.8.0, each with its run: those that would count but for that version, and
        those that meet the rule of the five tests."""
        section = next((text for text in self.output.split("\n\n") if text.startswith("RUNS WITH PYTEST-XDIST")), "")
        lines, run = {name: ([], []) for name in self.check.names}, ""
        for text in section.splitlines()[1:]:
            if head := re.match(r"  (\S.* #\d+ \([^)]*\)): ", text):
                run = self.as_there(self.check.pc, head[1])
                continue
            line, _, why = text.strip().partition("; would not count: ")
            verdict, _, rest = line.partition(" ")
            for name, (found, five) in lines.items():
                if verdict != "STALE" and rest.startswith(repr(name)):
                    if not why:
                        found.append(f"{line}, in {run}")
                    elif "meets the rule of the five tests" in why:
                        five.append(run)
        return lines

    def with_both(self) -> None:
        """The entries that run with pytest-xdist 3.8.0 as well, until each has a line there that would count but for that version.

        Those are the ones of the versions and every one with a line SURVIVED or BROKEN of a run of the check, whether it counts or
        not, and also when it was cut or no copy holds it any more (plan section 6).  tests/mutation_records.py takes no line of a
        run with 3.8.0 for a verdict, so it misses none, and says nothing of an entry that is killed with the versions of the check
        and not there, nor of one that only the five tests kill there.
        """
        pc = self.check.machines[self.check.pc]
        if not (pc.second and self.lists[pc.name] and self.output):
            return
        for copy in self.reading:  # tests/mutation_records.py says nothing of a line that was cut: it is none of its run
            cut = [line for line in _to_report(copy.read_bytes()) if line.endswith(HOLE)]
            for line in _survived(self.check, self.kept, cut):
                self.tell("", "verdict", f"report it to the user; it stops nothing: {self.short(str(copy))} has this line, which "
                          f"was cut: {line}")
        # Those of a run that is used in no rule, or whose lines are listed apart, are none of them.
        apart = "no state before$|started with --start-anyway|a trial|another commit|pytest-xdist 3|other versions"
        survived = re.findall(
            rf"^    \S+ (?:SURVIVED|BROKEN) (.+): (counts|does not count: (?!{apart}).*)$", self.output, re.MULTILINE)
        asked = {name for name, _ in survived} | {*map(repr, self.kept["survived"])}
        reported = {name for name, status in survived if status == "counts"}
        for name in self.kept["survived"]:
            self.tell("", "verdict", f"report it to the user; it stops nothing: {self.number(name)} {name!r} had a line SURVIVED "
                      "or BROKEN in a record that was replaced or could not be read, or one that was cut")
        records = {line.record for line in self.lists[pc.name]}
        for name, (found, five) in self.of_the_lowest().items():
            for line in found:
                if repr(name) not in reported and not line.startswith("killed"):
                    self.tell(pc.name, "lowest", f"with pytest-xdist {LOWEST} this entry is not killed: report it to the user: "
                              f"{self.number(name)} {line}")
            if len(five) > 1:
                self.tell(pc.name, "lowest", f"with pytest-xdist {LOWEST} a second line meets the rule of the five tests: report "
                          f"it to the user: {self.number(name)} {name!r}: {'; '.join(five)}")
            if found or len(five) > 1 or not (repr(name) in asked or any(entry in name for entry in pc.entries)):
                continue
            if not self.waits(name, lowest=True):
                last = next((line for line in reversed(self.lists[pc.name])
                             if self.with_the_lowest(line) and name in line.entries), None)
                run = self.last_run(pc.name, last.record) if last else None
                if run and (not run.command or run.end in ("", CUT_OFF) or run.failed(self.check.tests)):
                    # That run brought nothing, and is named by itself: one further line serves for it and for all its entries.
                    words = [_again(last.record, self.lists[pc.name]), pc.second, *last.arguments]
                else:
                    record = next(free for free in (f"xdist-{LOWEST}-{number}.txt" for number in itertools.count(1))
                                  if free not in records)
                    records.add(record)
                    words = [record, pc.second, *_alone(self.check, name)]
                self.tell("", "again", f"needs a run with pytest-xdist {LOWEST} as well, and has no line yet that only this "
                          f"version keeps from counting: {self.number(name)} {name!r}: for example: add {pc.name} "
                          + shlex.join(words))

    def net(self, given: dict[str, list[str]]) -> None:
        """What the check still lacks when no list has anything left and nothing else is named, so that it does not end so."""
        held: set[str] = set()
        lacks, without = {*self.numbered("hold not every entry: missing ")}, {*self.without_a_line}
        for name, texts in given.items():
            for line in _list(self.check, name, texts):
                if not line.by_name and (lacks & line.entries or line.entries and line.entries <= without):
                    held |= line.entries
                    to = self.check.pc if self.check.machines[name].gone else name
                    again = [_again(line.record, self.lists[to]), line.environment, *line.arguments]
                    self.tell("", "missing", f"no list has anything left, and no run of this part counts as one: it runs again as "
                              f"a whole, not by the names of its entries: for example: add {to} {shlex.join(again)}")
        if rest := [self.number(name) for name in self.check.names if name in without - held]:
            numbers = self.check.script("mutation_records")._numbers(rest)
            self.tell("", "missing", f"no list has anything left, and no line of these entries counts: {numbers}: "
                      "gathered/mutation-records-output.txt says why of each line; run them again by their names")

    def dealt(self, notice: Notice) -> bool:
        words = self.kept["words"].get(notice.machine, {"start": [], "look": []})
        return notice.text in words["start"] and NO_STATE not in notice.text or notice.text in words["look"]

    @property
    def undone(self) -> list[Notice]:
        return [notice for notice in self.notices if notice.kind not in ONLY_TOLD and not self.dealt(notice)]

    def news(self, before: list) -> bool:
        """Whether it tells what the look before did not."""
        return any([*notice] not in before for notice in self.notices)

    def say(self) -> int:
        """Print the look, and give its exit code."""
        check, undone = self.check, self.undone
        say = [f"{_now()} the look at {len(check.machines)} machines", *self.status, "", "TO BE DONE"]
        for notice in undone:
            first = "report it to the user: " if notice.kind == "report" else ""
            say.append(f"  {_with_the_command(check, notice.machine, self.told(notice, first))}")
        say += [] if undone else ["  nothing"]
        if any(notice.kind == "report" for notice in undone):
            stop = [str(check.directory / "env/bin/python"), "-B", "tests/mutation_machines.py", str(check.file), "stop"]
            say.append("  Something is to be reported to the user"
                       + (f": stop the other machines at once: cd {shlex.quote(str(check.directory / 'clone'))} && "
                          f"{shlex.join(stop)}" if self.running else "; no machine starts another part by itself"))
        for title, rest in (
            ("DEALT WITH, by a word given", [notice for notice in self.notices if self.dealt(notice)]),
            ("TOLD, which stops nothing", [notice for notice in self.notices if notice.kind in ONLY_TOLD]),
        ):
            if rest:
                say += ["", title, *(f"  {self.told(notice)}" for notice in rest)]
        sections = self.short(self.output).split("\n\n")
        for title in ("TO RUN AGAIN BY NAME", "OVER ALL RECORDS", 'LINES "NOT AGAIN"', "RUNS WITH PYTEST-XDIST", "NOT CHECKED"):
            say += [f"\n{section}" for section in sections if section.startswith(title)]
        for title in ("RUNS OF ANOTHER COMMIT", "RUNS STARTED WITH --START-ANYWAY"):
            say += [f"\n{section}" for section in sections if section.startswith(title) and not section.endswith("\n  none")]
        _say(check, "\n".join(say))
        if any(notice.kind == "unreadable" for notice in undone):
            code = UNREADABLE
        elif undone:
            code = TO_BE_DONE
        else:
            code = GOES_ON if self.left or not self.output else self.code
        pc = check.machines[check.pc]
        trial = (f"FILE has no environment with pytest-xdist {LOWEST}" if not pc.second else
                 "" if {*VERSIONS} <= {*pc.entries} else
                 f"by FILE not both entries of the versions run with pytest-xdist {LOWEST}")
        _say(check, f"\nexit code {code}: " + {
            DONE: "every list has run to its end, and tests/mutation_records.py ends with 0"
            + (f"; this is a trial and no check: {trial}" if trial else ""),
            GOES_ON: "nothing is to be done; " + (
                "the check goes on" if self.left else
                "the check has not passed: report it to the user, with the verdicts above that keep it from that"),
            TO_BE_DONE: "something is to be done", UNREADABLE: "records cannot be read",
        }[code])
        return code

    @staticmethod
    def told(notice: Notice, first: str = "") -> str:
        return f"{notice.machine}: {first}{notice.text}" if notice.machine else first + notice.text


def _again(record: str, lines: list[Line]) -> str:
    """A name for the record of a line that runs again, which no line of the list has."""
    stem = re.sub(r"-again(-\d+)?$", "", record.removesuffix(".txt"))
    names = {line.record for line in lines}
    return next(name for name in (f"{stem}-again{number}.txt" for number in ("", *(f"-{n}" for n in range(2, 1000))))
                if name not in names)


def _utc(moment: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


def _seconds(text: str) -> float:
    import calendar

    return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))


def _look(check: Check, minutes: float | None) -> int:
    end = time.monotonic() + 60 * (minutes or 0)
    silent: dict[str, int] = {}
    before: list | None = None
    while True:
        with check.alone() as kept:
            before = kept["told"] if before is None else before  # a second look that waits beside this one has its own
            last = minutes is None or time.monotonic() >= end
            look = Look(check, kept, silent, 1 if last else 2)
            told = [[*notice] for notice in look.notices]
            if last or look.news(before) or not look.goes_on:
                code = look.say()
                kept["told"] = told  # only once it is printed
                return code
            # What is not told any more is news when it comes again.  Of a machine that has not answered once nothing is known.
            before = [notice for notice in before if notice in told or notice[0] in silent]
        time.sleep(min(EVERY, max(end - time.monotonic(), 1)))


def _arguments(argv: list[str]) -> Callable[[], int]:
    """The command, once FILE and the command line are understood."""
    if len(argv) < 2:
        raise ValueError("FILE and a command are missing")
    check, command, rest = Check(Path(argv[0]).resolve()), argv[1], argv[2:]
    if not Path(__file__).resolve().is_relative_to(check.directory.resolve()):  # it would run there as the script of the check
        raise ValueError("FILE is that of another check: this script does not lie in its CHECK/clone")

    def machines(names: list[str]) -> list[str]:
        for name in names:
            if name not in check.machines:  # which is not printed: it can be an address
                raise ValueError(f"no machine of FILE has a name that is given: it has {', '.join(check.machines)}")
            if check.machines[name].gone and command != "dealt":
                raise ValueError(f"FILE says that this machine is gone for good: {name}")
        return names or [name for name, machine in check.machines.items() if not machine.gone]

    if command == "start":
        dealt = "--dealt-with" in rest
        names = [word for word in rest if word != "--dealt-with"]
        if dealt and len(names) != 1:
            raise ValueError("--dealt-with is given for one machine at a time")
        return lambda chosen=machines(names): _start(check, chosen, dealt)
    if command == "look" and (not rest or rest[0] == "--wait" and len(rest) < 3):
        minutes = None if not rest else float(rest[1]) if len(rest) > 1 else float(LONGEST_WAIT)
        if minutes is not None and not 0 < minutes <= LONGEST_WAIT:
            raise ValueError(f"--wait takes more than 0 minutes and at most {LONGEST_WAIT}")
        return lambda: _look(check, minutes)
    if command == "stop":
        return lambda chosen=machines(rest): _tell(check, chosen, "stop")
    if command == "add" and len(rest) > 3:
        return lambda chosen=machines(rest[:1]): _add(check, chosen[0], rest[1:])
    if command == "dealt" and len(rest) == 1:
        return lambda chosen=machines(rest): _give_word(check, chosen[0])
    if command == "replace" and len(rest) == 2:
        return lambda chosen=machines(rest[:1]): _replace(check, chosen[0], rest[1])
    raise ValueError("the command line is not understood")


def _here(command: str, check: Path, request: dict) -> int:
    """Answer the PC in one line, also with a failure, whose text is this script's own."""
    if command == "queue":
        return _queue(check, request)
    try:
        answer = HERE[command](check, request)
    except Stop as stop:
        answer = {"failed": str(stop)}
    except Exception as error:
        answer = {"failed": f"{type(error).__name__}: {error}, in line {_line(error)}"}
    print(json.dumps(answer))
    return DONE


def _line(error: BaseException) -> str:
    return " < ".join(str(frame.lineno) for frame in reversed(traceback.extract_tb(error.__traceback__)))


def main(argv: list[str]) -> int:
    if argv[1:2] == ["--here"]:
        return _here(argv[2], Path(argv[3]), json.loads(argv[4]))
    try:
        run = _arguments(argv[1:])
    except (OSError, ValueError) as error:
        print(f"{error}\n{(__doc__ or '').split(chr(10) * 2)[1]}")
        return REFUSED
    try:
        return run()
    except Trouble as trouble:
        print(trouble)
        return TO_BE_DONE
    except Exception as error:  # its text can hold the command of ssh, so only the kind and the place are printed
        reason = f": {error.strerror}" if isinstance(error, OSError) else ""
        try:
            print(f"tests/mutation_machines.py failed: {type(error).__name__}{reason}, in line {_line(error)}", flush=True)
        except OSError:  # nothing can be printed, as into a file on a full disk: Python would end with an exit code of its own
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return FAILED


if __name__ == "__main__":
    sys.exit(main(sys.argv))
