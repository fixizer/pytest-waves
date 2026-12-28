#!/usr/bin/env python3
"""The cases of tests/mutation_records.py: the records of a check on two machines, and what it has to say of them.

Usage, from the root of a clone with a clean tree
    python -B docs/design/records_trials.py [COMMIT]

Each case is the records of a check in four parts on two machines, pc and
board-1, whose directories lie in a temporary one.  They are made here, in the
form that tests/mutation_part.py of this clone writes and for the list of this
clone; no test runs for them, and no other output of the check stands in them
but where a case puts it there.  A case can change a record after it was
written, for what the script of the part does not write by itself: what a
machine that went down leaves of it, output of pytest that reads like a line of
the check, or what only a hand does.
tests/mutation_records.py of this clone reads the records of a case, and it has
to name what the case says and no more: what is to be dealt with, with a report
to the user and without one, the entries that run again by name, those that are
reported without a verdict, the lines listed apart that would not count besides,
and the exit code; or why a file is no record.  A case can also give a piece of
what else the script says, of a file, a run or a line.

With COMMIT, a clone in the temporary directory gets the script of that earlier
commit, which reads the same records, and what it says is shown where it is
something else.

Exit codes: 0 when tests/mutation_records.py of this clone reads every case as
it has to; 1 when not; 2 when the trial cannot be made.

Section 6 of pytest-waves-architecture-plan.md says when these cases run.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, NamedTuple

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
import mutation_check  # noqa: E402  the list, and which entries a part holds
import mutation_part as part  # noqa: E402  the form of the records

ENTRIES = [mutation.name for mutation in mutation_check.MUTATIONS]
#: The tests of the suite, as the records and the command that reads them say.
TESTS = 200
PARTS = 4
#: When the check starts, in seconds: 2026-01-01T00:00:00Z.
BEGIN = 1767225600
#: The seconds that a run of the tests takes, by the last name of the directory of the machine: that of a control and that
#: of an entry, whose first test fails again.
SECONDS = {"pc": (10, 11), "board-1": (50, 55)}
#: A reason for which a run does not count.
LOAD = next(reason for reason in part.REASONS if "load" in reason)
#: What ``pip list`` says on every machine, in the environment with the lowest pytest-xdist, and where it is another one.
PIP = "pytest 9.2.0\npytest-xdist 3.9.0"
LOWEST, OTHER = PIP.replace("3.9.0", "3.8.0"), PIP.replace("9.2.0", "9.1.0")
#: What the check says of an entry behind its name.
ENDINGS = {
    "killed": "tests failed: {}", "SURVIVED": "all tests passed", "STALE": "the text stands 0 times in plugin.py",
    "BROKEN": "pytest ended with exit code 4 and no test result",
}
#: What the check says where it selects nothing, and no control runs.
REFUSED = "--workers takes a number from 1 on, not '0'"
NO_PART = "--part takes K/N with 1 <= K <= N, not {!r}"
NO_ENTRY = "no entry has one of these words in its name"
#: The line of a failure of the script of the part.
FAILURE = "tests/mutation_part.py failed: RuntimeError('brought about')"
#: The places of the lines in the record of a run with --part whose first entry has one failing test: the first line,
#: the state before, the command: line, the first line of the check, the control with its "this run" line, and that
#: entry with its test and its "this run" line; and from the end the exit code and the state after.
HEADER, BEFORE, COMMAND, SPLIT, CONTROL, OF_CONTROL, LINE, TEST, OF_LINE = range(9)
EXIT, AFTER = -2, -1
#: The five tests that a file of the eight names makes fail or skip (plan section 6).
OF_THE_FIVE = (
    "tests/test_registration.py::test_plugin_can_be_blocked_by_its_name",
    *(f"tests/test_node_ids.py::test_file_that_lf_skips_counts[{mode}]" for mode in ("sequential", "parallel")),
    *("tests/test_node_ids.py::test_two_services_whose_only_configuration_file_is_in_the_first_are_a_configuration_error"
      f"[{mode}]" for mode in ("sequential", "parallel")),
)


class Line(NamedTuple):
    """What the check and the script of the part write of one entry."""

    verdict: str = "killed"
    failed: int = 1
    seconds: int | None = None
    not_again: bool = False
    marked: bool = False
    #: A file of the eight names that a sample shows.
    file: str = ""
    #: Whether its run was cut off behind its failing tests, so that nothing stands after them, or right before them.
    last: bool = False
    bare: bool = False
    #: How many of the five tests that a stray file makes fail or skip stand first among those that fail.
    five: int = 0


class Says(NamedTuple):
    """What tests/mutation_records.py has to say: the exit code, and a piece of each text that it names."""

    code: int
    report: tuple[str, ...] = ()
    dealt: tuple[str, ...] = ()
    again: tuple[str, ...] = ()
    reported: tuple[str, ...] = ()
    #: The lines of the runs that are listed apart which would not count in a run of the check either.
    apart: tuple[str, ...] = ()
    #: Why a file is no record, with exit code 2.
    unreadable: tuple[str, ...] = ()
    #: Pieces of what it says besides, of a file, a run or a line.
    besides: tuple[str, ...] = ()


class Records:
    """The records of one case, for the commit at which they are read."""

    def __init__(self, directory: Path, commit: str, python: str = "/check/env/bin/python 3.15.3") -> None:
        self.directory, self.commit, self.python = directory, commit, python
        self.paths: list[str] = []

    def part(self, machine: str, number: int, hour: float, *before: str, name: str = "", **what) -> None:
        """Part ``number`` of the list on ``machine``, with its start in hours after that of the check."""
        first, last = mutation_check._bounds(len(ENTRIES), number, PARTS)
        self.run(machine, name or f"part-{number}", hour, [*before, "--part", f"{number}/{PARTS}"],
                 ENTRIES[first:last], **what)

    def run(
        self, machine: str, name: str, hour: float, arguments: list[str], entries: list[str], *,
        control: int | None = None, tests: int = TESTS, passed: bool = True, says: str = "",
        lines: dict[str, Line] | None = None, before: dict[str, str] | None = None, after: dict[str, str] | None = None,
        refused: bool = False, started: bool = True, cut: bool = False, shown: str = "", pip: str = PIP,
    ) -> None:
        """One run of tests/mutation_part.py.

        ``control`` gives the seconds of the control and ``tests`` the number that it reports, ``before`` and ``after``
        what a state shows, ``pip`` the versions, and ``shown`` another spelling of the directory of the machine.  A
        start that is ``refused`` ends after its state before, and so does one that is cut off before it has ``started`` its
        check; a run that is ``cut`` has no state after, and a check that selects nothing ``says`` so in place of its control.
        """
        now = BEGIN + 3600 * hour
        record = self._record(machine, name, shown)
        text = [self._at(now, f"{part.HEADER}a part: python tests/mutation_part.py {record} -- {shlex.join(arguments)}"),
                self._at(now, self._state("before", "before", **{"pip": pip} | (before or {})))]
        if refused:
            text.append(self._at(now, "start refused, exit code 2: what its state before shows"))
        if refused or not started:
            self._write(machine, name, text)
            return
        text.append(self._at(now, f"command: python tests/mutation_check.py {shlex.join(arguments)}"))

        def check(line: str) -> None:
            text.append(self._at(now, part.MARK + line))

        def sample(file: str) -> None:
            text.append(self._at(now, "sample: load 1.00, waited for a processor 0.1 s, memory available 9000 MB, "
                                      f"out-of-memory kills 0, temporary directory 9000 MB free, configuration files: {file}"))

        def took(seconds: int, marked: bool = False, file: str = "") -> None:
            reasons = [part.FILE_REASON.format(file)] * bool(file) + [LOAD] * marked
            if file:
                sample(file)
            text.append(self._at(now, (
                f"this run: {seconds} s, 3 samples at most 15.0 s apart, load at most {17 if marked else 1}.00, waited "
                "for a processor 0.1 s, memory available at least 9000 MB, out-of-memory kills 0, temporary directory "
                f"at least 9000 MB free, configuration files: {file or 'none'}"
                + (f"; DOES NOT COUNT: {'; '.join(reasons)}" if reasons else ""))))

        usual, killed = SECONDS.get(Path(machine).name, SECONDS["pc"])
        if says:
            check(says)
        else:
            _, split, words = mutation_check._arguments(arguments)
            if split:
                selected = sum(not words or any(word in entry for word in words) for entry in ENTRIES)
                first, last = mutation_check._bounds(selected, *split)
                check(f"part {split[0]}/{split[1]}: entries {first + 1} to {last} of the {selected} selected")
            seconds = usual if control is None else control
            now += seconds
            check(f"{'ok' if passed else 'FAILED':9} control (no change): "
                  + (f"{tests} tests passed" if passed else "the tests do not pass as they are"))
            took(seconds)
            for entry in entries if passed else ():
                line = (lines or {}).get(entry, Line())
                seconds = killed if line.seconds is None else line.seconds
                now += seconds
                if line.not_again:
                    workers = arguments[arguments.index("--workers") + 1] if "--workers" in arguments else "4"
                    check(f"not again: {entry}: failed with -n {workers} and in no second look: tests/test_a.py::test_b")
                check(f"{line.verdict:9} {entry}: {ENDINGS[line.verdict].format(line.failed)}")
                for number in range(min(line.failed, 4) if line.verdict == "killed" and not line.bare else 0):
                    check(" " * 12 + (OF_THE_FIVE[number] if number < line.five else f"tests/test_a.py::test_{number}"))
                if line.failed > 4 and line.verdict == "killed" and not line.bare:
                    check(" " * 12 + "...")
                if line.last or line.bare:
                    if line.file:
                        sample(line.file)
                    cut = True
                    break
                took(seconds, line.marked, line.file)
        if not cut:
            ok = passed and not says and all(line.verdict == "killed" for line in (lines or {}).values())
            text += [self._at(now, f"exit code: {0 if ok else 1}"),
                     self._at(now, self._state("after", "after", **{"pip": pip} | (after or {})))]
        self._write(machine, name, text)

    def state(self, machine: str, name: str, hour: float, **shows: str) -> None:
        """The --state form for the run of a record that was cut off; ``shows`` has what the state shows, or ``pip``."""
        now = BEGIN + 3600 * hour
        label = "after the part was cut off"
        command = shlex.join(["python", "tests/mutation_part.py", self._record(machine, name), "--state", label])
        self._write(machine, name, [self._at(now, f"{part.HEADER}a state alone: {command}"),
                                    self._at(now, self._state(label, "alone", **shows))])

    def change(self, how: Callable[[list[str]], list[str]]) -> None:
        """Change the record that was written last: ``how`` gives new lines for those that it has.

        A line has those that continue it, as a state has them; their places are above.
        """
        record = Path(self.paths[-1])
        lines = re.split(r"\n(?!    )", record.read_text(encoding="utf-8").removesuffix("\n"))
        changed = how(lines)
        assert changed != lines
        record.write_text("\n".join(changed) + "\n", encoding="utf-8", errors="surrogateescape")

    def replace(self, place: int, old: str, new: str) -> None:
        """Put ``new`` in the place of ``old`` in the line at ``place`` of the record that was written last."""
        self.change(lambda lines: [*lines[:place], lines[place].replace(old, new), *lines[place:][1:]])

    def add(self, place: int, text: str) -> None:
        """Put a line behind that at ``place`` of the record that was written last, with its time."""
        self.change(lambda lines: [*lines[:place], lines[place], f"{lines[place][:20]} {text}", *lines[place:][1:]])

    def cut(self, behind: str) -> None:
        """Let the record that was written last end behind the last ``behind`` in it, inside a line."""
        record = Path(self.paths[-1])
        text = record.read_text(encoding="utf-8")
        record.write_text(text[:text.rindex(behind) + len(behind)], encoding="utf-8")

    def copy(self) -> None:
        """Give a copy of the record that was written last as well, which is the last one then."""
        record = Path(self.paths[-1])
        self.paths.append(str(record.with_name(f"{record.stem}-copy.txt")))
        Path(self.paths[-1]).write_bytes(record.read_bytes())

    def _record(self, machine: str, name: str, shown: str = "") -> str:
        path = f"{self.directory}/{shown or machine}/{name}.txt"
        if path not in self.paths:
            self.paths.append(path)
        return path

    def _write(self, machine: str, name: str, lines: list[str]) -> None:
        file = self.directory / machine / f"{name}.txt"
        file.parent.mkdir(parents=True, exist_ok=True)
        with open(file, "a", encoding="utf-8") as record:
            record.write("\n".join(lines) + "\n")

    @staticmethod
    def _at(moment: float, text: str) -> str:
        return f"{part._utc(moment)} {text}"

    def _state(
        self, label: str, form: str, *, tree: str = "", hidden: str = "", file: str = "none", directory: str = "none",
        process: str = "", python: str = "", pip: str = PIP, temporary: str = "/tmp", kills: str = "0",
        commit: str = "", anyway: str = "no",
    ) -> str:
        lines = [
            f"state {label}", f"{part.COMMIT} {commit or self.commit}",
            f"{part.STATUS} " + (f"NOT EMPTY\n{tree}" if tree else "empty"),
            part.HIDDEN + (f"\n{hidden}" if hidden else " none"),
            f"{part.PYTHON} {python or self.python}", f"{part.PIP}\n{pip}",
            f"{part.SET_HERE if form == 'alone' else part.TAKEN_OUT} none",
        ]
        if form == "before":
            lines += [f"{part.NICENESS} -10; cores: 0,1", f"{part.OPTION} {anyway}"]
        lines += [
            f"{part.DIRECTORY} {temporary}", f"{part.FILES} {file}", f"{part.DF} {temporary.split()[0]}:\ntmpfs 9000M",
            f"{part.KILLS} {kills}",
            f"{part.DIRECTORIES} {directory}", part.PROCESSES + (f"\n{process}" if process else " none"),
        ]
        return "\n".join(lines).replace("\n", "\n    ")


#: What a state can show, how a record says it, and a piece of the text that names it.
SHOWN = {
    "a stray file": ({"file": "/tmp/tox.ini"}, "/tmp/tox.ini"),
    "a directory of a check": ({"directory": "/tmp/check-1"}, "/tmp/check-1"),
    "a tree that is not clean": ({"tree": " M README.md"}, "a tree that is not clean"),
    "a process of a check": ({"process": "77 python tests/mutation_check.py"}, "a process of a check"),
}
#: The state of a trial with a temporary directory of its own (docs/design/part_trials.py tempdir).
OWN = {"temporary": f"/srv/own{part.GIVEN}"}
#: What keeps a run with the versions of the check out of every rule, as its states show it.
OUTSIDE = {
    "a trial": OWN,
    "a start with --start-anyway": {"anyway": "yes: the lines of this part do not count for a full check"},
    "a run of another commit": {"commit": "0" * 40},
}
#: The entry for which the cases of the times and of the runs by name have a line of their own, the first of the list, and
#: the one after it, in the same part.
ONE, TWO = ENTRIES[:2]

CASES: dict[str, tuple[Callable[[Records], None], Says]] = {}


def case(name: str, code: int, **says: tuple[str, ...]):
    """The records that the function writes, and what the script has to say of them."""

    def add(function: Callable[[Records], None]) -> Callable[[Records], None]:
        assert name not in CASES
        CASES[name] = function, Says(code, **says)
        return function

    return add


def _whole(records: Records, *before: str, **what) -> None:
    """A check without trouble but for what its first part gets: two parts on each machine, with its times.

    The control of the second part of pc takes a second more, so that the shortest one is neither the last nor the longest.
    The first part is written last, so that a case can change its record.
    """
    records.part("pc", 2, 1, *before, control=SECONDS["pc"][0] + 1)
    records.part("board-1", 3, 0, *before)
    records.part("board-1", 4, 5, *before)
    records.part("pc", 1, 0, *before, **what)


@case("parts on two machines, one of which takes five times as long", 0)
def _(records):
    _whole(records)


@case("the same, but its last part a run by name with a word that every name holds", 1)
def _(records):  # it holds nothing for the end of the check, though each of its lines counts
    records.part("pc", 1, 0)
    records.part("pc", 2, 1)
    records.part("board-1", 3, 0)
    records.part("board-1", 4, 5, " ")


for _what, _old, _new in (
    ("another part", f"part 1/{PARTS}", f"part 2/{PARTS}"),
    ("a list with an entry more", f"{len(ENTRIES)} selected", f"{len(ENTRIES) + 1} selected"),
):
    @case(f"a part whose first line is that of {_what}", 0, report=("fits another split than its command",))
    def _(records, old=_old, new=_new):
        _whole(records)
        records.replace(SPLIT, old, new)


# --workers N is no word and no other selection.


@case("parts with --workers", 0)
def _(records):
    _whole(records, "--workers", "8")


@case("parts with a number of workers of two digits", 0)
def _(records):
    _whole(records, "--workers", "16")


@case("a run by name with --workers", 0)
def _(records):
    _whole(records, lines={ONE: Line(marked=True)})
    records.run("pc", "by-name-1", 10, ["--workers", "8", "--part", "1/1", ONE], [ONE])


@case("a run by name with --workers whose words select no entry", 0)
def _(records):  # a number that is read as a word would select every entry with it in its name
    _whole(records)
    records.run("pc", "by-name-1", 10, ["--workers", "8", "--part", "1/1", "no such entry"], [], says=NO_ENTRY)


@case("a control that failed, with --workers", 1, dealt=("part-2.txt",))
def _(records):
    records.part("pc", 1, 0)
    records.part("pc", 2, 1, "--workers", "8", passed=False)
    records.part("board-1", 3, 0)
    records.part("board-1", 4, 5)


@case("the same, and the part once more", 0)
def _(records):
    _whole(records)
    records.part("pc", 2, 8, "--workers", "8", passed=False, name="part-2-failed")
    records.part("pc", 2, 10, "--workers", "8", name="part-2-again")


@case("the same, and the part once more with another number", 0)
def _(records):
    _whole(records)
    records.part("pc", 2, 8, "--workers", "8", passed=False, name="part-2-failed")
    records.part("pc", 2, 10, "--workers", "4", name="part-2-again")


@case("a control that failed on one machine, and its part once more on the other", 0)
def _(records):
    _whole(records)
    records.part("pc", 2, 8, "--workers", "8", passed=False, name="part-2-failed")
    records.part("board-1", 2, 10, "--workers", "4", name="part-2-again")


@case("a number of workers that the check refuses", 0)
def _(records):
    _whole(records)
    records.part("pc", 1, 10, "--workers", "0", name="refused", says=REFUSED)


@case("a control that failed, and its part once more with a number that the check refuses", 1, dealt=("part-2-failed.txt",))
def _(records):
    records.part("pc", 1, 0)
    records.part("pc", 2, 1, "--workers", "8", passed=False, name="part-2-failed")
    records.part("pc", 2, 2, "--workers", "8", "--workers", "0", name="part-2-again", says=REFUSED)
    records.part("board-1", 3, 0)
    records.part("board-1", 4, 5)


@case("a control that failed, and its part once more with --workers between --part and its value", 1, dealt=("part-2-failed.txt",))
def _(records):  # the check takes --workers for the value of --part
    records.part("pc", 1, 0)
    records.part("pc", 2, 1, "--workers", "8", passed=False, name="part-2-failed")
    records.run("pc", "part-2-again", 2, ["--part", "--workers", "8", f"2/{PARTS}"], [],
                says=NO_PART.format("--workers"))
    records.part("board-1", 3, 0)
    records.part("board-1", 4, 5)


# No line of a run counts whose control does not report every test of the suite.


@case("a control that reports a test less", 1,
      dealt=(f"its control reports {TESTS - 1} tests passed, not the {TESTS} of ",))
def _(records):
    _whole(records, tests=TESTS - 1)


@case("the same, and output behind it that reads like one that reports them all", 1,
      dealt=(f"its control reports {TESTS - 1} tests passed, not the {TESTS} of ",))
def _(records):
    _whole(records, tests=TESTS - 1)
    records.add(CONTROL, f"{part.MARK}{'ok':9} control (no change): {TESTS} tests passed")


@case("a control for which the check found no number of tests", 1, dealt=("its control reports None tests passed",))
def _(records):
    _whole(records)
    records.replace(CONTROL, f" {TESTS} tests", " ? tests")


@case("a control that failed in a run by name of two entries", 0, dealt=("its control failed",))
def _(records):
    _whole(records)
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE, TWO], [ONE, TWO], passed=False)


# An entry of a part that was cut off before its line runs again by name, and so does one of a run that can get no state
# after any more, of a run by name only one with a line there.  A line of an earlier run does not end that.


def _of_one(records: Records, number: int, hour: float, name: str = "of-one", **what) -> None:
    """A part that holds one entry, of as many parts as the list has entries."""
    records.run("pc", name, hour, ["--part", f"{number}/{len(ENTRIES)}"], [ENTRIES[number - 1]], **what)


@case("a part that was cut off before its first line", 1, again=("holds it and has no line of it",))
def _(records):
    _whole(records)
    _of_one(records, 1, 10)
    records.change(lambda lines: lines[:SPLIT])
    records.state("pc", "of-one", 11)


@case("the same by a signal, with the line of a failure behind that of the signal", 1,
      report=("tests/mutation_part.py failed after the check ended",), again=("holds it and has no line of it",))
def _(records):  # what comes first ends the run
    _whole(records)
    _of_one(records, 1, 10)
    records.change(lambda lines: lines[:SPLIT] + lines[AFTER:])
    records.add(COMMAND, "cut off by signal 15")
    records.add(COMMAND + 1, FAILURE)


@case("a run by name of two entries that was cut off behind the first", 0)
def _(records):
    _whole(records)
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE, TWO], [ONE], cut=True)
    records.state("pc", "by-name-1", 11)


@case("the same, and in place of its --state form another run in its record", 1,
      dealt=("no state after can be written for it any more",), again=(f"1 {ONE!r}: ",))
def _(records):
    _whole(records)
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE, TWO], [ONE], cut=True)
    _of_one(records, 3, 12, "by-name-1")


@case("a part that was cut off, and another run in its record", 1,
      dealt=("no state after can be written for it any more",), again=("can get no state after any more",))
def _(records):
    _whole(records)
    _of_one(records, 1, 10, cut=True)
    _of_one(records, 3, 12)


# A run by name with pytest-xdist 3.8.0 that was cut off is named until its arguments have run to their end with 3.8.0.


def _cut_with_lowest(records: Records) -> list[str]:
    """A check without trouble, and such a run after it, with its --state form; the arguments of the run."""
    arguments = ["--part", "1/1", ONE]
    _whole(records)
    records.run("pc", "lowest", 10, ["--workers", "8", *arguments], [], cut=True, pip=LOWEST)
    records.state("pc", "lowest", 11, pip=LOWEST)
    return arguments


@case("a run with pytest-xdist 3.8.0 that was cut off", 0, dealt=("run it again with pytest-xdist 3.8.0",))
def _(records):
    _cut_with_lowest(records)


@case("the same, and once more with another number of workers", 0)
def _(records):
    records.run("pc", "lowest-again", 12, ["--workers", "4", *_cut_with_lowest(records)], [ONE], pip=LOWEST)


@case("the same, and once more with pytest-xdist 3.9.0", 0, dealt=("run it again with pytest-xdist 3.8.0",))
def _(records):
    records.run("pc", "lowest-again", 12, ["--workers", "8", *_cut_with_lowest(records)], [ONE])


@case("the same, and once more with a number that the check refuses", 0, dealt=("run it again with pytest-xdist 3.8.0",))
def _(records):
    records.run("pc", "lowest-again", 12, ["--workers", "8", "--workers", "0", *_cut_with_lowest(records)], [], says=REFUSED,
                pip=LOWEST)


@case("the same, and once more on the other machine", 0)
def _(records):
    records.run("board-1", "lowest-again", 12, _cut_with_lowest(records), [ONE], pip=LOWEST)


@case("the same, and once more, cut off as well", 0, dealt=("/pc/lowest.txt", "/pc/lowest-again.txt"))
def _(records):
    records.run("pc", "lowest-again", 12, _cut_with_lowest(records), [], cut=True, pip=LOWEST)
    records.state("pc", "lowest-again", 13, pip=LOWEST)


# Before a machine has run a part, its first run can be one with pytest-xdist 3.8.0, which is not the measure of the versions.


@case("a run with pytest-xdist 3.8.0 before every other one, and one by name with 3.9.0", 1)
def _(records):
    records.run("pc", "lowest", 0, ["--part", "1/1", ONE], [ONE], pip=LOWEST)
    records.run("pc", "by-name-1", 1, ["--part", "1/1", ONE], [ONE])


@case("a run with pytest-xdist 3.8.0 alone, which was cut off", 1, dealt=("run it again with pytest-xdist 3.8.0",))
def _(records):
    records.run("pc", "lowest", 0, ["--part", "1/1", ONE], [], cut=True, pip=LOWEST)
    records.state("pc", "lowest", 1, pip=LOWEST)


@case("a part with pytest-xdist 3.8.0 that was cut off", 0)
def _(records):  # only a run by name with it decides what becomes of an entry
    _whole(records)
    records.part("pc", 2, 10, name="lowest", cut=True, pip=LOWEST)
    records.state("pc", "lowest", 11, pip=LOWEST)


@case("an entry under which one of the five tests alone fails with pytest-xdist 3.8.0", 0, apart=(f"killed {ONE!r}",))
def _(records):
    _whole(records)
    records.run("pc", "lowest", 10, ["--part", "1/1", ONE, TWO], [ONE, TWO], lines={ONE: Line(five=1)}, pip=LOWEST)


@case("an entry whose run is marked with pytest-xdist 3.8.0", 0, apart=("its run is marked",))
def _(records):
    _whole(records)
    records.run("pc", "lowest", 10, ["--part", "1/1", ONE, TWO], [ONE, TWO], lines={ONE: Line(marked=True)}, pip=LOWEST)


@case("a run with pytest-xdist 3.8.0 whose state after is of another commit", 0, report=("differs from its state before",),
      apart=("its state after differs from its state before",))
def _(records):
    _whole(records)
    records.run("pc", "lowest", 10, ["--part", "1/1", ONE], [ONE], pip=LOWEST, after=OUTSIDE["a run of another commit"])


@case("a part with pytest-xdist 3.8.0 that started first, and one with 3.9.0", 1,
      report=("its Python or pip list is neither that of the measure",))
def _(records):
    records.part("pc", 1, 0, pip=LOWEST)
    records.part("pc", 2, 1)


# The rule of the five tests sends an entry back once; a second line that meets it is reported.


@case("an entry under which one of the five tests alone fails", 1, again=("is sent back by the rule of the five tests",))
def _(records):
    _whole(records, lines={ONE: Line(five=1)})


@case("the same, and once more with another test", 0)
def _(records):
    _whole(records, lines={ONE: Line(five=1)})
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE])


@case("the same, and once more, surviving", 1, again=("is SURVIVED: with 3.9.0 and 3.8.0",))
def _(records):  # the first line does not count
    _whole(records, lines={ONE: Line(five=1)})
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line("SURVIVED")})


@case("the same, and once more with another of the five", 1,
      reported=("a second line meets the rule of the five tests: ",),
      besides=("does not count: meets the rule of the five tests a second time",))
def _(records):
    _whole(records, lines={ONE: Line(five=1)})
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line(failed=2, five=2)})


@case("the same, the second run cut off right behind its line", 1,
      reported=("a second line meets the rule of the five tests: ",))
def _(records):  # which does not run again by name
    _whole(records, lines={ONE: Line(five=1)})
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line(failed=2, five=2, last=True)})
    records.state("pc", "by-name-1", 11)


@case("a run by name that was cut off before its failing tests, and once more with one of the five", 1,
      again=("is sent back by the rule of the five tests",))
def _(records):
    _whole(records)
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line(bare=True)})
    records.state("pc", "by-name-1", 11)
    records.run("pc", "by-name-2", 12, ["--part", "1/1", ONE], [ONE], lines={ONE: Line(five=1)})


@case("an entry under which one of the five tests and another one fail", 0)
def _(records):
    _whole(records, lines={ONE: Line(failed=2, five=1)})


@case("an entry under which five tests fail, of which the four that its line lists are of the five", 1, again=(ONE,))
def _(records):
    _whole(records, lines={ONE: Line(failed=5, five=4)})


@case("an entry under which six tests fail, of which the four that its line lists are of the five", 0)
def _(records):
    _whole(records, lines={ONE: Line(failed=6, five=4)})


@case("an entry under which one of the five tests alone fails, and output behind it that reads like another test", 1,
      again=("is sent back by the rule of the five tests",))
def _(records):  # another line of the check ends the list of the failing tests
    _whole(records, lines={ONE: Line(five=1)})
    records.add(TEST, f"{part.MARK}a line of output")
    records.add(TEST + 1, f"{part.MARK}{' ' * 12}tests/test_a.py::test_b")


@case("an entry under which five tests fail, four of them of the five, and the same output behind their list", 1,
      again=("is sent back by the rule of the five tests",))
def _(records):  # "...", which stands behind the fourth
    _whole(records, lines={ONE: Line(failed=5, five=4)})
    records.add(TEST + 4, f"{part.MARK}{' ' * 12}tests/test_a.py::test_b")


# A run that did not start its check is named until its command line has run, on whatever machine.


@case("a run that did not start its check", 0, dealt=("it did not start its check: run it again",))
def _(records):
    _whole(records)
    records.part("pc", 2, 10, name="part-2-not-started", started=False)


@case("the same, and another part later", 0, dealt=("it did not start its check: run it again",))
def _(records):
    _whole(records)
    records.part("pc", 2, 10, name="part-2-not-started", started=False)
    records.part("pc", 1, 11, name="part-1-again")


for _what, _old, _new in (
    ("another option of the script", " -- ", " --nice -10 -- "), ("another Python", ": python ", ": /srv/python "),
):
    @case(f"the same, and its command line once more with {_what}", 0,
          dealt=("it did not start its check: run it again",))
    def _(records, old=_old, new=_new):
        _whole(records)
        records.part("pc", 2, 10, name="part-2-not-started", started=False)
        records.part("pc", 2, 11, name="part-2-again")
        records.replace(HEADER, old, new)


@case("the same, and its command line once more on the other machine, later", 0)
def _(records):
    _whole(records)
    records.part("pc", 4, 0.9, name="part-4-not-started", started=False)


@case("a run whose command: line was cut", 0,
      dealt=("it did not start its check (its command line was cut): run it again",))
def _(records):
    _whole(records)
    records.part("pc", 2, 10, name="part-2-cut")
    records.cut(" command: python")


# A failure of the script of the part is reported wherever its line stands.

for _where, _keep, _place, _dealt in (
    ("before the command: line of the run", lambda lines: lines[:COMMAND], BEFORE,
     ("it did not start its check: run it again",)),
    ("before the line of its control", lambda lines: lines[:CONTROL] + lines[AFTER:], SPLIT,
     ("tests/mutation_part.py failed before the line of its control: no line of it counts",)),
    ("after the line of its control", lambda lines: lines[:EXIT] + lines[AFTER:], OF_LINE, ()),
    ("after the check ended", lambda lines: lines[:AFTER], -1, ("no state after: write it before anything else",)),
):
    @case(f"a run in which the script of the part failed {_where}", 0, dealt=_dealt,
          report=(f"tests/mutation_part.py failed {_where} (RuntimeError(",))
    def _(records, keep=_keep, place=_place):
        _whole(records)
        records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE])
        records.change(keep)
        records.add(place, FAILURE)


@case("a survivor in a run by name in which the script of the part failed after it", 1,
      report=("tests/mutation_part.py failed after the line of its control",),
      again=("is SURVIVED: with 3.9.0 and 3.8.0",), reported=("its lines that count differ: ",))
def _(records):  # what the run had shown until then counts
    _whole(records)
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line("SURVIVED")})
    records.replace(EXIT, "exit code: 1", FAILURE)


@case("a run that was cut off, and a failure of the script of the part in its --state form", 0,
      dealt=("no state after: write it before anything else",),
      report=("tests/mutation_part.py failed in a state alone (the --state form) (RuntimeError(",))
def _(records):
    _whole(records)
    records.part("pc", 2, 10, name="part-2-cut", cut=True)
    records.state("pc", "part-2-cut", 11)
    records.change(lambda lines: lines[:AFTER])
    records.add(-1, FAILURE)


# The versions are measured over all machines together.


@case("a machine with another pip list, whose parts started later", 1, report=("part-3.txt", "part-4.txt"))
def _(records):
    records.part("pc", 1, 0)
    records.part("pc", 2, 1)
    records.part("board-1", 3, 0.5, pip=OTHER)
    records.part("board-1", 4, 5, pip=OTHER)


@case("a machine with another version of Python, whose parts started later", 1, report=("part-3.txt", "part-4.txt"))
def _(records):
    there = {"python": "/check/env/bin/python 3.15.2"}
    records.part("pc", 1, 0)
    records.part("pc", 2, 1)
    records.part("board-1", 3, 0.5, before=there, after=there)
    records.part("board-1", 4, 5, before=there, after=there)


@case("a machine with the same version of Python in another place", 0)
def _(records):
    there = {"python": "/srv/env/bin/python 3.15.3"}
    records.part("pc", 1, 0)
    records.part("pc", 2, 1)
    records.part("board-1", 3, 0.5, before=there, after=there)
    records.part("board-1", 4, 5, before=there, after=there)


@case("a run by name with pytest-xdist 3.8.0 and another pytest", 0,
      report=("its Python or pip list is neither that of the measure",))
def _(records):
    _whole(records)
    records.run("pc", "other", 10, ["--part", "1/1", ONE], [ONE], pip=OTHER.replace("3.9.0", "3.8.0"))


@case("a run with another pip list whose --part the check refuses, before every other one", 0,
      report=("its Python or pip list is neither that of the measure",))
def _(records):  # it is not the measure
    _whole(records)
    five = f"{PARTS + 1}/{PARTS}"
    records.run("pc", "refused", -1, ["--part", five], [], says=NO_PART.format(five), pip=OTHER)


# No line of a run counts whose state before shows a reason of the refusal, or whose state after differs from it or is
# none.

for _what, _shows in (
    ("a tree that is not clean", {"tree": " M README.md"}), ("a file of the eight names", {"file": "/tmp/tox.ini"}),
    ("a directory of a check", {"directory": "/tmp/check-1"}),
    ("a process of a check", {"process": "77 python tests/mutation_check.py"}),
    ("a temporary directory that is not /tmp", {"temporary": f"/var/tmp{part.ELSEWHERE}"}),
):
    @case(f"a part that started its check though its state before shows {_what}", 1,
          report=(f"its state before shows a reason of the refusal ({_what}) and it was not started with ",))
    def _(records, shows=_shows):
        _whole(records, before=shows)


@case("a part with the line of a refused start behind its command: line", 1)
def _(records):
    _whole(records)
    records.add(COMMAND, "start refused, exit code 2: what its state before shows")


for _what, _shows, _text in (
    ("another commit", {"commit": "0" * 40}, "another commit, 000000000000"),
    ("a file that is hidden from git status", {"hidden": "ignored dist/"}, "a tree that is not clean"),
    ("another Python", {"python": "/usr/bin/python 3.15.3"}, "another Python, /usr/bin/python 3.15.3"),
    ("another pip list", {"pip": OTHER}, "another pip list"),
):
    @case(f"a part whose state after shows {_what}", 1,
          report=(f"its state after differs from its state before ({_text})",))
    def _(records, shows=_shows):
        _whole(records, after=shows)


for _what, _change in (
    ("without the end of its last line", lambda records: records.cut(" none")),
    ("in whose last line a second process was cut", lambda records: records.replace(
        AFTER, f"{part.PROCESSES} none",
        f"{part.PROCESSES}\n    77 python tests/mutation_check.py\n    78 pyth{part.CUT}")),
    ("with an answer that was not read", lambda records: records.replace(
        AFTER, ":\n    tmpfs 9000M", f": {part.UNREAD}`df -h /tmp` did not end within {part.LIMIT} s")),
    ("without a commit", lambda records: records.replace(AFTER, records.commit, "?")),
    ("in which a line stands in the place of another", lambda records: records.replace(
        AFTER, f"\n    {part.PIP}\n", f"\n    {part.TAKEN_OUT} none\n")),
    ("and one more", lambda records: records.change(lambda lines: [*lines, lines[AFTER]])),
):
    @case(f"a part with a state after {_what}", 1, dealt=("no state after: write it before anything else",))
    def _(records, change=_change):
        _whole(records)
        change(records)


@case("a part whose state before stands behind its command: line", 1, report=("no state before: no line of it counts",))
def _(records):
    _whole(records)
    records.change(lambda lines: [lines[HEADER], lines[COMMAND], lines[BEFORE], *lines[SPLIT:]])


@case("a part that was cut off, and the directory of its check in its --state form", 0,
      dealt=("/tmp/check-1 (the part's own, left by the cut-off)",))
def _(records):
    _whole(records)
    records.part("pc", 2, 10, name="part-2-cut", cut=True)
    records.state("pc", "part-2-cut", 11, directory="/tmp/check-1")


@case("the same, and a --state form that did not look in /tmp", 0,
      report=(f"has the temporary directory /var/tmp{part.ELSEWHERE_ALONE}, which is not /tmp",))
def _(records):
    _whole(records)
    records.part("pc", 2, 10, name="part-2-cut", cut=True)
    records.state("pc", "part-2-cut", 11, temporary=f"/var/tmp{part.ELSEWHERE_ALONE}")


@case("the same, and a --state form of a trial", 0, dealt=("no state after: write it before anything else",))
def _(records):  # which is the state after of a trial only
    _whole(records)
    records.part("pc", 2, 10, name="part-2-cut", cut=True)
    records.state("pc", "part-2-cut", 11, **OWN)


@case("the same, and two --state forms, the second with a tree that is not clean", 0,
      dealt=("its state shows a tree that is not clean",))
def _(records):  # the first is its state after
    _whole(records)
    records.part("pc", 2, 10, name="part-2-cut", cut=True)
    records.state("pc", "part-2-cut", 11)
    records.state("pc", "part-2-cut", 12, **SHOWN["a tree that is not clean"][0])


# What a state shows is of its machine: what the state after of a part shows, or that before of a start that it makes the
# script refuse.  A tree that is not clean, or a process, in a state after is reported to the user, whatever comes later.


def _shown(what: str, refused: bool) -> None:
    shows, text = SHOWN[what]
    where = "at a start that is refused" if refused else "after a part"

    def begin(records: Records) -> None:
        records.part("pc", 1, 0)
        if refused:
            records.part("board-1", 3, 0, before=shows, refused=True, name="part-3-refused")
        else:
            records.part("board-1", 3, 0, after=shows)
        records.part("pc", 2, 5)

    @case(f"{what} {where}, and a later state of another machine", 1, dealt=(text,))
    def _(records):
        begin(records)

    @case(f"{what} {where}, and a later state of its machine", 0)
    def _(records):
        begin(records)
        if refused:
            records.part("board-1", 3, 6)
        records.part("board-1", 4, 11)


for _what, (_shows, _) in SHOWN.items():
    if not {"tree", "process"} & set(_shows):
        _shown(_what, refused=False)
    _shown(_what, refused=True)


@case("a tree that is not clean after a part, and a later state of its machine", 1, report=("differs from its state before",))
def _(records):
    records.part("pc", 1, 0)
    records.part("board-1", 3, 0, after=SHOWN["a tree that is not clean"][0])
    records.part("pc", 2, 5)
    records.part("board-1", 4, 11)


@case("a tree that is not clean after a part, and no later state of its machine", 1,
      report=("differs from its state before",))
def _(records):  # it is not named once more, to be cleaned
    records.part("pc", 1, 0)
    records.part("pc", 2, 5)
    records.part("board-1", 3, 0, after=SHOWN["a tree that is not clean"][0])


@case("a process of a check after a part, and a later state of its machine", 0, report=("a process of a check",))
def _(records):
    records.part("pc", 1, 0)
    records.part("board-1", 3, 0, after=SHOWN["a process of a check"][0])
    records.part("pc", 2, 5)
    records.part("board-1", 4, 11)


for _what in "a tree that is not clean", "a process of a check":
    @case(f"{_what} at two starts that are refused, one after the other", 1, dealt=("/refused-1.txt", "/refused-2.txt"))
    def _(records, shows=SHOWN[_what][0]):  # the later state does not clear what it shows itself
        records.part("pc", 1, 0)
        for number in 1, 2:
            records.part("board-1", 3, number, before=shows, refused=True, name=f"refused-{number}")

    @case(f"{_what} at a start that is refused, a later state without it, and one more such start", 1, dealt=("/refused-2.txt",))
    def _(records, shows=SHOWN[_what][0]):  # one state that does not show it any more is enough
        records.part("pc", 1, 0)
        records.part("board-1", 3, 1, before=shows, refused=True, name="refused-1")
        records.part("board-1", 3, 2)
        records.part("board-1", 4, 3, before=shows, refused=True, name="refused-2")


@case("a stray file that two machines show, and a later state of one of them", 1, dealt=("board-1/part-3.txt",))
def _(records):
    records.part("pc", 1, 0, after=SHOWN["a stray file"][0])
    records.part("board-1", 3, 0, after=SHOWN["a stray file"][0])
    records.part("pc", 2, 5)


@case("the same without that state", 1, dealt=("board-1/part-3.txt", "pc/part-1.txt"))
def _(records):
    records.part("pc", 1, 0, after=SHOWN["a stray file"][0])
    records.part("board-1", 3, 0, after=SHOWN["a stray file"][0])


@case("a stray file on one of two machines whose directories have the same last name", 1, dealt=("a/board-1/part-3.txt",))
def _(records):
    records.part("pc", 1, 0)
    records.part("a/board-1", 3, 0, after=SHOWN["a stray file"][0])
    records.part("b/board-1", 4, 5)


@case("a stray file after a part, and a later start of its machine that is refused for another reason", 1, dealt=("/tmp/check-1",))
def _(records):  # that start clears it, though it starts nothing
    records.part("pc", 1, 0)
    records.part("board-1", 3, 0, after=SHOWN["a stray file"][0])
    records.part("board-1", 4, 5, before=SHOWN["a directory of a check"][0], refused=True, name="refused")
    records.part("pc", 2, 5)


@case("a stray file and a directory of a check, and a later start of their machine that is refused for a full /tmp", 1,
      dealt=("/tmp/tox.ini", "/tmp/check-1", "a sample of "), again=(ONE,))
def _(records):  # tempfile then takes /var/tmp, where that start looks
    records.part("pc", 1, 0, lines={ONE: Line(file="/tmp/setup.py")})
    records.part("board-1", 3, 0, after=SHOWN["a stray file"][0] | SHOWN["a directory of a check"][0])
    for machine in "pc", "board-1":
        records.part(machine, 4, 5, before={"temporary": f"/var/tmp{part.ELSEWHERE}"}, refused=True, name="refused")


@case("such a start that shows a stray file and a directory of a check, and a later state of its machine", 0)
def _(records):  # the later one looks in /tmp again: both have been removed
    _whole(records)
    there = {"temporary": f"/var/tmp{part.ELSEWHERE}", "file": "/tox.ini", "directory": "/var/tmp/check-1"}
    records.part("board-1", 4, 4.6, before=there, refused=True, name="refused")


@case("a stray file and a directory of a check, and a later trial of their machine with a temporary directory of its own", 1,
      dealt=("/tmp/tox.ini", "/tmp/check-1", "a sample of "), again=(ONE,))
def _(records):  # the trial looks there
    records.part("pc", 1, 0, lines={ONE: Line(file="/tmp/setup.py")})
    records.part("board-1", 3, 0, after=SHOWN["a stray file"][0] | SHOWN["a directory of a check"][0])
    for machine in "pc", "board-1":
        records.part(machine, 4, 5, before=OWN, after=OWN, name="trial")


@case("such a trial that leaves a stray file and a directory of a check, and a later one in the same directory", 0)
def _(records):  # both have been removed before it
    _whole(records)
    records.part("board-1", 4, 10, before=OWN, after=OWN | {"file": "/srv/own/tox.ini", "directory": "/srv/own/check-1"},
                 name="one")
    records.part("board-1", 4, 15, before=OWN, after=OWN, name="two")


@case("a stray file that only a sample of such a trial shows, and a later one in the same directory", 0,
      apart=("/srv/own/tox.ini",))
def _(records):
    _whole(records)
    records.part("board-1", 4, 10, before=OWN, after=OWN, lines={ENTRIES[-1]: Line(file="/srv/own/tox.ini")}, name="one")
    records.part("board-1", 4, 15, before=OWN, after=OWN, name="two")


@case("a stray file, a later state without it, and after that such a trial", 0)
def _(records):  # one state that does not show it any more is enough
    records.part("pc", 1, 0)
    records.part("board-1", 3, 0, after=SHOWN["a stray file"][0])
    records.part("pc", 2, 5)
    records.part("board-1", 4, 5)
    records.part("board-1", 4, 10, before=OWN, after=OWN, name="trial")


# A start by hand while a part runs is refused.  Its state came before what the part shows after it, so it clears nothing.


@case("a start that is refused while a part runs, whose state after shows a stray file", 1, dealt=("/tmp/tox.ini", "/tmp/check-1"))
def _(records):
    records.part("pc", 1, 0)
    records.part("board-1", 3, 0, after=SHOWN["a stray file"][0])
    records.part("board-1", 4, 0.001, before=SHOWN["a directory of a check"][0], refused=True, name="refused")
    records.part("pc", 2, 5)


@case("such a start, and a stray file that only a sample shows after it", 1, dealt=("a sample of ", "/tmp/check-1"),
      again=(ENTRIES[-1],))
def _(records):
    records.part("pc", 1, 0)
    records.part("board-1", 4, 0, lines={ENTRIES[-1]: Line(file="/tmp/tox.ini")})
    records.part("board-1", 3, 0.001, before=SHOWN["a directory of a check"][0], refused=True, name="refused")
    records.part("pc", 2, 5)


@case("such a start after a part was cut off, and a --state form that shows a stray file", 0,
      dealt=("/tmp/tox.ini", "/tmp/check-1"))
def _(records):
    _whole(records)
    records.part("board-1", 3, 10, cut=True, name="cut")
    records.part("board-1", 3, 11, before=SHOWN["a directory of a check"][0], refused=True, name="refused")
    records.state("board-1", "cut", 12, **SHOWN["a stray file"][0])


@case("a stray file at a start that is refused, and a later --state form", 0, dealt=("/tmp/tox.ini",))
def _(records):  # it clears nothing of what a state shows
    _whole(records)
    records.part("pc", 1, 6, before=SHOWN["a stray file"][0], refused=True, name="refused")
    records.state("pc", "refused", 7)


@case("a stray file that only a sample shows", 1, dealt=("a sample of ",), again=(ONE,))
def _(records):
    records.part("pc", 1, 0, lines={ONE: Line(file="/tmp/tox.ini")})
    records.part("board-1", 3, 0)
    records.part("board-1", 4, 5)
    records.part("board-1", 2, 10)


@case("the same, and a later state of its machine", 1, again=(ONE,))
def _(records):
    _whole(records, lines={ONE: Line(file="/tmp/tox.ini")})


@case("a stray file that a sample and the state after show", 1, dealt=("its state after shows a file of the eight names",),
      again=(ONE,))
def _(records):  # it is named once
    records.part("pc", 2, 0)
    records.part("board-1", 3, 0)
    records.part("board-1", 4, 5)
    records.part("pc", 1, 10, lines={ONE: Line(file="/tmp/tox.ini")}, after=SHOWN["a stray file"][0])


@case("a stray file that only samples show, on two machines", 1, dealt=("board-1/part-4.txt", "pc/part-1.txt"),
      again=(ONE, ENTRIES[-1]))
def _(records):
    records.part("board-1", 2, 0)
    records.part("board-1", 3, 5)
    records.part("board-1", 4, 9, lines={ENTRIES[-1]: Line(file="/tmp/tox.ini")})
    records.part("pc", 1, 10, lines={ONE: Line(file="/tmp/tox.ini")})


@case("a run of another machine between a run that was cut off and its --state form", 0)
def _(records):
    records.part("pc", 1, 0)
    records.part("board-1", 3, 0, cut=True)
    records.part("pc", 2, 5)
    records.state("board-1", "part-3", 6)
    records.part("board-1", 4, 7)


@case("a run of the same machine between them", 0, report=("part-4.txt",))
def _(records):
    records.part("pc", 1, 0)
    records.part("board-1", 3, 0, cut=True)
    records.part("pc", 2, 5)
    records.part("board-1", 4, 5)
    records.state("board-1", "part-3", 10)


@case("a run that was cut off, and its line once more in the same record", 0, dealt=(
    "a run that started its check stands after it in its record: no state after can be written for it any more",))
def _(records):
    _whole(records)
    records.part("pc", 1, 10, cut=True, name="part-1-more")
    records.part("pc", 1, 12, name="part-1-more")


@case("one directory written in two ways", 0)
def _(records):
    records.part("pc", 1, 0)
    records.part("board-1", 3, 0, after=SHOWN["a stray file"][0])
    records.part("pc", 2, 5)
    records.part("board-1", 4, 6, shown="pc/../board-1")


@case("a link to a record in the directory of another machine", 1, dealt=("/tmp/tox.ini",))
def _(records):
    records.part("pc", 1, 0)
    records.part("pc", 2, 5)
    records.part("board-1", 3, 0, after=SHOWN["a stray file"][0])
    (records.directory / "pc/linked.txt").symlink_to("../board-1/part-3.txt")
    records.paths[-1] = f"{records.directory}/pc/linked.txt"


@case("a link to a directory", 0)
def _(records):
    records.directory.mkdir(parents=True)
    (records.directory / "link").symlink_to("board-1")
    records.part("pc", 1, 0)
    records.part("board-1", 3, 0, after=SHOWN["a stray file"][0])
    records.part("pc", 2, 5)
    records.part("board-1", 4, 6, shown="link")


# A trial, a start with --start-anyway and a run of another commit change nothing of what the other runs need or are measured by,
# but that a run of any commit has shown that a command line starts its check.


def _outside(what: str, shows: dict[str, str]) -> None:

    @case(f"runs beside a short control of {what}", 0)
    def _(records):
        _whole(records)
        records.part("pc", 2, 10, control=4, before=shows, after=shows, name="outside")

    @case(f"a control that failed, and its part once more as {what}", 0, dealt=("part-2-failed.txt",))
    def _(records):
        _whole(records)
        records.part("pc", 2, 8, passed=False, name="part-2-failed")
        records.part("pc", 2, 10, before=shows, after=shows, name="outside")

    @case(f"a run with pytest-xdist 3.8.0 that was cut off, and once more as {what}", 0,
          dealt=("run it again with pytest-xdist 3.8.0",))
    def _(records):
        records.run("pc", "outside", 12, _cut_with_lowest(records), [ONE], pip=LOWEST, before=shows, after=shows)

    @case(f"a run that did not start its check, and its command line once more as {what}", 0,
          dealt=() if "commit" in shows else ("it did not start its check: run it again",))
    def _(records):
        _whole(records)
        records.part("pc", 2, 10, name="part-2-not-started", started=False)
        records.part("pc", 2, 11, before=shows, after=shows, name="outside")

    @case(f"{what} that did not start its check", 0,
          dealt=("it did not start its check: run it again",) if "commit" in shows else ())
    def _(records):
        _whole(records)
        records.part("pc", 2, 10, before=shows, started=False, name="outside")

    @case(f"{what} with another pip list, before every other run", 0,
          report=("its Python or pip list is neither that of the measure",) if "commit" in shows else ())
    def _(records):
        _whole(records)
        records.part("pc", 2, -1, before=shows, after=shows, pip=OTHER, name="outside")

    @case(f"{what} with a line STALE and a name that the list lacks", 0)
    def _(records):
        _whole(records)
        records.run("pc", "outside", 10, ["--part", "1/1", ONE], [ONE, "no entry"], lines={ONE: Line("STALE")},
                    before=shows, after=shows)

    @case(f"{what} in which the script of the part failed", 0,
          report=("tests/mutation_part.py failed after the line of its control",) if "commit" in shows else ())
    def _(records):
        _whole(records)
        records.part("pc", 2, 10, before=shows, after=shows, name="outside")
        records.replace(EXIT, "exit code: 0", FAILURE)

    @case(f"{what} that leaves a process of a check", 0,
          **{"report" if "commit" in shows else "dealt": ("a process of a check",)})
    def _(records):
        _whole(records)
        records.part("pc", 2, 10, before=shows, after=shows | SHOWN["a process of a check"][0], name="outside")


for _what, _shows in OUTSIDE.items():
    _outside(_what, _shows)


# A machine that went down can leave zeros in a record, in the place of what it had not written yet.

for _what, _begin in (
    ("zeros in a piece of the command: line", b" command: python "),
    ("zeros from inside the state before to inside the command: line", part.PROCESSES.encode()),
):
    @case(f"{_what} of a run with a survivor", 2, unreadable=("a line with a control character, which the script does not write",))
    def _(records, begin=_begin):
        records.part("pc", 1, 0, lines={ONE: Line("SURVIVED")})
        file = Path(records.paths[-1])
        data = file.read_bytes()
        last = data.rindex(b" --part 1/4\n")
        first = data.rindex(begin, 0, last) + len(begin)
        file.write_bytes(data[:first] + bytes(last - first) + data[last:])


@case("zeros behind the last line of a part whose machine went down, which the --state form marks as cut", 0)
def _(records):
    records.part("pc", 1, 0, cut=True)
    with open(records.paths[-1], "ab") as file:
        file.write(bytes(700) + part.CUT.encode() + b"\n")
    records.state("pc", "part-1", 0.5)
    records.part("pc", 2, 1, control=SECONDS["pc"][0] + 1)
    records.part("board-1", 3, 0)
    records.part("board-1", 4, 5)


# Any other line than those that the script of the part writes, and a first line that is none of its command line, make
# a file no record.

for _what, _why, _change in (
    ("a line that is not UTF-8", "a line that is not UTF-8",
     lambda records: records.add(COMMAND, f"{part.MARK}\udcff")),
    ("a line that continues none", "a line that continues none",
     lambda records: records.replace(SPLIT, "1/4", "1/4\n    more")),
    ("a line in a month 13", "no line of tests/mutation_part.py",
     lambda records: records.replace(SPLIT, "2026-01", "2026-13")),
    ("a line in no form of the script", "no line of tests/mutation_part.py in a form that it writes",
     lambda records: records.add(COMMAND, "something else")),
    ("a late signal and the exit code of another one", "no line of tests/mutation_part.py in a form that it writes",
     lambda records: records.add(
         EXIT, "signal 15 came after the end of the check: tests/mutation_part.py exits with 130")),
    ("a command line that names no record", "a command line that is none of tests/mutation_part.py",
     lambda records: records.replace(HEADER, f" {records.paths[-1]} -- --part 1/{PARTS}", "")),
    ("the command line of another script", "a command line that is none of tests/mutation_part.py",
     lambda records: records.replace(HEADER, "python tests/mutation_part.py", "python tests/other.py")),
    ("an older form in its first line", "a record of an older tests/mutation_part.py",
     lambda records: records.replace(HEADER, f"form {part.FORM}", f"form {part.FORM - 1}")),
    ("a later form in its first line", "a record of another form of tests/mutation_part.py",
     lambda records: records.replace(HEADER, f"form {part.FORM}", f"form {part.FORM + 1}")),
):
    @case(f"a record with {_what}", 2, unreadable=(_why,))
    def _(records, change=_change):
        _whole(records)
        change(records)


# A file that holds no run is left out, and the script says so.

for _what, _text, _says in (
    ("an empty file", "", "is empty: it holds no run"),
    ("a file that ends inside its first line", f"2026-01-01T00:00:00Z {part.HEADER}a part: pyth",
     "holds only lines that were cut: it holds no run"),
    ("an output of the script itself", f"checkout: {'0' * 40}, the commit of the check; its list has 9 entries\n",
     "is an output of this script: it is left out"),
):
    @case(f"{_what} among the records", 0, besides=(_says,))
    def _(records, text=_text):
        _whole(records)
        records.part("pc", 2, 10, name="part-2-again")
        Path(records.paths[-1]).write_text(text, encoding="utf-8")


# A run that started its check may stand once among the records, also where one of the two is a copy of its beginning.

for _what, _change in (
    ("a copy of it", lambda records: None),
    ("a copy up to one of its lines", lambda records: records.change(lambda lines: lines[:LINE])),
    ("a copy that ends inside a line", lambda records: records.cut("tests failed: ")),
    ("a copy that was made before the check started", lambda records: records.change(lambda lines: lines[:COMMAND])),
):
    @case(f"a record and {_what}", 2, unreadable=("are the same run: it stands twice among the records",))
    def _(records, change=_change):
        _whole(records)
        records.copy()
        change(records)


# What the run of an entry was like keeps its line from counting: a mark, but not that of a survivor for the load, a stray file
# and a cut before the script has measured it.


def _twice(records: Records, first: Line, second: Line = Line()) -> None:
    """A check in which the first entry runs again by name."""
    _whole(records, lines={ONE: first})
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: second})


@case("a survivor beside other work, and once more alone", 1)
def _(records):
    _twice(records, Line("SURVIVED", marked=True), Line("SURVIVED"))


@case("a survivor while a stray file lay there, and once more alone", 1, again=("is SURVIVED: with 3.9.0 and 3.8.0",))
def _(records):
    _twice(records, Line("SURVIVED", file="/tmp/tox.ini"), Line("SURVIVED"))


@case("a survivor, and once more, cut off right behind it while a stray file lay there", 1, dealt=("a sample of ",),
      again=("is SURVIVED: with 3.9.0 and 3.8.0",))
def _(records):
    _twice(records, Line("SURVIVED"), Line("SURVIVED", file="/tmp/tox.ini", last=True))
    records.state("pc", "by-name-1", 11)


@case("an entry without a test result beside other work, and once more alone", 1, again=("is BROKEN: with 3.9.0 and 3.8.0",))
def _(records):
    _twice(records, Line("BROKEN", marked=True), Line("BROKEN"))


@case("a killed entry whose run was cut off before it was measured", 1, again=('does not count: no "this run" line',))
def _(records):
    _twice(records, Line(marked=True), Line(last=True))
    records.state("pc", "by-name-1", 11)


@case("a survivor whose run was cut off right behind its line, and once more killed", 1,
      reported=("its lines that count differ: ",))
def _(records):
    _whole(records)
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line("SURVIVED", last=True)})
    records.state("pc", "by-name-1", 11)
    records.run("pc", "by-name-2", 12, ["--part", "1/1", ONE], [ONE])


@case("a survivor, and once more behind a control that reports a test less", 1,
      dealt=(f"its control reports {TESTS - 1} tests",), again=("is SURVIVED: with 3.9.0 and 3.8.0",))
def _(records):  # only a line that counts ends that it runs again
    _whole(records, lines={ONE: Line("SURVIVED")})
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], tests=TESTS - 1)


@case("a killed entry whose run a signal ended before the check listed its failing tests", 1,
      again=("lists no failing test",))
def _(records):
    _whole(records)
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE])
    records.change(lambda lines: lines[:TEST] + lines[OF_LINE:])
    records.replace(EXIT, "exit code: 0", "cut off by signal 15")


@case("an entry killed beside other work in a part, and before that, but in a run that started later, alone", 1,
      again=("does not count: its run is marked",))
def _(records):  # the times of the lines say which is the later one
    records.part("pc", 1, 0)
    records.part("pc", 2, 1)
    records.part("board-1", 3, 0)
    records.part("board-1", 4, 5, lines={ENTRIES[-1]: Line(marked=True, seconds=7200)})
    records.run("pc", "by-name-1", 6, ["--part", "1/1", ENTRIES[-1]], [ENTRIES[-1]])


# A line STALE, and a name that the list lacks, tell of the code: they count from any run of the commit of the check, or
# without a state before.


@case("an entry that is STALE", 1, report=(f"STALE {ONE!r}: the list does not fit the code",),
      reported=("a line STALE: ",))
def _(records):
    _whole(records, lines={ONE: Line("STALE")})


@case("the same with pytest-xdist 3.8.0 alone", 1, report=(f"STALE {ONE!r}: the list does not fit the code",),
      reported=("a line STALE: ",))
def _(records):
    _whole(records)
    records.run("pc", "lowest", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line("STALE")}, pip=LOWEST)


@case("the same in a run without a state before alone", 1,
      report=("no state before: no line of it counts", f"STALE {ONE!r}: "), reported=("a line STALE: ",))
def _(records):
    _whole(records)
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line("STALE")})
    records.change(lambda lines: [lines[HEADER], *lines[COMMAND:]])


@case("a line with a name that the list lacks", 1, besides=("does not count: a name that the list lacks",))
def _(records):
    _whole(records)
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE, "no entry"])


# A line is one of the check, or of an entry, only in the form and at the place in which the check prints it: all else
# is output.


@case("the line of an entry in front of that of the control", 1, again=("holds it and has no line of it",))
def _(records):
    _whole(records)
    records.change(lambda lines: lines[:CONTROL] + lines[LINE:OF_LINE + 1] + lines[CONTROL:LINE] + lines[OF_LINE + 1:])


@case("the line of an entry with more behind its ending", 1, again=("holds it and has no line of it",))
def _(records):
    _whole(records)
    records.replace(LINE, "tests failed: 1", "tests failed: 1 and more")


@case('a second "this run" line behind the line of an entry, which is marked', 0)
def _(records):  # as behind output that begins like the line of an entry
    _whole(records)
    records.change(
        lambda lines: lines[:OF_LINE + 1] + [f"{lines[OF_LINE]}; DOES NOT COUNT: {LOAD}"] + lines[OF_LINE + 1:])


@case("a part without its first line, and output behind the control that reads like that of another part", 0)
def _(records):
    _whole(records)
    records.change(
        lambda lines: lines[:SPLIT] + [lines[CONTROL], lines[SPLIT].replace("part 1/", "part 2/")] + lines[OF_CONTROL:])


# A run of more than twice the shortest control of its machine: a tenth of the tests are 20, and twice the control of pc
# are 20 seconds.


@case("a run of more than twice the control, a tenth of the tests failing", 1, again=("/pc/part-1.txt #1 (",))
def _(records):
    _whole(records, lines={ONE: Line(failed=20, seconds=21)})


@case("a run of more than twice the control of another part, and not of that of its own", 1, again=(ONE,))
def _(records):
    records.part("pc", 1, 0, control=SECONDS["pc"][0] + 1, lines={ONE: Line(seconds=21)})
    records.part("pc", 2, 1)
    records.part("board-1", 3, 0)
    records.part("board-1", 4, 5)


@case("a run of more than twice the control of a run by name", 1, again=(ONE,))
def _(records):
    records.part("pc", 1, 0, control=SECONDS["pc"][0] + 1, lines={ONE: Line(seconds=21)})
    records.part("pc", 2, 1, control=SECONDS["pc"][0] + 1)
    records.part("board-1", 3, 0)
    records.part("board-1", 4, 5)
    records.run("pc", "by-name-1", 10, ["--part", "1/1", TWO], [TWO])


@case("a run of more than twice the control of a run that has no state after", 1, dealt=("no state after",), again=(ONE,))
def _(records):  # its control has shown how fast the machine is, though no line of it counts
    records.part("pc", 1, 0, control=SECONDS["pc"][0] + 1, lines={ONE: Line(seconds=21)})
    records.part("pc", 2, 1, control=SECONDS["pc"][0] + 1)
    records.part("board-1", 3, 0)
    records.part("board-1", 4, 5)
    records.part("pc", 2, 10, cut=True, name="part-2-cut")


@case("a run of twice the control", 0)
def _(records):
    _whole(records, lines={ONE: Line(seconds=20)})


@case("a long run with more than a tenth of the tests failing", 0)
def _(records):
    _whole(records, lines={ONE: Line(failed=21, seconds=90)})


@case('a long run with a line "not again"', 0)
def _(records):
    _whole(records, lines={ONE: Line(seconds=90, not_again=True)})


@case('the same with --workers', 0)
def _(records):
    _whole(records, "--workers", "8", lines={ONE: Line(seconds=90, not_again=True)})


@case('a long run with a line "not again" of another entry', 1, again=(ONE,))
def _(records):
    _whole(records, lines={ONE: Line(seconds=90), TWO: Line(seconds=90, not_again=True)})


@case('a long run, and output in front of the control that reads like the line "not again" of its entry', 1,
      again=(ONE,))
def _(records):
    _whole(records, lines={ONE: Line(seconds=90)})
    records.add(SPLIT, f"{part.MARK}not again: {ONE}: failed with -n 4 and in no second look: tests/test_a.py::test_b")


@case("a long run under which no test failed", 1, again=("counts, and is sent back once",), reported=())
def _(records):
    _whole(records, lines={ONE: Line("SURVIVED", seconds=30)})


@case("runs beside a control that failed early", 0)
def _(records):
    _whole(records)
    records.part("pc", 2, 0.9, passed=False, control=4, name="part-2-failed")


@case("runs beside a short control that reports a test less", 0)
def _(records):
    _whole(records)
    records.part("pc", 2, 0.9, tests=TESTS - 1, control=4, name="part-2-fewer")


@case("runs beside a short control with pytest-xdist 3.8.0", 0)
def _(records):
    _whole(records)
    records.run("pc", "lowest", 0.9, ["--part", "1/1", ONE], [ONE], control=4, pip=LOWEST)


@case("runs beside a short control with another pip list", 0, report=("its Python or pip list is neither that of the measure",))
def _(records):
    _whole(records)
    records.part("pc", 2, 10, control=4, pip=OTHER, name="part-2-other")


@case("a long run after one that counts and is not long", 1, again=("/pc/by-name-1.txt #1 (",))
def _(records):
    _whole(records)
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line(seconds=30)})


@case("a long run, one that is not, and another long one", 0)
def _(records):  # an entry is sent back once
    _whole(records, lines={ONE: Line(seconds=30)})
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE])
    records.run("pc", "by-name-2", 11, ["--part", "1/1", ONE], [ONE], lines={ONE: Line(seconds=30)})


@case("a long run, and a second one as long, with the same verdict", 0)
def _(records):
    _whole(records, lines={ONE: Line(seconds=30)})
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line(seconds=30)})


@case("a long run, and a second one as long, with another verdict", 1, again=("is SURVIVED",), reported=(ONE,))
def _(records):
    _whole(records, lines={ONE: Line(seconds=30)})
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line("SURVIVED", seconds=30)})


@case("a long run, and a second one that does not count", 1, again=("counts, and is sent back once",))
def _(records):
    _whole(records, lines={ONE: Line(seconds=30)})
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line(marked=True)})


@case("a line that does not count, and a second run that is long", 1, again=(ONE,))
def _(records):
    _whole(records, lines={ONE: Line(marked=True)})
    records.run("pc", "by-name-1", 10, ["--part", "1/1", ONE], [ONE], lines={ONE: Line(seconds=30)})


@case("a long run on one machine, and a second one on another", 0)
def _(records):
    _whole(records, lines={ONE: Line(seconds=30)})
    records.run("board-1", "by-name-1", 10, ["--part", "1/1", ONE], [ONE])


class Trouble(Exception):
    """The trial cannot be made."""


def _git(directory: Path, *arguments: str) -> str:
    environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    done = subprocess.run(["git", *arguments], cwd=directory, env=environment, capture_output=True, text=True)
    if done.returncode:
        raise Trouble(f"git {shlex.join(arguments)}: exit code {done.returncode}: {done.stderr.strip()}")
    return done.stdout


def _older(commit: str, directory: Path) -> Path:
    """A clone of this one whose last commit puts the script of the records of ``commit`` in place of that of this one."""
    clone = directory / "older"
    _git(directory, "clone", "--quiet", str(REPO), str(clone))
    for name in ("tests/mutation_records.py", "tests/mutation_part.py"):
        (clone / name).write_text(_git(REPO, "show", f"{commit}:{name}"), encoding="utf-8")
    _git(clone, "-c", "user.name=trial", "-c", "user.email=trial@example.invalid", "commit", "--quiet", "--allow-empty",
         "--all", "--message", "The script of the records of an earlier commit")
    return clone


def _read(clone: Path, directory: Path, name: str, number: int) -> Says | str:
    """What the script in ``clone`` says of the records of a case, or its output when that is not what is read here."""
    records = Records(directory / f"records-{clone.name}" / str(number), _git(clone, "rev-parse", "HEAD").strip())
    CASES[name][0](records)
    done = subprocess.run(
        [sys.executable, "-B", "tests/mutation_records.py", "--tests", str(TESTS), *records.paths],
        cwd=clone, capture_output=True, text=True,
    )
    return _said(done.returncode, done.stdout + done.stderr, CASES[name][1].besides)


def _said(code: int, output: str, besides: tuple[str, ...]) -> Says | str:
    """What the script says in its output, with those of the pieces that stand in it."""
    besides = tuple(piece for piece in besides if piece in output)
    if code == 2:
        return Says(2, unreadable=(output.strip(),), besides=besides)
    found: dict[str, list[str]] = {}
    into: list[str] | None = None
    for line in output.splitlines():
        if line in ("  with a report to the user:", "  without one:") or line.startswith("TO RUN AGAIN BY NAME"):
            into = found[line[:10]] = []
        elif into is not None and line.startswith("    "):
            into.append(line.strip())
        else:
            into = None
    if code not in (0, 1) or len(found) != 3:
        return f"exit code {code}: {output.strip()[-600:]}"
    report, dealt, again = ([text for text in texts if text != "none"] for texts in found.values())
    reported = re.findall(r"^  REPORTED, no verdict.*", output, re.MULTILINE)
    apart = re.findall(r"^    (.*; would not count: .*)", output, re.MULTILINE)
    return Says(code, tuple(report), tuple(dealt), tuple(again), tuple(reported), tuple(apart), besides=besides)


def _fits(found: Says | str, asked: Says) -> bool:
    return isinstance(found, Says) and found.code == asked.code and all(
        len(texts) == len(pieces) and all(piece in text for piece, text in zip(pieces, texts))
        for texts, pieces in zip(found[1:], asked[1:])
    )


def _told(found: Says | str) -> str:
    if isinstance(found, str):
        return found
    said = [f"exit code {found.code}"]
    kinds = ("to be dealt with, with a report", "to be dealt with", "to run again", "reported",
             "listed apart, and would not count", "no record", "besides")
    for what, texts in zip(kinds, found[1:]):
        if texts:
            said.append(f"{what}: {len(texts)}: {texts[0][:300]}")
    return "\n      ".join(said)


def main(argv: list[str]) -> int:
    if len(argv) > 2:
        print(__doc__.split("\n\n")[1])
        return 2
    wrong = 0
    with tempfile.TemporaryDirectory(prefix="records-trials-") as temporary:
        directory = Path(temporary)
        try:
            clones = [REPO, *(_older(commit, directory) for commit in argv[1:])]
            if status := _git(REPO, "status", "--porcelain", "--untracked-files=all"):
                raise Trouble(f"the tree is not clean:\n{status}")
            with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
                readings = [
                    [pool.submit(_read, clone, directory, name, number) for clone in clones]
                    for number, name in enumerate(CASES, 1)
                ]
                for (name, (_, asked)), reading in zip(CASES.items(), readings):
                    found, *older = (future.result() for future in reading)
                    fits = _fits(found, asked)
                    wrong += not fits
                    print(f"{'ok ' if fits else 'NOT'} {name}")
                    if not fits:
                        print(f"      asked: {_told(asked)}\n      found: {_told(found)}")
                    for other in older:
                        if not _fits(other, asked):
                            print(f"    {argv[1]}: {_told(other)}")
        except Trouble as trouble:
            print(trouble)
            return 2
    print(f"{len(CASES)} cases, {wrong} read otherwise than they have to")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
