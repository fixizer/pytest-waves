#!/usr/bin/env python3
"""Read the records of a full mutation check: which lines count, what is to be dealt with, and the verdicts.

Usage
    python -B tests/mutation_records.py --tests N RECORD ...
    Exit codes: 0 when the runs without words of the commit of the check, with
    its versions, neither started with --start-anyway nor a trial, hold every
    entry of the list, every entry has the verdict "killed", no entry is to run
    again by name and no line of a run of the commit of the check or without a
    state before, but those started with --start-anyway and the trials, has a
    name that the list lacks; 1 when not; 2 when the script cannot do its
    work, as with a list that holds no entry.

The records are those that tests/mutation_part.py of this commit writes (the
form 4 of the record).  N is the number of tests of the suite at the commit of
the checkout that this script is in, whose list it reads
(tests/mutation_check.py): that commit is the commit of the check.  The script
starts no run and changes nothing.  Section 6 of
docs/design/pytest-waves-architecture-plan.md gives the rules that it applies
and when it is run: on each machine of the check after each part, on the
records of that machine so far, before its next part starts; on the records of
all machines at each look at the check; and at the end on all of them.

A check can run on several machines at the same time.  The records of each lie
in a directory of their own, and the script takes the records of one
directory, however its path is written, for those of one machine; the directory
is that in which the file itself lies, also when it is given through a link.
What a state shows of a machine (a stray file, a directory or a process of a
check, a tree that is not clean) is named for that machine, and only a later
state before of the same machine clears it; only a run of the same machine
counts as one that started its check before the --state form wrote the state
after of a run; and only the controls of the same machine measure how long a
run took (below).  All else is read over the records of all machines together,
whose clocks have to agree.

A record can hold several runs of tests/mutation_part.py, which appends.  For
each run, in the order in which they started, the script says what it is (a
part K/N of the whole list, a run of the whole list, a run by name, which is a
run with words whatever --part it has, a state alone, a start that was
refused, a run that did not start its check, a start with --start-anyway, or
a trial, which docs/design/part_trials.py made; ``--workers N`` is no word and
changes nothing of what a run holds); the commit, the Python and ``pip list``
of its states, and whether its state after agrees with its state before; what
a state shows that must not be; the first line of the check and the line of
the control with its number and with what the samples of its run showed; how
the run ended; and for each line of an entry whether it counts, with the
reasons when it does not, and the line "not again" before it, where the check
wrote one.

How a record is read.  Every line of a record is a line of
tests/mutation_part.py in a form that it writes (a sample and a "this run" line
whole, with the reasons that the script gives, so that a line that a later
write continued is none of them), a line of the check with the mark "| " in
front of it, a line of a state, or a line that was cut: a line that ends with
the mark " <<the line was cut here>>", or the last line of a record without its
end.  A file with any other line is no record, and so is a file whose first
line that was not cut is no command line of tests/mutation_part.py.  The
script's own lines are read as what they are wherever they stand, and the lines
of the check by their mark: among those, the line of the control and of an
entry, the failing tests that follow the line of an entry "killed" (up to the
next line of the check that is no failing test, a "this run" line between them
or not), the line "not again: ..." of an entry, which stands right before its
line, the first line (the first of the form "part K/N: entries ..." before the
line of the control) and the tally are read by the forms that the check prints,
and all else is output and read as nothing.  A line of a late signal N is one
of the script only with the exit code 128 + N, a command line only where it can
be split, into three words at least (the Python, the script and RECORD), the
second of which is tests/mutation_part.py or docs/design/part_trials.py by its
name, and a line that was not cut only where it is UTF-8, which the script
writes with what cannot be written replaced, and has no control character, for
each of which the script writes "?": a machine that went down can leave zeros
in the place of what it had not written yet.  The script lists the files of the
eight names of a sample or a "this run" line separated by ", ", so a path that
holds a "," reads, and one that holds ", " is read as the paths that its pieces
are, or makes the file no record.  Of a state alone, its state and its lines
"tests/mutation_part.py failed" are read.  A line of pytest's output that reads
like one of those forms cannot be told from one, and one that ends with the
mark of a cut is counted among the lines that were cut of its run, which
changes nothing else.  The first "this run" line after the line of the control
or of an entry, and before the next such line, is that line's.  A line that was
cut is no line of its run: a line of an entry whose "this run" line was cut has
none, a state that was cut is none, and a run whose ``command:`` line was cut,
or cannot be split, did not start its check.  The state before of a run is the
one that stands right after its first line, and its state after the first state
after that; a run with more states than a part writes has no state after.  A
state is one only with every line that tests/mutation_part.py writes for its
kind, in that order, and with no answer that could not be read ("not read:
...").  An empty file holds no run, and neither does one that holds only lines
that were cut, such as the beginning of its first line; the script says so of
each.  A file that is an output of this script is left out, and the script says
so.  A record of an older tests/mutation_part.py, whose first line names no form
or an older one, or is its state before (32206b2 and 696098a), is not read, and
neither is a record of another form.

Lines are ordered across records by what the records hold: by their times, and
in one second by the start of their runs, their places in their records, the
first lines of their runs and last all the lines of their runs as they stand,
never by the names of the files; the order across runs is that of the wall
clock, which is assumed not to go back between two runs.

The measure of the versions is the run without words that started first, a part
or a run of the whole list, of the commit of the check, neither started with
--start-anyway nor a trial; where the records hold no such run, it is the run
that started its check first, of those with a state before, neither started
with --start-anyway nor a trial nor with pytest-xdist 3.8.0, which the first
run of a machine can have; and where every run has 3.8.0, there is no measure.
A run with the same version of Python and the same ``pip list`` has the
versions of the check.  A run whose ``pip list`` differs from it in
pytest-xdist 3.8.0 only is a run with 3.8.0, as is one with 3.8.0 where there
is no measure: its lines are listed apart and do not count for a verdict, each
with every other reason for which it would not count, the rule of the five
tests among them.  No line of any other run counts.  Runs of another commit
than the checkout's are listed apart as well and get no verdict: their lines
hold only by the rule of plan section 6 for a later commit, which
tests/mutation_list.py and a look at the tests judge.  A run started with
--start-anyway and a trial, which are told by their command line as well, also
where the state before is none, are listed with their lines and used in no
rule: what their states show of the machine is still named, what concerns their
lines is not.  Every run whose command line is that of
docs/design/part_trials.py is a trial.  A line STALE of any other run of the
commit of the check, with whatever versions, reports its entry; that of a run
of another commit is only listed.  A run without a state before (records
changed by hand: a run without the option does not start without one) is read
as a run of the commit of the check for its lines STALE and for a name that the
list lacks, the safe side (the user's decision of 2026-12-16).

A part that was cut off before the line of its control (by a signal, by a kill
of its group or a restart, or by a record that filled before it) is a part that
is cut off: its entries run again by name.  Of a signal and a failure of
tests/mutation_part.py, whichever comes first ends a run, so a failure line
after the line of a cut-off, which only a record changed by hand holds, does
not make it a run whose script failed.  A crash of tests/mutation_part.py that
writes nothing reads the same, which only the exit code of its command shows.
A control that failed, that is ``ok`` with a test less, or that is missing
because the check ended with an exit code before it or because
tests/mutation_part.py failed before it, is named until its part has run again:
until a later run of the commit of the check with the same arguments and
versions, neither started with --start-anyway nor a trial, has started its
check, whatever the control of that run shows, which this rule names in turn
(the user's decision of 2026-12-16).  Two runs have the same arguments here
whatever number of ``--workers`` each has, but for one that the check refuses.
A run that selects no entry (a --part or a --workers that the check refuses,
an empty part, words that select nothing) needs no control and gets no name
for a missing one: no line of it can count, and no run with the same arguments
can show a control (the user's decision of 2026-12-16).
Every line "tests/mutation_part.py failed" of a run neither started with
--start-anyway nor a trial is reported to the user, wherever it stands (before
the command: line, before the line of the control or after it, after the check
ended, or in a state alone), since the same script runs every part (the user's
decision of 2026-12-16).  Besides, a failure before the line of the control is
also a control that failed, one before the command: line also a run that did
not start its check, and after the line of the control the lines before the
failure are read as those of any run.  A run by name with pytest-xdist 3.8.0
that was cut off is named until a later run of the commit of the check with the
same arguments, as above, and versions, neither started with --start-anyway nor
a trial, has ended with its exit code.  A run that did not start its check is
named until a run of the same command line, but for its record, neither started
with --start-anyway nor a trial, has started its check.  A run without a state
before is reported, and nothing more is named for it but the reports of its
failure lines and its lines STALE (the user's decision of 2026-12-16); what its
state after and its samples show is named as for any run.

An entry whose line counts runs once more by name when its run took more than
twice as long as the shortest run of a control of its machine that reported
every test of the suite as passed, in a run of the commit of the check with its
versions, neither started with --start-anyway nor a trial, although at most a
tenth of the tests failed under it and no line "not again" belongs to it (the
user's decision of 2026-12-26; the two exceptions are the reviewer's):
work of another system on the machine, such as that of Windows beside WSL,
slows the tests down and shows in no figure of a sample.  The line goes on
counting, and the next line of the entry that counts ends this, however long
its run took.  The rule does not see such work where a run took less than twice
as long, nor where more tests fail or none of them fails again in the second
look, which makes a run longer by itself.

Then it names what is to be dealt with before the next part starts, with or
without a report to the user, and the entries that are to run again by name,
each with its rule; and over all records: whether the runs without words of the
commit of the check, with its versions, neither started with --start-anyway nor
a trial, together hold every entry of the list, which of them hold the same
entries, whether every name of the list has a line that counts, whether a line
of a run of the commit of the check or without a state before, but those
started with --start-anyway and the trials, has a name that the list lacks, the
verdict of each entry, the entries that are reported to the user without a
verdict, the lines "not again" with whether the line of their entry counts (the
report of the check names the entries whose line does), and for each part what
architecture section 7 records of it.  What is to be dealt with does not change
the exit code by itself.

The exit code is 2, with one line that says why, when the script cannot do
its work: git cannot be run, the tree of its own checkout is not clean (read
as tests/mutation_part.py reads it, without a lock in .git, without the
variables of git of the environment, with ``-c core.fsmonitor=false`` and with
the limit of a command of the state and the wait after it), the list of its
checkout holds no entry (the user's decision of 2026-12-16), a file is no
record or a record of an older tests/mutation_part.py, or a run that started
its check stands twice among what was given (the same start, the same command
line, and the lines of one those of the other or their beginning, the last of
them perhaps cut, also inside a character, as in a copy made before the check
started, which reads as a run that did not start).

Start it with ``python -B`` in the clone of the check, with the Python of the
check's environment.  It only reads there, so it may run beside a part; leave
out the record of that part, which has no state after yet and would be named for
it, as tests/mutation_machines.py does.
"""
from __future__ import annotations

import functools
import importlib.util
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = Path(__file__).resolve().with_name("mutation_check.py")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutation_part as part  # noqa: E402  the form of the record is that of the script of this commit

#: The tests that a file of the eight names in the temporary directory or above it makes fail or skip (plan section
#: 6): an entry whose line lists only some of them, and at most five failing tests, runs again by name.
FIVE = frozenset(
    {
        "tests/test_node_ids.py::"
        "test_two_services_whose_only_configuration_file_is_in_the_first_are_a_configuration_error[sequential]",
        "tests/test_node_ids.py::"
        "test_two_services_whose_only_configuration_file_is_in_the_first_are_a_configuration_error[parallel]",
        "tests/test_node_ids.py::test_file_that_lf_skips_counts[sequential]",
        "tests/test_node_ids.py::test_file_that_lf_skips_counts[parallel]",
        "tests/test_registration.py::test_plugin_can_be_blocked_by_its_name",
    }
)

#: The lowest supported version of pytest-xdist, with which some entries run as well.
LOWEST = "3.8.0"
TIME = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (.*)")
HEADER = re.compile(r"tests/mutation_part\.py, form (\d+), (a part|a state alone): (.*)")
OLD_HEADER = re.compile(r"tests/mutation_part\.py, (a part|a state alone): .*")
#: A file of the eight names, and the files of a sample or of a run as the script lists them.
_FILE = r"/(?:(?:[^,]|,(?! ))*/)?(?:" + "|".join(re.escape(name) for name in part.CONFIGURATION_FILES) + r")"
_FILES = rf"(?:none|{_FILE}(?:, {_FILE})*)"
#: A reason why a run does not count, as the "this run" line gives it.
_REASON = "|".join(
    [re.escape(part.FILE_REASON).replace(r"\{\}", rf"{_FILE}(?:, {_FILE})*"), *map(re.escape, part.REASONS)]
)
#: The lines of the script, besides its command line and its states; a sample and a "this run" line in the whole form
#: that the script writes, so that a line that a later write continued is none.
SCRIPT_LINES = {
    "refused": re.compile(r"start refused, exit code 2: (.+)"),
    "anyway": re.compile(r"started with --start-anyway although: (.+)"),
    "command": re.compile(r"command: (.*)"),
    "sample": re.compile(
        r"sample: load \d+\.\d\d, waited for a processor (?:not known|-?\d+\.\d s), memory available -?\d+ MB, "
        rf"out-of-memory kills -?\d+, temporary directory -?\d+ MB free, configuration files: ({_FILES})"
    ),
    "this run": re.compile(
        r"this run: -?\d+ s, \d+ samples at most \d+\.\d s apart, load at most \d+\.\d\d, waited for a processor "
        r"(?:not known|-?\d+\.\d s), memory available at least -?\d+ MB, out-of-memory kills -?\d+, temporary "
        rf"directory at least -?\d+ MB free, configuration files: {_FILES}(?:; DOES NOT COUNT: (?:{_REASON})(?:; "
        rf"(?:{_REASON}))*)?"
    ),
    "cut off": re.compile(r"cut off by signal (\d+)"),
    "exit code": re.compile(r"exit code: (-?\d+)"),
    "otherwise": re.compile(
        r"the check ended otherwise, (by signal \d+|with exit code -?\d+): tests/mutation_part\.py exits with 4"
    ),
    "failed": re.compile(r"tests/mutation_part\.py failed: (.*)"),
    "late": re.compile(r"signal (\d+) came after the end of the check: tests/mutation_part\.py exits with (\d+)"),
}
#: Marks the line of a run that was cut, among the lines with which _twice compares two runs.
PARTIAL = "\0"
#: What a byte that is not UTF-8 reads as.
NOT_UTF8 = re.compile("[\udc80-\udcff]")
#: The first line of an output of this script: of a reading, of one that could not do its work, or of its usage.
OUTPUT = re.compile(
    r"checkout: [0-9a-f]{40,64}, the commit of the check; .*|cannot read: .*|cannot read the records: .*"
    r"|give --tests N and one record or more"
)
#: The numbers that tests/mutation_check.py takes for ``--workers``.
WORKERS = re.compile(r"[1-9]\d*")
#: The forms of the lines of the check that are read.
CONTROL = re.compile(r"(ok|FAILED) +control \(no change\): (.*)")
ENTRY = re.compile(r"(killed|SURVIVED|STALE|BROKEN) +(.+)")
ENDINGS = {
    "killed": re.compile(r"tests failed: (\d+)"),
    "SURVIVED": re.compile(r"all tests passed"),
    "STALE": re.compile(r"the text stands \d+ times in \S+"),
    "BROKEN": re.compile(r"pytest ended with exit code -?\d+ and no test result"),
}
FIRST = re.compile(r"part (\d+)/(\d+): entries (\d+) to (\d+) of the (\d+) selected")
#: The line of an entry of which no test that failed in its first run failed in the second look at it.
NOT_AGAIN = re.compile(r"not again: (.+): failed with -n \d+ and in no second look: (.+)")

NOT_CHECKED = (
    "whether a test that failed under an entry, or what it uses from tests/conftest.py or from its own module, "
    "changed since a line of an earlier commit (the third condition of plan section 6 for a later commit): judged by "
    "hand",
    "what the limits of a run do not catch: a condition shorter than the 15 seconds between two samples, and load on "
    "other cores (plan section 6)",
    "that the commit of the check is the reviewed one, and that the versions of the measure are those of CI's latest "
    "job",
    'that "worker ends with the configuration error itself" and "worker writes the configuration error into the '
    'channel and ends with it as well" have their lines with pytest-xdist 3.8.0 (plan section 6; the look of '
    "tests/mutation_machines.py names one that has none)",
    "that an entry that survived has its line with pytest-xdist 3.8.0 (plan section 6; the same look names it)",
    "that a line of pytest's output that reads like a line of the check is none",
    "that the clocks of the machines agree, by which the lines of an entry are ordered",
)


class Unreadable(Exception):
    """The script cannot do its work."""


@dataclass
class Item:
    """A line of a record, with the lines that continue it (a state has them); a line that was cut has no time."""

    record: int
    position: int
    time: str
    text: str
    check: bool
    more: list[str] = field(default_factory=list)
    cut: bool = False
    #: The start of its run, the first line of its run, and the lines of its run.
    start: str = ""
    first: str = ""
    whole: str = ""

    @property
    def order(self) -> tuple[str, str, int, str, str]:
        """The order across records: the time, the start of the run, the place in its record, the run's first line,
        and last the lines of the run, so that no name or path of a file decides."""
        return self.time, self.start, self.position, self.first, self.whole


@dataclass
class State:
    label: str
    time: str
    kind: str
    fields: dict[str, list[str]]
    #: The place of its line in the order across records.
    order: tuple[str, str, int, str, str]

    def value(self, key: str) -> str:
        return self.fields[key][0]

    @property
    def commit(self) -> str:
        return self.value(part.COMMIT)

    @property
    def clean(self) -> bool:
        return self.value(part.STATUS) == "empty" and self.value(part.HIDDEN) == "none"

    @property
    def python(self) -> str:
        return self.value(part.PYTHON)

    @property
    def version(self) -> str:
        return self.python.rsplit(" ", 1)[-1]

    @property
    def pip(self) -> tuple[str, ...]:
        return tuple(line for line in self.fields[part.PIP][1:] if line.strip())

    @property
    def anyway(self) -> bool:
        return self.kind == "before" and self.value(part.OPTION).startswith("yes")

    @property
    def directory(self) -> str:
        return self.value(part.DIRECTORY)

    @property
    def given(self) -> bool:
        return self.directory.endswith(part.GIVEN)

    @property
    def elsewhere(self) -> bool:
        """The temporary directory is not /tmp, and was not given by the helper."""
        return not self.given and self.directory != str(part.TEMPORARY)

    def listed(self, key: str) -> list[str]:
        value = self.fields[key]
        if key == part.PROCESSES:
            return [line for line in value[1:] if line.strip()]
        return [] if value[0] in ("", "none") else value[0].split(", ")

    @property
    def files(self) -> list[str]:
        return self.listed(part.FILES)

    @property
    def directories(self) -> list[str]:
        return self.listed(part.DIRECTORIES)

    @property
    def processes(self) -> list[str]:
        return self.listed(part.PROCESSES)

    def hindrances(self) -> list[str]:
        """The reasons of the refusal that the state shows; a trial's directory is none."""
        return [
            reason
            for reason, holds in (
                ("a tree that is not clean", not self.clean),
                ("a file of the eight names", bool(self.files)),
                ("a directory of a check", bool(self.directories)),
                ("a process of a check", bool(self.processes)),
                ("a temporary directory that is not /tmp", self.elsewhere),
            )
            if holds
        ]


@dataclass
class Line:
    """The line of an entry."""

    run: Run
    item: Item
    verdict: str
    name: str
    known: bool
    failed: int | None
    listed: list[str] = field(default_factory=list)
    more: bool = False
    this_run: Item | None = None
    reasons: list[str] = field(default_factory=list)
    sampled: list[str] = field(default_factory=list)
    why: list[str] = field(default_factory=list)
    sent_back: bool = False
    #: Why the entry runs again by name for the time that its run took, or nothing (_long).
    long: str = ""

    @property
    def counts(self) -> bool:
        return not self.why

    @property
    def not_again(self) -> bool:
        """Whether a line "not again" of its run is of this entry."""
        return any(name == self.name for _, name, _ in self.run.not_again)

    @property
    def tests(self) -> str:
        if self.verdict != "killed":
            return ""
        return f" ({self.failed} failing: " + ", ".join(self.listed) + (", ..." if self.more else "") + ")"


@dataclass
class Run:
    record: Path
    number: int
    header: Item
    kind: str
    command_text: str
    raw: list[str] = field(default_factory=list)
    before: State | None = None
    after: State | None = None
    after_from_state_alone: Run | None = None
    taken: bool = False
    no_after_any_more: bool = False
    refused: str | None = None
    command: Item | None = None
    command_cut: bool = False
    arguments: list[str] | None = None
    part: tuple[int, int] | None = None
    part_refused: bool = False
    words: list[str] = field(default_factory=list)
    first: Item | None = None
    first_numbers: tuple[int, ...] | None = None
    control: Item | None = None
    control_number: int | None = None
    control_run: Item | None = None
    lines: list[Line] = field(default_factory=list)
    #: The lines "not again": each with the name of its entry and the tests that it names.
    not_again: list[tuple[Item, str, str]] = field(default_factory=list)
    samples: list[tuple[Item, list[str]]] = field(default_factory=list)
    exit_code: int | None = None
    cut_off: int | None = None
    otherwise: str | None = None
    #: What the first failure line of the run says, and every failure line.
    failed: str | None = None
    failures: list[Item] = field(default_factory=list)
    #: The first line that says that the check ended: by a signal, or with its exit code.
    ended: Item | None = None
    late: int | None = None
    cut_lines: int = 0
    end: str = ""
    versions: str = ""
    voids: list[str] = field(default_factory=list)
    held: list[int] = field(default_factory=list)

    @functools.cached_property
    def machine(self) -> Path:
        """The directory of the record, which stands for the machine: the records of each lie in one of their own."""
        return self.record.resolve().parent

    @property
    def start(self) -> str:
        return self.header.time

    @property
    def started(self) -> bool:
        """Whether the check was started."""
        return self.kind == "a part" and self.refused is None and self.arguments is not None and not self.command_cut

    @property
    def selection(self) -> list[str]:
        """The arguments of the check without ``--workers N``: what they select, on whatever machine.

        A number that the check refuses stays among them, since with it they select nothing.
        """
        return _selection(self.arguments or [])

    @property
    def shown(self) -> list[str]:
        """The words of the command line of the run, which a record holds only where they can be split."""
        return _words(self.command_text) or []

    @property
    def anyway(self) -> bool:
        """Started with --start-anyway: its state before says so, or its command line, as where that state is none."""
        words = self.shown
        options = words[: words.index("--")] if "--" in words else words
        return (self.before is not None and self.before.anyway) or part.ANYWAY in options

    @property
    def trial(self) -> bool:
        """Made through docs/design/part_trials.py: its command line says so, or its state before (tempdir)."""
        words = self.shown
        helper = len(words) > 1 and Path(words[1]).name == part.HELPER
        return (self.before is not None and self.before.given) or helper

    @property
    def cut_before_control(self) -> bool:
        """Cut off before the line of its control: no failure of the script and no exit code of the check before it.

        A signal, a kill of the group, a restart, or a record that filled before the control: a part that is cut off.
        """
        return (
            self.started and self.control is None and self.failed is None and self.exit_code is None
            and not self.part_refused
        )

    def where_failed(self, item: Item) -> str:
        """Where a failure line of the run stands."""
        if self.kind != "a part":
            return "in a state alone (the --state form)"
        if self.command is None or item.position < self.command.position:
            return "before the command: line of the run"
        if self.ended is not None and item.position > self.ended.position:
            return "after the check ended"
        if self.control is not None and item.position > self.control.position:
            return "after the line of its control"
        return "before the line of its control"

    @property
    def key(self) -> tuple[str, ...] | None:
        """The command line of the run without its RECORD: the Python, the options and the arguments of the check."""
        words = self.shown
        return (words[0], *words[3:]) if len(words) > 2 else None

    @property
    def control_ok(self) -> bool:
        return self.control is not None and self.control.text.startswith("ok ")

    def describe(self) -> str:
        if self.kind != "a part":
            return "a state alone"
        if self.refused is not None:
            return "a start that was refused"
        if not self.started:
            what = "a trial" if self.trial else f"a start with {part.ANYWAY}" if self.anyway else "a run"
            return f"{what} that did not start its check" + (" (its command line was cut)" if self.command_cut else "")
        if self.part_refused:
            what = "a run whose --part or --workers the check refuses"
        elif self.words:
            what = "a run by name" + (f" with --part {self.part[0]}/{self.part[1]}" if self.part else "")
        elif self.part:
            what = f"part {self.part[0]}/{self.part[1]} of the whole list"
        else:
            what = "a run of the whole list"
        return what + (", started with --start-anyway" if self.anyway else "") + (", a trial" if self.trial else "")

    @property
    def name(self) -> str:
        return f"{self.record} #{self.number} ({self.start})"


def main(argv: list[str]) -> int:
    try:
        tests, paths = _arguments(argv[1:])
    except ValueError as error:
        print(error)
        print(__doc__.split("\n\n")[1])
        return 2
    try:
        head = _head()
        entries = _list()
        runs: list[Run] = []
        notes: list[str] = []
        order = sorted(range(len(paths)), key=lambda index: (str(paths[index].resolve()), index))
        for rank, index in enumerate(order):
            runs += _runs(paths[index], rank, notes)
        _twice(runs)
        runs.sort(key=lambda run: run.header.order)
        return _report(entries, head, tests, paths, runs, notes)
    except Unreadable as error:
        print(f"cannot read: {error}")
        return 2
    except Exception as error:  # a failure of this script: it cannot do its work
        frame = error.__traceback__
        while frame is not None and frame.tb_next is not None:
            frame = frame.tb_next
        where = f" (line {frame.tb_lineno} of tests/mutation_records.py)" if frame is not None else ""
        print(f"cannot read the records: {error!r}{where}")
        return 2


def _arguments(arguments: list[str]) -> tuple[int, list[Path]]:
    if len(arguments) < 3 or arguments[0] != "--tests" or not arguments[1].isdigit():
        raise ValueError("give --tests N and one record or more")
    return int(arguments[1]), [Path(argument) for argument in arguments[2:]]


def _git(*arguments: str, errors_matter: bool = False) -> str:
    answer, failure = _answer("git", "--no-optional-locks", *arguments, errors_matter=errors_matter)
    if failure is not None:
        raise Unreadable(failure)
    return answer


def _answer(*command: str, errors_matter: bool = False) -> tuple[str, str | None]:
    """The answer of a command that reads the checkout, or how it failed.

    As tests/mutation_part.py reads a clone: without the variables of git of the environment (GIT_DIR and the
    others would point it elsewhere), with ``-c core.fsmonitor=false`` for git, within the limit of a command of the
    state, after which its whole process group is ended and it is waited for at most AFTER_KILL seconds more, and,
    with ``errors_matter``, a command that writes to its error output read as one that failed, as git status is; but
    without setpriv, since it starts no part: a command that hangs outlives this script when a signal ends the script
    before the limit.
    """
    if command[0] == "git" and "core.fsmonitor=false" not in command:
        command = ("git", "-c", "core.fsmonitor=false", *command[1:])
    environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    shown = " ".join(command)
    try:
        process = subprocess.Popen(
            command, cwd=REPO, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            errors="replace", env=environment, process_group=0,
        )
    except OSError as error:
        return "", f"git cannot be run: {error}"
    try:
        stdout, stderr = process.communicate(timeout=part.LIMIT)
    except subprocess.TimeoutExpired:
        part._end_group(process)  # its group killed, and a bounded wait after it, as for a command of the state
        return "", f"{shown} did not end within {part.LIMIT} s"
    first = next((line.strip() for line in stderr.splitlines() if line.strip()), "")
    if process.returncode != 0:
        return "", f"{shown} ended with exit code {process.returncode}" + (f": {first}" if first else "")
    if errors_matter and first:
        return "", f"{shown} wrote to its error output: {first}"
    return stdout, None


def _head() -> str:
    """The commit of the checkout, whose tree has to be clean, as tests/mutation_part.py reads it."""
    status = _git("status", "--porcelain", "--untracked-files=all", errors_matter=True).strip("\n")
    hidden, failure = part._hidden(_answer)
    if failure is not None:
        raise Unreadable(f"the tree of this checkout cannot be read: {failure}")
    if status or hidden:
        shown = "; ".join((status.splitlines() + hidden)[:5])
        raise Unreadable(f"the tree of this checkout is not clean ({shown}): its list is not that of its commit")
    return _git("rev-parse", "HEAD").strip()


def _list() -> list[str]:
    spec = importlib.util.spec_from_file_location("mutation_check_of_the_checkout", CHECK)
    if spec is None or spec.loader is None:
        raise Unreadable(f"{CHECK} cannot be read")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        entries = [entry.name for entry in module.MUTATIONS]
    except Exception as error:
        raise Unreadable(f"{CHECK}: {error!r}") from error
    if not entries:
        raise Unreadable(f"{CHECK}: its list MUTATIONS holds no entry")
    return entries


def _items(path: Path, number: int, notes: list[str]) -> list[Item]:
    """The lines of a record; a line that was cut is an item marked as cut, with nothing else read of it."""
    try:
        data = path.read_bytes()
    except OSError as error:
        raise Unreadable(f"{path}: {error}") from error
    if not data:
        notes.append(f"{path} is empty: it holds no run")
        return []
    # The script writes UTF-8, with what cannot be written replaced: a byte that is not UTF-8 stands only in a line
    # that was cut, perhaps inside a character, where it reads as U+FFFD.
    pieces = data.decode("utf-8", "surrogateescape").split("\n")
    ended = pieces[-1] == ""
    if ended:
        pieces.pop()

    def cut(position: int) -> bool:
        return pieces[position].endswith(part.CUT) or (not ended and position == len(pieces) - 1)

    first = next((pieces[position] for position in range(len(pieces)) if not cut(position)), "")
    if OUTPUT.fullmatch(first):
        notes.append(f"{path} is an output of this script: it is left out")
        return []
    found = TIME.fullmatch(first)
    if found and (OLD_HEADER.fullmatch(found[2]) or found[2].startswith("state ")):
        raise Unreadable(f"{path}: a record of an older tests/mutation_part.py, which this script does not read")
    if found and HEADER.fullmatch(found[2]) and int(HEADER.fullmatch(found[2])[1]) < part.FORM:
        raise Unreadable(f"{path}: a record of an older tests/mutation_part.py, which this script does not read")
    if found and HEADER.fullmatch(found[2]) and int(HEADER.fullmatch(found[2])[1]) != part.FORM:
        raise Unreadable(f"{path}: a record of another form of tests/mutation_part.py, which this script does not read")
    items: list[Item] = []
    state: Item | None = None
    for position, piece in enumerate(pieces):
        if cut(position):
            if state is not None and piece.startswith(" "):
                state.cut = True  # a line of the state was cut, also inside its indentation: the state is none
            items.append(Item(number, position, "", NOT_UTF8.sub("\ufffd", piece), False, cut=True))
            state = None
            continue
        if NOT_UTF8.search(piece):
            raise Unreadable(f"{path}, line {position + 1}: a line that is not UTF-8, which the script does not write")
        if part.CONTROL.search(piece):  # zeros, where the machine went down
            raise Unreadable(f"{path}, line {position + 1}: a line with a control character, which the script does not write")
        if piece.startswith("    "):
            if state is None:
                raise Unreadable(f"{path}, line {position + 1}: a line that continues none")
            state.more.append(piece[4:])
            continue
        found = TIME.fullmatch(piece)
        if found is None or not _time(found[1]):
            raise Unreadable(f"{path}, line {position + 1}: no line of tests/mutation_part.py")
        content = found[2]
        if content.startswith(part.MARK):
            items.append(Item(number, position, found[1], content[len(part.MARK) :], True))
            state = None
            continue
        header = HEADER.fullmatch(content)
        if not ((header and int(header[1]) == part.FORM) or content.startswith("state ") or _written(content)):
            raise Unreadable(f"{path}, line {position + 1}: no line of tests/mutation_part.py in a form that it writes")
        words = (_words(header[3]) or []) if header else []
        if header and (len(words) < 3 or Path(words[1]).name not in (part.SCRIPT.name, part.HELPER)):
            raise Unreadable(f"{path}, line {position + 1}: a command line that is none of tests/mutation_part.py "
                             "(it cannot be split, or lacks the Python, the script or its helper, and RECORD)")
        item = Item(number, position, found[1], content, False)
        items.append(item)
        state = item if content.startswith("state ") else None
    return items


def _written(content: str) -> bool:
    """A line of the script besides its command line and its states; that of a late signal N exits with 128 + N."""
    for kind, form in SCRIPT_LINES.items():
        found = form.fullmatch(content)
        if found is not None and (kind != "late" or int(found[2]) == 128 + int(found[1])):
            return True
    return False


def _words(text: str) -> list[str] | None:
    """The words of a command line, or None where it cannot be split."""
    try:
        return shlex.split(text)
    except ValueError:
        return None


def _time(text: str) -> bool:
    try:
        datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _runs(path: Path, number: int, notes: list[str]) -> list[Run]:
    items = _items(path, number, notes)
    groups: list[list[Item]] = []
    for item in items:
        if not item.cut and not item.check and HEADER.fullmatch(item.text):
            groups.append([item])
        elif groups:
            groups[-1].append(item)
        elif not item.cut:
            raise Unreadable(f"{path}: its first line is no command line of tests/mutation_part.py")
    if items and not groups:
        notes.append(f"{path} holds only lines that were cut: it holds no run")
    runs = [_run(path, index + 1, group) for index, group in enumerate(groups)]
    # A run without its state after takes the first state alone after it that is a state, unless a run that
    # started its check stands between the two.
    for index, run in enumerate(runs):
        if not run.started or run.after is not None:
            continue
        for following in runs[index + 1 :]:
            if following.started:
                run.no_after_any_more = True
                break
            if following.kind == "a state alone" and following.before is not None and not following.taken:
                if following.before.given and not run.trial:
                    continue  # a state alone through the helper is the state after of a trial only
                run.after = following.before
                run.after_from_state_alone = following
                following.taken = True
                break
    return runs


def _run(path: Path, number: int, items: list[Item]) -> Run:
    header = items[0]
    found = HEADER.fullmatch(header.text)
    assert found is not None
    run = Run(path, number, header, found[2], found[3])
    # The physical lines of the run as they stand in the record, a line that was cut marked as partial.
    run.raw = []
    for item in items:
        if item.cut and not item.time:  # a piece that was cut (a state with a cut line keeps its time and lines)
            run.raw.append(item.text.removesuffix(part.CUT) + PARTIAL)
        else:
            run.raw.append(f"{item.time} {part.MARK if item.check else ''}{item.text}")
            run.raw += ["    " + more for more in item.more]
    whole = "\n".join(run.raw)
    for item in items:
        item.start, item.first, item.whole = header.time, header.text, whole
    run.end = next((item.time for item in reversed(items) if item.time), header.time)
    states = [item for item in items[1:] if not item.check and item.text.startswith("state ")]
    if run.kind == "a state alone":
        run.before = _state(states[0], "alone") if states else None
    else:
        # The state before stands right after the first line of the run, whole or not; the first state after that is
        # the state after.  More states than that a part does not write, and then none is taken for its state after.
        if states and states[0] is items[1]:
            run.before = _state(states.pop(0), "before")
        run.after = _state(states[0], "after") if len(states) == 1 else None
    if run.kind != "a part":
        for item in items[1:]:  # of a state alone, its failure lines are read as well
            if not item.cut and not item.check and SCRIPT_LINES["failed"].fullmatch(item.text):
                run.failures.append(item)
        if run.failures:
            run.failed = SCRIPT_LINES["failed"].fullmatch(run.failures[0].text)[1]
        return run
    #: The line of the control, or the line of an entry, that waits for its "this run" line.
    waiting: Line | Item | None = None
    #: The line of an entry "killed" whose failing tests are being read.
    listing: Line | None = None
    marks: list[Item] = []
    for item in items[1:]:
        if item.cut:
            run.cut_lines += 1
            if run.command is None and run.refused is None and item.text[21:].startswith("command: "):
                run.command_cut = True
            continue
        if item.check:
            if run.arguments is None:
                continue
            kind = _check_line(run, item, listing)
            if kind == "entry":
                waiting = run.lines[-1]
                listing = waiting if waiting.verdict == "killed" else None
                marks.append(item)
            elif kind == "control":
                waiting, listing = item, None
                marks.append(item)
            elif kind != "test":
                listing = None
            continue
        text = item.text
        for kind, form in SCRIPT_LINES.items():
            matched = form.fullmatch(text)
            if matched is None:
                continue
            if kind == "refused":
                run.refused = text
            elif kind == "command" and run.command is None:
                run.command = item
                try:
                    command = shlex.split(matched[1])
                except ValueError:
                    command = []
                at = next((index for index, word in enumerate(command) if word.endswith("mutation_check.py")), None)
                if at is not None:
                    run.arguments = command[at + 1 :]
                    run.part, run.words, run.part_refused = _check_arguments(run.arguments)
            elif kind == "sample":
                run.samples.append((item, [] if matched[1] == "none" else matched[1].split(", ")))
            elif kind == "this run":
                if isinstance(waiting, Line):
                    waiting.this_run = item
                    if "; DOES NOT COUNT: " in text:
                        waiting.reasons = text.split("; DOES NOT COUNT: ", 1)[1].split("; ")
                elif waiting is not None:
                    run.control_run = item
                waiting = None  # the failing tests that follow are still its entry's
            elif kind == "cut off":
                run.cut_off = int(matched[1])
                run.ended = run.ended or item
            elif kind == "exit code":
                run.exit_code = int(matched[1])
                run.ended = run.ended or item
            elif kind == "otherwise":
                run.otherwise = matched[1]
            elif kind == "failed":
                run.failures.append(item)
                if run.failed is None and run.cut_off is None:  # what comes first ends the run
                    run.failed = matched[1]
            elif kind == "late":
                run.late = int(matched[1])
            break
    _sampled(run, marks)
    return run


def _check_line(run: Run, item: Item, listing: Line | None) -> str:
    """Read a line of the check by the forms that it prints: control, entry, test, first, not again or output."""
    text = item.text
    if run.first is None and run.control is None:
        found = FIRST.fullmatch(text)
        if found:
            run.first = item
            run.first_numbers = tuple(int(found[index]) for index in range(1, 6))
            return "first"
    if text.startswith(" " * 12):
        if listing is not None and not listing.more:
            name = text.strip()
            if name == "...":
                listing.more = True
            elif name:
                listing.listed.append(name)
            return "test"
        return "output"
    control = CONTROL.fullmatch(text)
    if control and text[:9].rstrip() == control[1] and text[9:10] == " " and run.control is None:
        run.control = item
        number = re.fullmatch(r"(\d+) tests passed", control[2]) if control[1] == "ok" else None
        run.control_number = int(number[1]) if number else None
        return "control"
    entry = ENTRY.fullmatch(text)
    if entry and run.control is not None and text[:9].rstrip() == entry[1] and text[9:10] == " " and (
        text[10:11] != " "
    ):
        verdict = entry[1]
        name, detail = _split(text[10:], verdict)
        if detail is not None:
            found = ENDINGS["killed"].fullmatch(detail) if verdict == "killed" else None
            run.lines.append(Line(run, item, verdict, name, False, int(found[1]) if found else None))
            return "entry"
    found = NOT_AGAIN.fullmatch(text)
    if found and run.control is not None:
        run.not_again.append((item, found[1], found[2]))
        return "not again"
    return "output"


def _split(rest: str, verdict: str) -> tuple[str, str | None]:
    """The name and the detail of the line of an entry: the detail is the ending that the check prints."""
    for at in [index for index in range(len(rest)) if rest.startswith(": ", index)]:
        if ENDINGS[verdict].fullmatch(rest[at + 2 :]):
            return rest[:at], rest[at + 2 :]
    return rest, None


def _sampled(run: Run, marks: list[Item]) -> None:
    """The files of the eight names that the samples of the run of each line showed."""
    for line in run.lines:
        at = marks.index(line.item)
        before = marks[at - 1].order if at > 0 else run.header.order
        following = marks[at + 1].order if at + 1 < len(marks) else None
        inside = [files for item, files in run.samples if before < item.order < line.item.order]
        last = next(
            (files for item, files in run.samples
             if item.order > line.item.order and (following is None or item.order < following)),
            [],
        )
        line.sampled = sorted({file for files in [*inside, last] for file in files})


def _state(item: Item, kind: str) -> State | None:
    """A state with every line that tests/mutation_part.py writes for its kind, or None."""
    if item.cut:
        return None
    keys = [
        part.COMMIT, part.STATUS, part.HIDDEN, part.PYTHON, part.PIP, part.SET_HERE if kind == "alone" else part.TAKEN_OUT
    ]
    if kind == "before":
        keys += [part.NICENESS, part.OPTION]
    keys += [part.DIRECTORY, part.FILES, part.DF, part.KILLS, part.DIRECTORIES, part.PROCESSES]
    multi = {part.STATUS, part.HIDDEN, part.PIP, part.DF, part.PROCESSES}
    fields: dict[str, list[str]] = {}
    current = -1
    for line in item.more:
        following = keys[current + 1] if current + 1 < len(keys) else None
        if following is not None and line.startswith(following):
            current += 1
            value = line[len(following) :]
            if following == part.DF:
                # The key holds the directory of the line before it, without its note, which may hold ":" itself.
                directory = fields[part.DIRECTORY][0]
                for note in (part.GIVEN, part.ELSEWHERE_ALONE, part.ELSEWHERE):
                    if directory.endswith(note):
                        directory = directory[: -len(note)]
                        break
                if not value.startswith(f" {directory}:"):
                    return None
                value = value[len(f" {directory}:") :]
            if value and not value.startswith(" "):
                return None
            fields[following] = [value[1:] if value else ""]
            if fields[following][0].startswith(part.UNREAD):
                return None
        elif current >= 0 and keys[current] in multi:
            fields[keys[current]].append(line)
        else:
            return None
    if current != len(keys) - 1:
        return None
    state = State(item.text[len("state ") :], item.time, kind, fields, item.order)
    try:
        if not re.fullmatch(r"[0-9a-f]{40,64}", state.commit) or not state.version:
            return None
        status = fields[part.STATUS]
        if status[0] not in ("empty", "NOT EMPTY") or (status[0] == "empty") != (len(status) == 1):
            return None
        for key in (part.HIDDEN, part.PROCESSES):  # "none", or nothing after the key and the lines below it
            if fields[key][0] not in ("none", "") or (fields[key][0] == "") != (len(fields[key]) > 1):
                return None
        if kind == "before" and not (state.value(part.OPTION) == "no" or state.value(part.OPTION).startswith("yes")):
            return None
        int(state.value(part.KILLS))
    except (KeyError, IndexError, ValueError):
        return None
    return state


def _check_arguments(arguments: list[str]) -> tuple[tuple[int, int] | None, list[str], bool]:
    """``--part K/N`` and the words, as tests/mutation_check.py reads them: it stops at a part that it refuses.

    So it does at a number of ``--workers N`` that it refuses.
    """
    chosen, words = None, []
    rest = iter(arguments)
    for argument in rest:
        if argument == "--workers":
            if WORKERS.fullmatch(next(rest, "")) is None:
                return None, words, True
            continue
        if argument != "--part":
            words.append(argument)
            continue
        found = re.fullmatch(r"(\d+)/(\d+)", next(rest, ""))
        if found is None or not 1 <= int(found[1]) <= int(found[2]):
            return None, words, True
        chosen = int(found[1]), int(found[2])
    return chosen, words, False


def _selection(arguments: list[str]) -> list[str]:
    """The arguments of the check without a number of workers that it takes."""
    kept, rest = [], iter(arguments)
    for argument in rest:
        if argument == "--part":  # what stands behind it is its value, also where that is "--workers"
            kept += [argument, next(rest, "")]
        elif argument != "--workers":
            kept.append(argument)
        elif WORKERS.fullmatch(number := next(rest, "")) is None:
            kept += [argument, number]
    return kept


def _twice(runs: list[Run]) -> None:
    """A run that started its check and stands twice among what was given.

    The same start and the same command line, and the lines of one are those of the other, or their beginning, the
    last of them perhaps cut: one file given twice, or a copy made while the part wrote its last line, before a later
    run marked a line that was cut, or before the check started, which then reads as a run that did not start.  At
    two places of one record, both have to have started their checks: a run that did not start, followed in the same
    record by a run of the same command line in the same second, and a start that was refused or a state alone at
    two places of a record, are two runs.  Two runs of which neither started are two runs.
    """
    seen: dict[tuple[str, str], list[Run]] = {}
    for run in runs:
        key = (run.header.time, run.header.text)
        for other in seen.get(key, []):
            places = run.record.resolve() == other.record.resolve() and run.number != other.number
            if not ((run.started and other.started) if places else (run.started or other.started)):
                continue
            if _beginning(run.raw, other.raw) or _beginning(other.raw, run.raw):
                raise Unreadable(f"{run.name} and {other.name} are the same run: it stands twice among the records")
        seen.setdefault(key, []).append(run)


def _beginning(shorter: list[str], longer: list[str]) -> bool:
    """Whether the lines of the shorter are the beginning of the longer, its last line perhaps a beginning itself.

    A line that was cut inside a character ends with what its bytes read as, U+FFFD, which is left out.
    """
    if len(shorter) > len(longer):
        return False
    for index, line in enumerate(shorter):
        if line == longer[index]:
            continue
        if (index == len(shorter) - 1 and line.endswith(PARTIAL)
                and longer[index].startswith(line[: -len(PARTIAL)].rstrip("\ufffd"))):
            continue
        return False
    return True


def _bounds(count: int, chosen: int, parts: int) -> tuple[int, int]:
    return (chosen - 1) * count // parts, chosen * count // parts


def _held(run: Run, entries: list[str]) -> list[int]:
    """The numbers of the entries that the check selects for the run: none for a part that it refuses."""
    if run.part_refused:
        return []
    selected = [
        number for number, name in enumerate(entries, 1) if not run.words or any(word in name for word in run.words)
    ]
    if run.part is not None:
        start, end = _bounds(len(selected), *run.part)
        selected = selected[start:end]
    return selected


def _differs(before: State, after: State) -> list[str]:
    differences = []
    if after.commit != before.commit:
        differences.append(f"another commit, {after.commit[:12]}")
    if not after.clean:
        differences.append("a tree that is not clean")
    if after.python != before.python:
        differences.append(f"another Python, {after.python}")
    if after.pip != before.pip:
        differences.append("another pip list")
    return differences


def _xdist(pip: tuple[str, ...]) -> str | None:
    return next(
        (line.split()[1] for line in pip if line.split()[:1] == ["pytest-xdist"] and len(line.split()) > 1), None
    )


def _versions(run: Run, measure: Run | None) -> str:
    """The versions of the check, 3.8.0 (a run with the lowest pytest-xdist), or other versions."""
    if measure is None and run.before is not None and _xdist(run.before.pip) == LOWEST:
        return "pytest-xdist 3.8.0"
    if measure is None or run.before is None or measure.before is None:
        return "the versions of the check"
    mine, theirs = run.before, measure.before
    if mine.version == theirs.version and mine.pip == theirs.pip:
        return "the versions of the check"
    rest = [line for line in mine.pip if line.split()[:1] != ["pytest-xdist"]]
    other = [line for line in theirs.pip if line.split()[:1] != ["pytest-xdist"]]
    if mine.version == theirs.version and rest == other and _xdist(mine.pip) == LOWEST:
        return "pytest-xdist 3.8.0"
    return "other versions"


def _in_rules(run: Run, head: str) -> bool:
    """A run whose lines can count: it started its check, of the commit of the check, with its versions, and it was
    neither started with --start-anyway nor a trial."""
    return (
        run.started and run.before is not None and run.before.commit == head
        and run.versions == "the versions of the check" and not run.anyway and not run.trial
    )


def _of_the_check(run: Run, head: str) -> bool:
    """A run whose lines STALE and whose names that the list lacks count: it started its check, of the commit of the
    check or without a state before, and was neither started with --start-anyway nor a trial."""
    return (
        run.started and (run.before is None or run.before.commit == head) and not run.anyway and not run.trial
    )


def _report(entries: list[str], head: str, tests: int, paths: list[Path], runs: list[Run], notes: list[str]) -> int:
    known = set(entries)
    out: list[str] = []
    say = out.append
    say(f"checkout: {head}, the commit of the check; its list has {len(entries)} entries; the suite has {tests} tests")
    say("records: " + ", ".join(str(path) for path in paths))
    for note in notes:
        say(f"  {note}")

    started = [run for run in runs if run.started and run.before is not None and not run.anyway and not run.trial]
    whole = [run for run in started if not run.words and not run.part_refused and run.before.commit == head]
    others = [run for run in started if _xdist(run.before.pip) != LOWEST]
    measure = next(iter(whole or others), None)
    if measure is None:
        say("no measure of the versions: every run that started its check has pytest-xdist 3.8.0" if started else
            "no run of these records started the check")
    else:
        what = "the run without words that started first" if whole else (
            "no run without words: the run that started first, of those without pytest-xdist 3.8.0")
        say(f"the measure of the versions, {what}: {measure.name}, Python {measure.before.version}, "
            f"pytest-xdist {_xdist(measure.before.pip)}")

    for run in runs:
        for line in run.lines:
            line.known = line.name in known
        if run.started and run.before is not None:
            run.versions = _versions(run, measure)
            if run.before.commit == head:
                run.held = _held(run, entries)
        _voids(run, tests)

    in_rules = [run for run in runs if _in_rules(run, head)]
    for run in runs:
        if run.started and run not in in_rules:
            reason = (
                "no state before" if run.before is None
                else "started with --start-anyway: used in no rule" if run.anyway
                else "a trial: used in no rule" if run.trial
                else "another commit: listed apart" if run.before.commit != head
                else "pytest-xdist 3.8.0: listed apart" if run.versions == "pytest-xdist 3.8.0"
                else "other versions"
            )
            for line in run.lines:
                line.why = [reason]
    lines = sorted((line for run in in_rules for line in run.lines), key=lambda line: line.item.order)
    sent: dict[str, Line] = {}
    twice: dict[str, list[Line]] = {}
    # A line STALE tells of the code: it reports its entry from any run of the commit of the check, with whatever
    # versions, but not from a run started with --start-anyway or a trial, which are used in no rule.  A run without
    # a state before is read as one of the commit of the check here, the safe side.
    stale = {
        line.name for run in runs if _of_the_check(run, head) for line in run.lines if line.verdict == "STALE"
    }
    for line in lines:
        line.why = list(line.run.voids)
        if not line.known:
            line.why.append("a name that the list lacks")
        if line.verdict == "STALE":
            continue  # neither a mark nor a missing "this run" line keeps it from counting
        meets = _meets(line)
        if meets and line.name not in sent:
            sent[line.name] = line
            line.sent_back = True
            line.why.append("sent back by the rule of the five tests")
        elif meets:
            twice.setdefault(line.name, [sent[line.name]]).append(line)
            line.why.append("meets the rule of the five tests a second time")
        line.why += _spoils(line)

    shortest = _shortest_controls(in_rules, tests)
    for line in lines:
        line.long = _long(line, shortest.get(line.run.machine), tests)

    say("")
    say("THE RUNS, in the order in which they started")
    for run in runs:
        _describe(run, head, tests, say)

    report, dealt = _dealt(runs, in_rules, head, tests, entries)
    again = _again(entries, lines, in_rules, twice, stale)

    # Over all records.
    held: dict[int, list[Run]] = {}
    for run in in_rules:
        if not run.words:
            for number in run.held:
                held.setdefault(number, []).append(run)
    missing = [number for number in range(1, len(entries) + 1) if number not in held]
    shared = sorted({tuple(run.name for run in holders) for holders in held.values() if len(holders) > 1})
    unknown = [line for run in runs if _of_the_check(run, head) for line in run.lines if not line.known]
    verdicts: dict[str, str] = {}
    reported: dict[str, str] = {}
    for name in entries:
        counting = [line for line in lines if line.name == name and line.counts]
        kinds = sorted({line.verdict for line in counting})
        if name in twice:
            reported[name] = "a second line meets the rule of the five tests: " + "; ".join(
                f"{line.item.time} {line.verdict}{line.tests}" for line in twice[name])
        elif len(kinds) > 1:
            reported[name] = "its lines that count differ: " + "; ".join(
                f"{line.item.time} {line.verdict}{line.tests}" for line in counting)
        elif kinds:
            verdicts[name] = kinds[0]
        if name in stale and name not in reported:
            reported[name] = "a line STALE: the check did not read the code of its commit" + (
                f" (the verdict of its lines that count: {verdicts.pop(name)})" if name in verdicts else "")

    say("")
    say("TO BE DEALT WITH BEFORE THE NEXT PART STARTS")
    say("  with a report to the user:")
    for text in report or ["none"]:
        say(f"    {text}")
    say("  without one:")
    for text in dealt or ["none"]:
        say(f"    {text}")
    say("")
    say("TO RUN AGAIN BY NAME (plan section 6), each with its rule")
    for name in again:
        say(f"    {entries.index(name) + 1} {name!r}: " + "; ".join(again[name]))
    if not again:
        say("    none")

    say("")
    say("OVER ALL RECORDS")
    say("  the runs without words of the commit of the check, with its versions, neither started with --start-anyway "
        "nor a trial, "
        "hold " + ("every entry of the list" if not missing else "not every entry: missing " + _numbers(missing)))
    for names in shared:
        say("  hold the same entries: " + " and ".join(names))
    no_line = [name for name in entries if name not in verdicts and name not in reported]
    say("  every name of the list has a line that counts" if not no_line else
        f"  names of the list without a line that counts: {len(no_line)}: "
        + _numbers([entries.index(name) + 1 for name in no_line]))
    for line in unknown:
        say(f"  a line with a name that the list lacks: {line.run.name}: {line.item.text[:120]!r}")
    counts: dict[str, int] = {}
    for verdict in verdicts.values():
        counts[verdict] = counts.get(verdict, 0) + 1
    say("  verdicts: " + (", ".join(f"{count} {verdict}" for verdict, count in sorted(counts.items())) or "none")
        + f"; reported without a verdict: {len(reported)}; without a line that counts: {len(no_line)}")
    for name, verdict in verdicts.items():
        if verdict != "killed":
            say(f"    {entries.index(name) + 1} {name!r}: {verdict}")
    for name, why in reported.items():
        say(f"  REPORTED, no verdict, decided by the user: {entries.index(name) + 1} {name!r}: {why}")

    say("")
    say('LINES "NOT AGAIN" (plan section 6): no test that failed in the first run of the entry failed in the second look '
        "at it; the report of the check names the entries whose line counts")
    for run in runs:
        for item, name, tests_named in run.not_again:
            line = next((line for line in run.lines if line.name == name and line.item.position > item.position), None)
            number = f"{entries.index(name) + 1} " if name in known else ""
            if line is None:
                then = "no line of the entry after it, as in a run that is cut off there"
            else:
                then = f"{line.verdict}{line.tests}, " + (
                    "which counts" if line.counts else "which does not count: " + "; ".join(line.why))
            say(f"  {run.name}: {number}{name!r}: {tests_named}; then {then}")
    if not any(run.not_again for run in runs):
        say("  none")

    say("")
    say("RUNS OF ANOTHER COMMIT, listed apart without a verdict: their lines hold only by the rule of plan section 6 "
        "for a later commit (tests/mutation_list.py against that commit, and the tests judged by hand)")
    apart = [run for run in runs if run.started and run.before is not None and run.before.commit != head]
    for run in apart:
        say(f"  {run.name}: commit {run.before.commit[:12]}, {run.describe()}")
        for line in run.lines:
            say(f"    {line.verdict} {line.name!r}{line.tests}")
    if not apart:
        say("  none")
    old = [
        run for run in runs if run.started and run.versions == "pytest-xdist 3.8.0" and run.before.commit == head
        and not run.anyway and not run.trial
    ]
    say("")
    say("RUNS WITH PYTEST-XDIST 3.8.0, listed apart: they do not count for a verdict")
    for run in old:
        say(f"  {run.name}: {run.describe()}; control: {_control_text(run, tests)}")
        for line in run.lines:
            say(f"    {line.verdict} {line.name!r}{line.tests}{_would_not_count(line)}")
    if not old:
        say("  none")
    unruled = [run for run in runs if run.kind == "a part" and run.refused is None and (run.anyway or run.trial)]
    say("")
    say("RUNS STARTED WITH --START-ANYWAY AND TRIALS, listed and used in no rule")
    for run in unruled:
        say(f"  {run.name}: {run.describe()}; control: {_control_text(run, tests)}")
        for line in run.lines:
            say(f"    {line.verdict} {line.name!r}{line.tests}{_would_not_count(line)}")
    if not unruled:
        say("  none")

    say("")
    say("FOR EACH PART (architecture section 7): the commit, the start and the end (UTC), the entries, the verdicts")
    for run in [run for run in runs if run.started]:
        tally: dict[str, int] = {}
        for line in run.lines:
            tally[line.verdict] = tally.get(line.verdict, 0) + 1
        if run.held and not run.words:
            entries_text = f"entries {run.held[0]} to {run.held[-1]}"
        elif run.held:
            entries_text = f"{len(run.held)} entries by name"
        elif run.first_numbers:
            entries_text = f"entries {run.first_numbers[2]} to {run.first_numbers[3]} of {run.first_numbers[4]}"
        else:
            entries_text = "no entry of the list of the checkout"
        say(
            f"  {run.name}: {run.describe()}, commit {run.before.commit[:12] if run.before else '?'}, "
            f"{run.start} to {run.end}, {entries_text}, "
            + (", ".join(f"{count} {verdict}" for verdict, count in sorted(tally.items())) or "no line")
            + f"; {run.versions or 'versions not read'}"
        )

    say("")
    say("NOT CHECKED HERE")
    for text in NOT_CHECKED:
        say(f"  {text}")

    failures = []
    if missing:
        failures.append("the runs without words do not hold every entry")
    if any(verdicts.get(name) != "killed" for name in entries):
        failures.append("not every entry has the verdict killed")
    if again:
        failures.append("entries are to run again by name")
    if unknown:
        failures.append("a line has a name that the list lacks")
    say("")
    say("exit code " + ("0" if not failures else "1: " + "; ".join(failures)))
    print("\n".join(out))
    return 0 if not failures else 1


def _voids(run: Run, tests: int) -> None:
    """The reasons for which no line of the run counts."""
    if not run.started:
        return
    if run.before is None:
        run.voids.append("no state before: no line of the run counts")
        return
    hindrances = run.before.hindrances() if not run.anyway and not run.trial else []
    if hindrances:
        run.voids.append("its state before shows a reason of the refusal (" + ", ".join(hindrances) + ")")
    if run.after is None:
        run.voids.append(
            "no state after can be written for the run any more" if run.no_after_any_more
            else "no state after (the --state form writes it)"
        )
    elif _differs(run.before, run.after):
        run.voids.append("its state after differs from its state before")
    if not _control_good(run, tests):
        run.voids.append(_control_text(run, tests))


def _control_good(run: Run, tests: int) -> bool:
    return run.control_ok and run.control_number == tests


def _seconds(this_run: Item | None) -> int | None:
    """The seconds that a "this run" line gives."""
    return None if this_run is None else int(this_run.text.split()[2])


def _shortest_controls(runs: list[Run], tests: int) -> dict[Path, int]:
    """For each machine, the seconds of the shortest run of a control that reported every test of the suite as passed."""
    shortest: dict[Path, int] = {}
    for run in runs:
        seconds = _seconds(run.control_run)
        if seconds is not None and _control_good(run, tests):
            shortest[run.machine] = min(seconds, shortest.get(run.machine, seconds))
    return shortest


def _long(line: Line, control: int | None, tests: int) -> str:
    """Why the time that the run of an entry took sends the entry back, or nothing.

    Work of another system on the machine, such as that of Windows beside WSL, slows the tests down and shows in no
    figure of a sample, and a slow test can fail for the time that it takes.  A run in which many tests fail takes
    longer by itself, and so does one with a third and a fourth run of the tests.
    """
    seconds = _seconds(line.this_run)
    if seconds is None or control is None or seconds <= 2 * control or line.not_again or 10 * (line.failed or 0) > tests:
        return ""
    return (f"its run took {seconds} s, more than twice as long as the shortest run of a control of its machine "
            f"({control} s), though at most a tenth of the tests failed")


def _control_text(run: Run, tests: int) -> str:
    if run.control is None:
        if run.part_refused or (not run.held and run.exit_code is not None):
            return "no control line: the check selects no entry, or refuses its arguments"
        if run.failed is not None and run.exit_code is not None:
            return (f"the check ended with exit code {run.exit_code} before the line of its control, and "
                    "tests/mutation_part.py failed after it")
        if run.failed is not None:
            return "tests/mutation_part.py failed before the line of its control"
        if run.cut_off is not None:
            return "cut off before the line of its control"
        if run.exit_code is not None:
            return f"the check ended with exit code {run.exit_code} before the line of its control"
        return "no control line, and no exit code: the part was cut off before it, by a kill or a record that filled"
    if not run.control_ok:
        return "its control failed"
    if run.control_number != tests:
        return f"its control reports {run.control_number} tests passed, not the {tests} of the suite"
    return "its control reports every test of the suite as passed"


def _dealt(
    runs: list[Run], in_rules: list[Run], head: str, tests: int, entries: list[str]
) -> tuple[list[str], list[str]]:
    """What is to be dealt with before the next part starts, with a report to the user and without one."""
    report: list[str] = []
    dealt: list[str] = []
    # What a state shows is of its machine, so only a state of the same one can clear it that came later.  That of a
    # start that was refused while a part ran came before what the state after of that part shows.
    befores = [(run.machine, run.before) for run in runs if run.kind == "a part" and run.before is not None]
    shown: dict[tuple[Path, str, str], str] = {}

    def later(run: Run, order: tuple[str, str, int, str, str]) -> list[State]:
        """The states before of the machine of a run that came after something that a line of it shows."""
        return [state for machine, state in befores if machine == run.machine and state.order > order]

    def is_gone(thing: str, directory: str, following: list[State]) -> bool:
        """Whether a later state that looked in that temporary directory, or in /tmp, does not show it any more."""
        return any(other.directory in (directory, str(part.TEMPORARY)) and thing not in (other.files + other.directories)
                   for other in following)

    def stale(run: Run) -> list[str]:
        return [f"{run.name}: STALE {line.name!r}: the list does not fit the code of the commit of the check: stop"
                for line in run.lines if line.verdict == "STALE"]

    for run in runs:
        if not run.anyway and not run.trial:
            for item in run.failures:
                where = run.where_failed(item)
                report.append(
                    f"{run.name}: tests/mutation_part.py failed {where} ({SCRIPT_LINES['failed'].fullmatch(item.text)[1]})"
                    ": the same script runs every part, so the work stops until the cause is found"
                    + ("; its lines before the failure are read as those of any run" if where.startswith("after") else "")
                )
        if run.taken:
            continue  # its state is the state after of the run before it, and is read there
        unruled = run.anyway or run.trial or not run.started
        states = [(run.before, "its state before" if run.kind == "a part" else "its state")]
        if run.after is not None:
            states.append((run.after, "its state after" + (
                f" (the --state form of {run.after_from_state_alone.start})" if run.after_from_state_alone else "")))
        for state, where in states:
            if state is None:
                continue
            following = later(run, state.order)
            own: set[str] = set()
            if "after" in where and run.before is not None and (run.cut_off is not None or run.after_from_state_alone):
                own = set(state.directories) - set(run.before.directories)
                own = own if len(own) == 1 else set()
            for what, things, rule in (
                ("a file of the eight names", state.files, "remove it before the next part"),
                ("a directory of a check", state.directories, "remove it, when no process of a check runs"),
            ):
                for thing in things:
                    if is_gone(thing, state.directory, following):
                        continue
                    note = " (the part's own, left by the cut-off)" if thing in own else ""
                    shown[(run.machine, what, thing)] = f"{run.name}: {where} shows {what}, {thing}{note}: {rule}"
            if not state.clean and ("after" not in where or unruled or run.before is None):
                if not any(other.clean for other in following):
                    dealt.append(f"{run.name}: {where} shows a tree that is not clean: clean it before the next part")
            if state.processes and "after" in where and not unruled:
                report.append(f"{run.name}: {where} shows a process of a check, of its runs or of "
                              f"tests/mutation_part.py ({'; '.join(state.processes)}): the stop did not reach it, or "
                              "something ran beside the part; end it by its id")
            elif state.processes and not any(not other.processes for other in following):
                dealt.append(f"{run.name}: {where} shows a process of a check, of its runs or of "
                             "tests/mutation_part.py: end it by its id before the next part")
            if state.elsewhere and (run.kind == "a state alone" or "--state form" in where):
                report.append(f"{run.name}: {where} has the temporary directory {state.directory}, which is not /tmp: "
                              "it did not look where the check works")
        # A file of the eight names that a sample shows, whether or not a state shows it.
        for item, files in run.samples:
            following = later(run, item.order) if files else []
            for thing in files:
                if is_gone(thing, run.before.directory if run.before else "", following):
                    continue
                shown.setdefault((run.machine, "a file of the eight names", thing),
                                 f"{run.name}: a sample of {item.time} shows a file of the eight names, {thing}: "
                                 "remove it before the next part")
        if run.kind == "a part" and not run.started and run.refused is None and not run.anyway and not run.trial:
            again = [other for other in runs if other.started and other.header.order > run.header.order
                     and run.key is not None and other.key == run.key and not other.anyway and not other.trial]
            if not again:
                dealt.append(f"{run.name}: it did not start its check"
                             + (" (its command line was cut)" if run.command_cut else "") + ": run it again")
        if not run.started or run.anyway or run.trial:
            continue
        if run.before is None:
            # Read as a run of the commit of the check for its lines STALE and its names that the list lacks; nothing
            # more is named for it (the next state before shows what its state after would show).
            report.append(f"{run.name}: no state before: no line of it counts")
            report += stale(run)
            continue
        hindrances = run.before.hindrances()
        if hindrances:
            report.append(f"{run.name}: its state before shows a reason of the refusal ({', '.join(hindrances)}) and "
                          "it was not started with --start-anyway: no line of it counts")
        if run.after is not None and _differs(run.before, run.after):
            report.append(f"{run.name}: its state after differs from its state before ("
                          + ", ".join(_differs(run.before, run.after)) + "): no line of it counts")
        if run.after is None and run.no_after_any_more:
            dealt.append(f"{run.name}: a run that started its check stands after it in its record: no state after can "
                         "be written for it any more, no line of it counts, and its entries run again by name")
        elif run.after is None:
            python = run.before.python.rsplit(" ", 1)[0]
            dealt.append(f"{run.name}: no state after: write it before anything else, with the Python that ran the "
                         f"part: {python} tests/mutation_part.py {shlex.quote(str(run.record))} --state "
                         "'after the part was cut off'")
        if run.after_from_state_alone is not None:
            for other in runs:
                if (
                    other.started and other.machine == run.machine
                    and run.end < other.start < run.after_from_state_alone.start
                ):
                    report.append(f"{run.name}: {other.name} started its check before the --state form wrote the "
                                  "state after of this run")
        if run.versions == "other versions":
            report.append(f"{run.name}: its Python or pip list is neither that of the measure nor differs from it in "
                          "pytest-xdist 3.8.0 only: no line of it counts")
        if run.words and run.versions == "pytest-xdist 3.8.0" and run.exit_code is None and run.failed is None:
            again = [
                other for other in runs
                if other.started and other.header.order > run.header.order and other.selection == run.selection
                and other.versions == run.versions and not other.anyway and not other.trial
                and other.before is not None and other.before.commit == head and other.exit_code is not None
            ]
            if not again:
                dealt.append(f"{run.name}: a run by name with pytest-xdist 3.8.0 that was cut off: run it again "
                             "with pytest-xdist 3.8.0")
        if run.before.commit == head and run.held and not _control_good(run, tests) and not run.cut_before_control:
            again = [  # its part has run again, whatever the control of that run shows (named by this rule itself)
                other for other in runs
                if other.started and other.header.order > run.header.order and other.selection == run.selection
                and other.versions == run.versions and not other.anyway and not other.trial
                and other.before is not None and other.before.commit == head
            ]
            if not again:
                dealt.append(f"{run.name}: {_control_text(run, tests)}: no line of it counts; find the cause and run "
                             "the part again")
        if run.before.commit == head:
            report += stale(run)
        if run in in_rules:
            if run.first_numbers is not None and not run.words and run.part is not None:
                k, n, a, b, m = run.first_numbers
                start, end = _bounds(len(entries), *run.part)
                if (k, n) != run.part or m != len(entries) or (a - 1, b) != (start, end):
                    report.append(f"{run.name}: its first line, {run.first.text!r}, fits another split than its "
                                  f"command, --part {run.part[0]}/{run.part[1]} of {len(entries)} entries: its lines "
                                  "are not those of the command")
    return report, list(shown.values()) + dealt


def _again(
    entries: list[str], lines: list[Line], in_rules: list[Run], twice: dict[str, list[Line]], stale: set[str]
) -> dict[str, list[str]]:
    """The entries to run again by name, each with its rule."""
    again: dict[str, list[str]] = {}
    for name in entries:
        if name in twice or name in stale:
            continue  # reported; or the work stops at a line STALE, which a run again by name cannot end
        mine = [line for line in lines if line.name == name]
        survived = [line for line in mine if line.verdict in ("SURVIVED", "BROKEN") and line.counts]
        for index, line in enumerate(mine):
            later = mine[index + 1 :]
            if line.sent_back and not later:
                again.setdefault(name, []).append(
                    f"its line of {line.item.time} is sent back by the rule of the five tests")
            if any(other.counts for other in later):
                continue
            if line.verdict in ("SURVIVED", "BROKEN") and not (line in survived and len(survived) >= 2):
                again.setdefault(name, []).append(
                    f"its line of {line.item.time} is {line.verdict}: with 3.9.0 and 3.8.0, alone")
            elif not line.counts and line.verdict == "killed" and not line.listed:
                again.setdefault(name, []).append(f"its line of {line.item.time} lists no failing test")
            elif not line.counts and line.verdict in ("killed", "BROKEN") and (line.this_run is None or line.reasons):
                again.setdefault(name, []).append(
                    f"its line of {line.item.time} does not count: " + "; ".join(line.why))
        counting = [line for line in mine if line.counts]
        first = next((index for index, line in enumerate(counting) if line.long), None)
        if first is not None and first == len(counting) - 1:  # once: the next line that counts ends it, however long
            again.setdefault(name, []).append(
                f"its line of {counting[first].item.time} counts, and is sent back once: {counting[first].long}: "
                f"{counting[first].run.name}")
    for run in in_rules:
        if run.words or not (run.control_ok or run.cut_before_control):
            continue  # an entry that a run by name selected and that has no line there is not named for that alone
        have = {line.name for line in run.lines}
        for number in run.held:
            name = entries[number - 1]
            if name in have or name in twice or name in stale:
                continue
            later = [line for line in lines if line.name == name and line.item.order > run.header.order]
            if not any(line.counts for line in later):
                again.setdefault(name, []).append(f"{run.name} holds it and has no line of it")
    for run in in_rules:
        if not run.no_after_any_more:
            continue
        names = {line.name for line in run.lines} | (
            {entries[number - 1] for number in run.held} if not run.words else set()
        )
        for name in sorted(names):
            if name in twice or name in stale or name not in entries:
                continue
            later = [line for line in lines if line.name == name and line.item.order > run.header.order]
            if not any(line.counts for line in later):
                again.setdefault(name, []).append(f"{run.name} can get no state after any more")
    return again


def _describe(run: Run, head: str, tests: int, say) -> None:
    say(f"  {run.name}: {run.describe()}")
    if run.kind != "a part":
        state = run.before
        if state is None:
            say("    state (a state alone): none (it was cut, or lacks a line that the script writes)")
        else:
            commit = "the commit of the check" if state.commit == head else "ANOTHER COMMIT"
            say(f"    state (a state alone) [{state.time}]: commit {state.commit[:12]} ({commit}); tree "
                f"{'clean' if state.clean else 'NOT CLEAN'}; Python {state.python}; temporary directory "
                f"{state.directory}" + (f"; the state after of {run.record} at {state.time}" if run.taken else ""))
        for item in run.failures:
            say(f"    {item.text}")
        return
    for state, where in (
        (run.before, "state before"),
        (run.after, "state after" + (
            f" (from the --state form of {run.after_from_state_alone.start})" if run.after_from_state_alone else "")),
    ):
        if state is None:
            if where == "state before" or run.started:
                say(f"    {where}: none")
            continue
        commit = "the commit of the check" if state.commit == head else "ANOTHER COMMIT"
        say(f"    {where} [{state.time}]: commit {state.commit[:12]} ({commit}); tree "
            f"{'clean' if state.clean else 'NOT CLEAN'}; Python {state.python}; pytest-xdist {_xdist(state.pip)}; "
            f"temporary directory {state.directory}; files {len(state.files)}; directories {len(state.directories)}; "
            f"processes {len(state.processes)}")
    if run.refused is not None or not run.started:
        say(f"    {run.refused}" if run.refused is not None else
            "    the check was not started" + (": its command line was cut" if run.command_cut else ""))
        for item in run.failures:
            say(f"    {item.text}")
        return
    say(f"    arguments of the check: {shlex.join(run.arguments or [])}; versions: {run.versions}")
    say(f"    first line of the check: {run.first.text if run.first else 'none'}")
    control = run.control.text if run.control else "none"
    say(f"    control: {control} ({_control_text(run, tests)})")
    if run.control_run is not None:
        say(f"    the run of the control: {run.control_run.text[len('this run: '):]}")
    end = []
    if run.cut_off is not None:
        end.append(f"cut off by signal {run.cut_off}")
    end.append(f"exit code {run.exit_code}" if run.exit_code is not None else "no exit code")
    if run.otherwise:
        end.append(f"the check ended otherwise, {run.otherwise}")
    end += [item.text for item in run.failures]
    if run.late is not None:
        end.append(f"signal {run.late} came after the end of the check")
    if run.cut_lines:
        end.append(f"{run.cut_lines} line(s) cut")
    if run.after is None:
        end.append("no state after" + (" any more" if run.no_after_any_more else ""))
    elif run.before is not None and _differs(run.before, run.after):
        end.append("STATE AFTER DIFFERS: " + ", ".join(_differs(run.before, run.after)))
    say(f"    ended: {'; '.join(end)}; last line {run.end}")
    for item, name, tests_named in run.not_again:
        say(f"    {item.time} not again {name!r}: {tests_named}")
    for line in run.lines:
        status = "counts" if line.counts else "does not count: " + "; ".join(line.why)
        shown = line.tests if line.failed is not None and line.failed <= 5 else (
            f" ({line.failed} failing)" if line.failed is not None else "")
        say(f"    {line.item.time} {line.verdict} {line.name!r}{shown}: {status}")


def _spoils(line: Line) -> list[str]:
    """Why a line does not count, for what its own run of the tests was like."""
    if line.verdict == "SURVIVED":
        if any(reason.startswith("a file that pytest would read") for reason in line.reasons) or (
            line.this_run is None and line.sampled
        ):
            return ["a sample of its run shows a file of the eight names"]
    elif line.verdict in ("killed", "BROKEN"):
        why = []
        if line.verdict == "killed" and not line.listed:
            why.append("no failing test is listed: the run was cut off between the line and its tests")
        if line.this_run is None:
            why.append('no "this run" line')
        elif line.reasons:
            why.append("its run is marked: " + "; ".join(line.reasons))
        return why
    return []


def _meets(line: Line) -> bool:
    """Whether the rule of the five tests is for the line: at most five tests failed, and those that it lists are among them."""
    return (
        line.verdict == "killed" and line.failed is not None and line.failed <= 5 and bool(line.listed)
        and set(line.listed) <= FIVE
    )


def _would_not_count(line: Line) -> str:
    """Why the line of a run that is listed apart would not count in a run of the check either."""
    why = [*line.run.voids, *["meets the rule of the five tests"] * _meets(line), *_spoils(line)]
    return f"; would not count: {'; '.join(why)}" if why else ""


def _numbers(numbers: list[int]) -> str:
    """Numbers as ranges: 1 to 3, 7."""
    pieces, start = [], None
    for index, number in enumerate(numbers):
        if start is None:
            start = number
        if index + 1 == len(numbers) or numbers[index + 1] != number + 1:
            pieces.append(str(start) if start == number else f"{start} to {number}")
            start = None
    return ", ".join(pieces)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
