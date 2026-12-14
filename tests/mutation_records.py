#!/usr/bin/env python3
"""Read the records of a full mutation check: which lines count, what is to be dealt with, and the verdicts.

Usage
    python -B tests/mutation_records.py --tests N RECORD ...

The records are those that tests/mutation_part.py writes.  N is the number of
tests of the suite at the commit of the checkout that this script is in, whose
list it reads (tests/mutation_check.py): that commit is the commit of the
check.  The script starts no run and changes nothing.  Section 6 of
docs/design/pytest-waves-architecture-plan.md gives the rules that it applies
and when it is run: after each part, on the records so far, before the next
part starts, and at the end on all of them.

A record can hold several runs of tests/mutation_part.py, which appends.  For
each run, in the order in which they started, the script says what it is (a
part K/N of the whole list, a run of the whole list, a run by name, which is a
run with words whatever --part it has, a state alone, a start that was
refused, or a start with --start-anyway); the commit, the Python and
``pip list`` of its states, and whether its state after agrees with its state
before; what a state shows that must not be; the first line of the check and
the line of the control with its number; how the run ended; and for each line
of an entry whether it counts, with the reason when it does not.

The part that started first is the measure of the versions: a run with the
same version of Python and the same ``pip list`` has the versions of the
check; a run whose ``pip list`` differs from it in pytest-xdist 3.8.0 only is a
run with 3.8.0, whose lines are listed apart and do not count for a verdict;
and no line of any other run counts.  Runs of another commit than the
checkout's are listed apart as well and get no verdict: their lines hold only
by the rule of plan section 6 for a later commit, which
tests/mutation_list.py and a look at the tests judge.

Then it names what is to be dealt with before the next part starts, with or
without a report to the user, and the entries that are to run again by name,
each with its rule; and over all records: whether the runs without words
together hold every entry of the list, which of them hold the same entries,
whether every name of the list has a line that counts and no line has a name
that the list lacks, the verdict of each entry, the entries that are reported
to the user without a verdict, and for each part what architecture section 7
records of it.

The exit code speaks of the verdicts: 0 when the runs without words hold
every entry of the list, every entry has the verdict "killed" from runs of the
checkout's commit, no entry is to run again by name, and no line of such a run
has a name that the list lacks; 1 when not, so also between two parts, where
the output is what is read; 2 when the script cannot do its work, as with a
file that is no record.  What is to be dealt with does not change it by
itself.

Start it with ``python -B`` in the clone of the check, with the Python of the
check's environment, between two parts and never beside one.
"""
from __future__ import annotations

import importlib.util
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = Path(__file__).resolve().with_name("mutation_check.py")

#: The tests that a file of the eight names above the temporary directory makes fail or skip (plan section 6): an
#: entry whose line lists only some of them, and at most five failing tests, runs again by name.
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

VERDICTS = ("ok", "FAILED", "killed", "SURVIVED", "STALE", "BROKEN")
TIME = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (.*)")
HEADER = "tests/mutation_part.py, "
#: How the check ends the line of an entry (tests/mutation_check.py).
DETAIL = re.compile(
    r"(.*?): (tests failed: (\d+)|all tests passed|the text stands \d+ times in \S+"
    r"|pytest ended with exit code -?\d+ and no test result)"
)
#: The keys of a state, in the order in which tests/mutation_part.py writes them.
KEYS = (
    "commit: ",
    "git status --porcelain --untracked-files=all: ",
    "python: ",
    "python -m pip list:",
    "variables taken out of the environment: ",
    "variables of the list that are set in the environment of this command: ",
    "niceness: ",
    "started with --start-anyway: ",
    "temporary directory: ",
    "files that pytest would read as its configuration, there and above: ",
    "df -h ",
    "out-of-memory kills (oom_kill in /proc/vmstat): ",
    "directories of a check in the temporary directory: ",
    "processes of a check, of its runs or of tests/mutation_part.py: ",
)

NOT_CHECKED = (
    "whether a test that failed under an entry, or what it uses from tests/conftest.py or from its own module, "
    "changed since a line of an earlier commit (the third condition of plan section 6 for a later commit): judged by "
    "hand",
    "what the limits of a run do not catch: a condition shorter than the 15 seconds between two samples, and load on "
    "other cores (plan section 6)",
    "that the commit of the check is the reviewed one, and that the versions of the part that started first are "
    "those of CI's latest job",
    'that "worker ends with the configuration error itself" and "worker writes the configuration error into the '
    'channel and ends with it as well" have their lines with pytest-xdist 3.8.0 (plan section 6)',
    "that an entry that survived has its line with pytest-xdist 3.8.0 (plan section 6)",
)


class NotARecord(Exception):
    """A file that the script cannot read as a record."""


@dataclass
class Item:
    """A line of a record with its time, and the lines that continue it."""

    record: int
    position: int
    time: str
    text: str
    more: list[str] = field(default_factory=list)

    @property
    def order(self) -> tuple[str, int, int]:
        return self.time, self.record, self.position


@dataclass
class State:
    label: str
    time: str
    fields: dict[str, list[str]]

    def value(self, key: str) -> str:
        return self.fields.get(key, [""])[0]

    @property
    def commit(self) -> str:
        return self.value("commit: ")

    @property
    def clean(self) -> bool:
        return self.value("git status --porcelain --untracked-files=all: ") == "empty"

    @property
    def python(self) -> str:
        return self.value("python: ")

    @property
    def version(self) -> str:
        return self.python.rsplit(" ", 1)[-1]

    @property
    def pip(self) -> tuple[str, ...]:
        return tuple(line for line in self.fields.get("python -m pip list:", [""])[1:] if line.strip())

    @property
    def anyway(self) -> bool:
        return self.value("started with --start-anyway: ").startswith("yes")

    def listed(self, key: str) -> list[str]:
        """The files or directories of a key, or the processes, which follow on lines of their own."""
        lines = self.fields.get(key, ["none"])
        if key.startswith("processes"):
            return [line for line in lines[1:] if line.strip()]
        return [] if lines[0] in ("", "none") else lines[0].split(", ")

    @property
    def files(self) -> list[str]:
        return self.listed("files that pytest would read as its configuration, there and above: ")

    @property
    def directories(self) -> list[str]:
        return self.listed("directories of a check in the temporary directory: ")

    @property
    def processes(self) -> list[str]:
        return self.listed("processes of a check, of its runs or of tests/mutation_part.py: ")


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
    this_run: str | None = None
    reasons: list[str] = field(default_factory=list)
    why: list[str] = field(default_factory=list)
    sent_back: bool = False
    #: The files of the eight names that the samples of its run show, for a line without its "this run" line.
    sampled: list[str] = field(default_factory=list)

    @property
    def counts(self) -> bool:
        return not self.why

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
    kind: str = "a part"
    before: State | None = None
    after: State | None = None
    after_from_state_alone: bool = False
    refused: str | None = None
    #: A state alone whose state is the state after of the run before it.
    taken: bool = False
    arguments: list[str] | None = None
    part: tuple[int, int] | None = None
    words: list[str] = field(default_factory=list)
    first: str | None = None
    first_numbers: tuple[int, int, int] | None = None
    control: Item | None = None
    control_number: int | None = None
    lines: list[Line] = field(default_factory=list)
    #: The samples of the run: their items and the files of the eight names that each shows.
    samples: list[tuple[Item, list[str]]] = field(default_factory=list)
    exit_code: int | None = None
    cut_off: int | None = None
    end: str = ""
    versions: str = ""
    voids: list[str] = field(default_factory=list)
    held: list[int] = field(default_factory=list)

    @property
    def start(self) -> str:
        return self.header.time

    @property
    def started(self) -> bool:
        """Whether the check was started."""
        return self.kind == "a part" and self.refused is None and self.arguments is not None

    @property
    def by_name(self) -> bool:
        return bool(self.words)

    @property
    def anyway(self) -> bool:
        return self.before is not None and self.before.anyway

    @property
    def control_ok(self) -> bool:
        return self.control is not None and self.control.text.startswith("ok ")

    def describe(self) -> str:
        if self.kind != "a part":
            return "a state alone"
        if self.refused is not None:
            return "a start that was refused"
        if self.arguments is None:
            return "a part that did not start its check"
        if self.part == (0, 0):
            return "a run whose --part the check refuses"
        what = (
            "a run by name" + (f" with --part {self.part[0]}/{self.part[1]}" if self.part else "")
            if self.words
            else f"part {self.part[0]}/{self.part[1]} of the whole list"
            if self.part
            else "a run of the whole list"
        )
        return what + (", started with --start-anyway" if self.anyway else "")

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
        entries = _list()
        head = _head()
        runs = [run for number, path in enumerate(paths) for run in _runs(path, number)]
        seen: dict[tuple[str, str], Run] = {}
        for run in runs:
            key = (run.header.time, run.header.text)
            if key in seen:
                raise NotARecord(f"{run.name} and {seen[key].name} are the same run: a record is given twice")
            seen[key] = run
    except NotARecord as error:
        print(f"cannot read: {error}")
        return 2
    try:
        return _report(entries, head, tests, paths, sorted(runs, key=lambda run: run.header.order))
    except Exception:  # the records are not what the script reads: it cannot do its work
        import traceback

        traceback.print_exc()
        print("cannot read the records: the error above")
        return 2


def _arguments(arguments: list[str]) -> tuple[int, list[Path]]:
    if len(arguments) < 3 or arguments[0] != "--tests" or not arguments[1].isdigit():
        raise ValueError("give --tests N and one record or more")
    return int(arguments[1]), [Path(argument) for argument in arguments[2:]]


def _list() -> list[str]:
    spec = importlib.util.spec_from_file_location("mutation_check_of_the_checkout", CHECK)
    if spec is None or spec.loader is None:
        raise NotARecord(f"{CHECK}: cannot be read")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as error:
        raise NotARecord(f"{CHECK}: {error!r}") from error
    return [entry.name for entry in module.MUTATIONS]


def _head() -> str:
    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True)
    if done.returncode != 0:
        raise NotARecord(f"the commit of the checkout: {done.stderr.strip()}")
    return done.stdout.strip()


def _items(path: Path, number: int) -> list[Item]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise NotARecord(f"{path}: {error}") from error
    items: list[Item] = []
    # Only "\n" ends a line: a line of pytest's output may hold a form feed or another character that splitlines
    # takes for the end of a line.
    for position, raw in enumerate(text.removesuffix("\n").split("\n")):
        found = TIME.fullmatch(raw)
        if found:
            items.append(Item(number, position, found[1], found[2]))
        elif raw.startswith("    ") and items:
            items[-1].more.append(raw[4:])
        else:
            raise NotARecord(f"{path}, line {position + 1}: neither a line with its time nor one that continues it")
    if not items or not items[0].text.startswith(HEADER):
        raise NotARecord(f"{path}: it does not begin with the command line of tests/mutation_part.py")
    return items


def _state(item: Item) -> State:
    fields: dict[str, list[str]] = {}
    key = None
    for line in item.more:
        found = next((name for name in KEYS if line.startswith(name)), None)
        if found is not None:
            key = found
            fields[key] = [line[len(key) :]]
        elif key is not None:
            fields[key].append(line)
    state = State(item.text[len("state ") :], item.time, fields)
    if not state.commit or not state.python or "python -m pip list:" not in fields:
        raise NotARecord(f"a state of {item.time} without its commit, its Python or its pip list")
    return state


def _runs(path: Path, number: int) -> list[Run]:
    items = _items(path, number)
    groups: list[list[Item]] = []
    for item in items:
        if item.text.startswith(HEADER):
            groups.append([])
        groups[-1].append(item)
    runs = [_run(path, index + 1, group) for index, group in enumerate(groups)]
    # A run without its state after gets it from the --state form, which appends a state alone right after it.
    for run, following in zip(runs, runs[1:]):
        if run.started and run.after is None and following.kind == "a state alone" and following.before is not None:
            run.after = following.before
            run.after_from_state_alone = True
            following.taken = True
    return runs


def _run(path: Path, number: int, items: list[Item]) -> Run:
    header = items[0]
    run = Run(path, number, header, end=items[-1].time)
    if header.text.startswith(HEADER + "a state alone"):
        run.kind = "a state alone"
    elif not header.text.startswith(HEADER + "a part"):
        raise NotARecord(f"{path}, {header.time}: not a command line of tests/mutation_part.py")
    states = [item for item in items[1:] if item.text.startswith("state ") and item.more]
    if states:
        run.before = _state(states[0])
    if run.kind != "a part":
        return run
    if len(states) > 1:
        run.after = _state(states[-1])
    current: Line | None = None
    for item in items[1:]:
        text = item.text
        if text.startswith("start refused"):
            run.refused = text
        elif text.startswith("command: ") and run.arguments is None:
            command = shlex.split(text[len("command: ") :])
            at = next((index for index, part in enumerate(command) if part.endswith("mutation_check.py")), None)
            if at is None:
                raise NotARecord(f"{path}, {item.time}: a command without tests/mutation_check.py")
            run.arguments = command[at + 1 :]
            run.part, run.words = _check_arguments(run.arguments)
        elif text.startswith("cut off by signal "):
            run.cut_off = int(text.split()[-1])
        elif text.startswith("exit code: "):
            run.exit_code = int(text.split()[-1])
        elif text.startswith("sample: "):
            files = text.rsplit("configuration files: ", 1)[-1]
            run.samples.append((item, [] if files == "none" else files.split(", ")))
        elif text.startswith("this run: "):
            if current is not None and current.this_run is None:
                current.this_run = text
                if "; DOES NOT COUNT: " in text:
                    current.reasons = text.split("; DOES NOT COUNT: ", 1)[1].split("; ")
        elif text.startswith(" " * 12) and current is not None and current.this_run is None:
            if text.strip() == "...":
                current.more = True
            else:
                current.listed.append(text.strip())
        elif run.arguments is not None and not text.startswith(("sample: ", "state ", "started with ")):
            if run.first is None:
                run.first = text
                found = re.fullmatch(r"part \d+/\d+: entries (\d+) to (\d+) of the (\d+) selected", text)
                if found:
                    run.first_numbers = (int(found[1]), int(found[2]), int(found[3]))
            verdict = text[:9].rstrip()
            if verdict in VERDICTS and text[9:10] == " " and text[10:11] != " ":
                rest = text[10:]
                if verdict in ("ok", "FAILED") and rest.startswith("control (no change): "):
                    run.control = item
                    found = re.fullmatch(r"control \(no change\): (\d+) tests passed", rest)
                    run.control_number = int(found[1]) if found else None
                    current = None
                    continue
                found = DETAIL.fullmatch(rest)
                if found and run.control is not None:
                    failed = int(found[3]) if found[3] else None
                    current = Line(run, item, verdict, found[1], False, failed)
                    run.lines.append(current)
    # The samples of a line's run: from the sample at the line before (or at the start) to the sample at the line,
    # which comes right after it.
    marks = [run.control, *(line.item for line in run.lines)] if run.control is not None else []
    for index, line in enumerate(run.lines):
        before, at = marks[index].order, line.item.order
        following = marks[index + 2].order if index + 2 < len(marks) else None
        inside = [files for item, files in run.samples if before < item.order < at]
        last = next(
            (files for item, files in run.samples if item.order > at and (following is None or item.order < following)),
            [],
        )
        line.sampled = sorted({file for files in [*inside, last] for file in files})
    return run


def _check_arguments(arguments: list[str]) -> tuple[tuple[int, int] | None, list[str]]:
    """``--part K/N`` and the words, as tests/mutation_check.py reads them; (0, 0) for a part that it refuses."""
    part, words = None, []
    rest = iter(arguments)
    for argument in rest:
        if argument != "--part":
            words.append(argument)
            continue
        found = re.fullmatch(r"(\d+)/(\d+)", next(rest, ""))
        part = (int(found[1]), int(found[2])) if found and 1 <= int(found[1]) <= int(found[2]) else (0, 0)
    return part, words


def _held(run: Run, entries: list[str]) -> list[int]:
    """The numbers of the entries that the check selects for the run: none for a part that it refuses."""
    if run.part == (0, 0):
        return []
    selected = [number for number, name in enumerate(entries, 1) if not run.words or any(word in name for word in run.words)]
    if run.part is not None:
        start, end = _bounds(len(selected), *run.part)
        selected = selected[start:end]
    return selected


def _bounds(count: int, part: int, parts: int) -> tuple[int, int]:
    return (part - 1) * count // parts, part * count // parts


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
    return next((line.split()[1] for line in pip if line.split()[:1] == ["pytest-xdist"]), None)


def _versions(run: Run, measure: Run | None) -> str:
    """The versions of the check, 3.8.0 (a run with the lowest pytest-xdist), or other versions."""
    if measure is None or run.before is None or measure.before is None:
        return "the versions of the check"
    mine, theirs = run.before, measure.before
    if mine.version == theirs.version and mine.pip == theirs.pip:
        return "the versions of the check"
    rest = [line for line in mine.pip if line.split()[:1] != ["pytest-xdist"]]
    other = [line for line in theirs.pip if line.split()[:1] != ["pytest-xdist"]]
    if mine.version == theirs.version and rest == other and _xdist(mine.pip) == "3.8.0":
        return "pytest-xdist 3.8.0"
    return "other versions"


def _report(entries: list[str], head: str, tests: int, paths: list[Path], runs: list[Run]) -> int:
    known = set(entries)
    by_length = sorted(entries, key=len, reverse=True)
    out: list[str] = []
    say = out.append
    say(f"checkout: {head}, the commit of the check; its list has {len(entries)} entries; the suite has {tests} tests")
    say("records: " + ", ".join(str(path) for path in paths))

    started = [run for run in runs if run.started]
    parts = [run for run in started if run.part is not None and not run.words]
    measure = parts[0] if parts else (started[0] if started else None)
    if measure is None:
        say("no run of these records started the check")
    else:
        what = "the part that started first" if parts else "no part: the run that started first"
        say(
            f"the measure of the versions, {what}: {measure.name}, Python {measure.before.version if measure.before else '?'}"
            f", pytest-xdist {_xdist(measure.before.pip) if measure.before else '?'}"
        )

    report: list[str] = []
    dealt: list[str] = []

    # What each run is, and which of its lines can count at all.
    for run in runs:
        for line in run.lines:
            name = next((name for name in by_length if line.item.text[10:].startswith(name + ": ")), None)
            line.name, line.known = (name, True) if name is not None else (line.name, False)
        if run.started:
            run.versions = _versions(run, measure)
            if run.before is not None and run.before.commit == head:
                run.held = _held(run, entries)
        _voids(run, head, tests)

    # The rule of the five tests, by time, over the lines of the runs of the check.
    eligible = [run for run in runs if _of_the_check(run, head)]
    for run in runs:
        if run.started and run not in eligible:
            reason = (
                "another commit: listed apart" if run.before is None or run.before.commit != head
                else "pytest-xdist 3.8.0: listed apart" if run.versions == "pytest-xdist 3.8.0"
                else "other versions" if run.versions == "other versions"
                else "started with --start-anyway"
            )
            for line in run.lines:
                line.why = [reason, *[void for void in run.voids if void != reason]]
    lines = sorted((line for run in eligible for line in run.lines), key=lambda line: line.item.order)
    sent: dict[str, Line] = {}
    twice: dict[str, list[Line]] = {}
    for line in lines:
        line.why = list(line.run.voids)
        if not line.known:
            line.why.append("a name that the list lacks")
        if line.verdict == "STALE":
            line.why.append("STALE: the list does not fit the code of the commit of the check")
        meets = (
            line.verdict == "killed"
            and line.failed is not None
            and line.failed <= 5
            and bool(line.listed)
            and set(line.listed) <= FIVE
        )
        if meets and line.name not in sent:
            sent[line.name] = line
            line.sent_back = True
            line.why.append("sent back by the rule of the five tests: at most five failing tests, all of those listed "
                            "among the tests that a file of the eight names makes fail")
        elif meets:
            twice.setdefault(line.name, [sent[line.name]]).append(line)
            line.why.append("meets the rule of the five tests a second time: the entry is reported")
        if line.verdict == "SURVIVED":
            if any(reason.startswith("a file that pytest would read") for reason in line.reasons) or (
                line.this_run is None and line.sampled
            ):
                line.why.append("its run shows a file of the eight names")
        elif line.verdict in ("killed", "BROKEN"):
            if line.this_run is None:
                line.why.append('no "this run" line')
            elif line.reasons:
                line.why.append("its run is marked: " + "; ".join(line.reasons))

    say("")
    say("THE RUNS, in the order in which they started")
    for run in runs:
        _describe(run, head, tests, measure, say)

    # To be dealt with before the next part starts.
    states_before = [(run.header.order, run.before) for run in runs if run.before is not None and run.kind == "a part"]
    shown_things: dict[tuple[str, str], str] = {}
    for run in runs:
        later = [state for order, state in states_before if order > run.header.order]
        if run.taken:  # its state is the state after of the run before it, and is read there
            continue
        for state, where in ((run.before, "its state before"), (run.after, "its state after")):
            if state is None:
                continue
            own = (
                set(state.directories) - set(run.before.directories)
                if where == "its state after" and run.before is not None and (run.cut_off or run.after_from_state_alone)
                else set()
            )
            if len(own) != 1:  # more than one: a check ran beside the part, and none is told for the part's own
                own = set()
            for what, shown, rule in (
                ("a file of the eight names", state.files, "remove it before the next part"),
                ("a directory of a check", state.directories, "remove it, when no process of a check runs"),
            ):
                for thing in shown:
                    if any(thing not in (later_state.files + later_state.directories) for later_state in later):
                        continue
                    note = " (the part's own, left by the cut-off)" if thing in own else ""
                    shown_things[(what, thing)] = f"{run.name}: {where} shows {what}, {thing}{note}: {rule}"
            if not state.clean and not any(later_state.clean for later_state in later):
                dealt.append(f"{run.name}: {where} shows a tree that is not clean: clean it before the next part")
            if state.processes and where == "its state after":
                report.append(
                    f"{run.name}: its state after shows a process of a check, of its runs or of "
                    f"tests/mutation_part.py ({'; '.join(state.processes)}): the stop did not reach it, or something "
                    "ran beside the part; end it by its id"
                )
            elif state.processes and not any(not later_state.processes for later_state in later):
                dealt.append(f"{run.name}: {where} shows a process of a check: end it by its id before the next part")
        if not run.started:
            continue
        if run.before is not None and run.after is not None and _differs(run.before, run.after):
            report.append(f"{run.name}: its state after differs from its state before ("
                          + ", ".join(_differs(run.before, run.after)) + "): no line of it counts")
        if run.after is None:
            python = run.before.python.rsplit(" ", 1)[0] if run.before is not None else "python"
            dealt.append(f"{run.name}: no state after: write it before anything else, with the Python that ran the "
                         f"part: {python} tests/mutation_part.py {shlex.quote(str(run.record))} --state "
                         "'after the part was cut off'")
        if run.versions == "other versions":
            report.append(f"{run.name}: its Python or pip list is neither that of the measure nor differs from it in "
                          "pytest-xdist 3.8.0 only: no line of it counts")
        if run.held and not _control_good(run, tests):
            again = [
                other for other in runs
                if other.started and other.header.order > run.header.order and other.arguments == run.arguments
                and other.versions == run.versions and not other.anyway and _control_good(other, tests)
            ]
            if not again:
                dealt.append(f"{run.name}: {_control_text(run, tests)}: no line of it counts; find the cause and run "
                             "the part again")
        for line in run.lines:
            if line.verdict == "STALE" and run in eligible:
                report.append(f"{run.name}: STALE {line.name!r}: the list does not fit the code of the commit of the "
                              "check: stop")

    dealt[:0] = list(shown_things.values())

    # The entries to run again by name.
    again: dict[str, list[str]] = {}
    for name in entries:
        mine = [line for line in lines if line.name == name]
        for index, line in enumerate(mine):
            later = mine[index + 1 :]
            if line.sent_back:
                if not later:
                    again.setdefault(name, []).append(f"its line of {line.item.time} is sent back by the rule of the "
                                                      "five tests")
                continue
            if line.verdict in ("SURVIVED", "BROKEN") and not any(other.counts for other in later):
                again.setdefault(name, []).append(f"its line of {line.item.time} is {line.verdict}: with 3.9.0 and "
                                                  "3.8.0, alone")
            elif not line.counts and line.verdict != "SURVIVED" and not any(other.counts for other in later):
                if line.this_run is None or line.reasons:
                    again.setdefault(name, []).append(f"its line of {line.item.time} does not count: "
                                                      + "; ".join(line.why))
    for run in eligible:
        if not run.control_ok:
            continue
        have = {line.name for line in run.lines}
        for number in run.held:
            name = entries[number - 1]
            if name in have:
                continue
            later = [line for line in lines if line.name == name and line.item.order > run.header.order]
            if not any(line.counts for line in later):
                again.setdefault(name, []).append(f"{run.name} holds it and has no line of it")

    # Over all records.
    whole = [run for run in eligible if not run.words]
    held: dict[int, list[Run]] = {}
    for run in whole:
        for number in run.held:
            held.setdefault(number, []).append(run)
    missing = [number for number in range(1, len(entries) + 1) if number not in held]
    shared = sorted({tuple(run.name for run in holders) for holders in held.values() if len(holders) > 1})
    for run in whole:
        if run.first_numbers is not None and run.first_numbers[2] != len(entries):
            report.append(f"{run.name}: its first line is a part of {run.first_numbers[2]} selected entries, where the "
                          f"list has {len(entries)}")
    unknown = [line for run in eligible for line in run.lines if not line.known]
    verdicts: dict[str, str] = {}
    reported: dict[str, str] = {}
    for name in entries:
        counting = [line for line in lines if line.name == name and line.counts]
        kinds = sorted({line.verdict for line in counting})
        if name in twice:
            reported[name] = "a second line meets the rule of the five tests: " + "; ".join(
                f"{line.item.time} {line.verdict}{line.tests}" for line in twice[name]
            )
        elif len(kinds) > 1:
            reported[name] = "its lines that count differ: " + "; ".join(
                f"{line.item.time} {line.verdict}{line.tests}" for line in counting
            )
        elif kinds:
            verdicts[name] = kinds[0]

    say("")
    say("TO BE DEALT WITH BEFORE THE NEXT PART STARTS")
    say("  with a report to the user:")
    for text in report or ["none"]:
        say(f"    {text}")
    say("  without one:")
    for text in dealt or ["none"]:
        say(f"    {text}")
    say("")
    say("TO RUN AGAIN BY NAME (plan section 6), until the entry has a later line that counts")
    for name in again:
        say(f"    {entries.index(name) + 1} {name!r}: " + "; ".join(again[name]))
    if not again:
        say("    none")

    say("")
    say("OVER ALL RECORDS")
    say("  the runs without words of the commit of the check hold "
        + ("every entry of the list" if not missing else "not every entry: missing " + _numbers(missing)))
    for names in shared:
        say("  hold the same entries: " + " and ".join(names))
    no_line = [name for name in entries if not any(line.name == name and line.counts for line in lines)]
    say("  every name of the list has a line that counts" if not no_line else
        f"  names of the list without a line that counts: {len(no_line)}: "
        + _numbers([entries.index(name) + 1 for name in no_line]))
    for line in unknown:
        say(f"  a line with a name that the list lacks: {line.run.name}: {line.item.text[:120]!r}")
    counts = {verdict: sum(1 for value in verdicts.values() if value == verdict) for verdict in sorted(set(verdicts.values()))}
    say("  verdicts: " + (", ".join(f"{count} {verdict}" for verdict, count in counts.items()) or "none")
        + f"; reported without a verdict: {len(reported)}; without a line that counts: {len(no_line)}")
    for name, verdict in verdicts.items():
        if verdict != "killed":
            say(f"    {entries.index(name) + 1} {name!r}: {verdict}")
    for name, why in reported.items():
        say(f"  REPORTED, no verdict, decided by the user: {entries.index(name) + 1} {name!r}: {why}")

    other_commit = [run for run in runs if run.started and run.before is not None and run.before.commit != head]
    say("")
    say("RUNS OF ANOTHER COMMIT, listed apart without a verdict: their lines hold only by the rule of plan section 6 "
        "for a later commit (tests/mutation_list.py against that commit, and the tests judged by hand)")
    for run in other_commit or []:
        say(f"  {run.name}: commit {run.before.commit[:12]}, {run.describe()}")
        for line in run.lines:
            say(f"    {line.verdict} {line.name!r}{line.tests}")
    if not other_commit:
        say("  none")
    old = [run for run in runs if run.started and run.versions == "pytest-xdist 3.8.0" and run.before.commit == head]
    say("")
    say("RUNS WITH PYTEST-XDIST 3.8.0, listed apart: they do not count for a verdict")
    for run in old:
        say(f"  {run.name}: {run.describe()}; control: {_control_text(run, tests)}")
        for line in run.lines:
            say(f"    {line.verdict} {line.name!r}{line.tests}")
    if not old:
        say("  none")

    say("")
    say("FOR EACH PART (architecture section 7): the commit, the start and the end (UTC), the entries, the verdicts")
    for run in [run for run in runs if run.started]:
        tally: dict[str, int] = {}
        for line in run.lines:
            tally[line.verdict] = tally.get(line.verdict, 0) + 1
        entries_text = (
            f"entries {run.held[0]} to {run.held[-1]}" if run.held and not run.words
            else f"{len(run.held)} entries by name" if run.held
            else f"entries {run.first_numbers[0]} to {run.first_numbers[1]} of {run.first_numbers[2]}"
            if run.first_numbers else "no entry of the list of the checkout"
        )
        say(
            f"  {run.name}: {run.describe()}, commit {run.before.commit[:12] if run.before else '?'}, "
            f"{run.start} to {run.end}, {entries_text}, "
            + (", ".join(f"{count} {verdict}" for verdict, count in sorted(tally.items())) or "no line")
            + f"; {run.versions}"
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


def _of_the_check(run: Run, head: str) -> bool:
    """A run whose lines can count: of the commit of the check, with its versions, and not started anyway."""
    return (
        run.started
        and run.before is not None
        and run.before.commit == head
        and run.versions == "the versions of the check"
        and not run.anyway
    )


def _voids(run: Run, head: str, tests: int) -> None:
    """The reasons for which no line of the run counts."""
    if not run.started:
        return
    if run.before is None:
        run.voids.append("no state before")
        return
    if run.anyway:
        run.voids.append("started with --start-anyway")
    if run.after is None:
        run.voids.append("no state after (the --state form writes it)")
    elif _differs(run.before, run.after):
        run.voids.append("its state after differs from its state before")
    if not _control_good(run, tests):
        run.voids.append(_control_text(run, tests))


def _control_good(run: Run, tests: int) -> bool:
    return run.control_ok and run.control_number == tests


def _control_text(run: Run, tests: int) -> str:
    if run.control is None:
        if not run.held and run.exit_code is not None:
            return "no control line: the check selects no entry, or refuses its arguments"
        if run.cut_off is not None:
            return "cut off before the line of its control"
        if run.exit_code is not None:
            return f"the check ended with exit code {run.exit_code} before the line of its control"
        return "no control line, and no exit code: the part was killed before it"
    if not run.control_ok:
        return "its control failed"
    if run.control_number != tests:
        return f"its control reports {run.control_number} tests passed, not the {tests} of the suite"
    return "its control reports every test of the suite as passed"


def _describe(run: Run, head: str, tests: int, measure: Run | None, say) -> None:
    say(f"  {run.name}: {run.describe()}")
    for state, where in ((run.before, "state before"), (run.after, "state after")):
        if state is None:
            continue
        commit = "the commit of the check" if state.commit == head else "ANOTHER COMMIT"
        xdist = _xdist(state.pip)
        say(
            f"    {where}{' (from the --state form)' if where == 'state after' and run.after_from_state_alone else ''}"
            f" [{state.time}]: commit {state.commit[:12]} ({commit}); tree {'clean' if state.clean else 'NOT CLEAN'}; "
            f"Python {state.python}; pytest-xdist {xdist}; files {len(state.files)}; directories "
            f"{len(state.directories)}; processes {len(state.processes)}"
        )
        other = (
            run.before if where == "state after" and run.before is not None
            else measure.before if measure is not None and measure is not run and measure.before is not None
            else None
        )
        if other is not None and state.pip != other.pip:
            changed = [f"-{line}" for line in other.pip if line not in state.pip]
            changed += [f"+{line}" for line in state.pip if line not in other.pip]
            against = "its state before" if where == "state after" else "the measure"
            say(f"      pip list against {against}: " + "; ".join(" ".join(line.split()) for line in changed))
    if run.kind != "a part":
        return
    if run.refused is not None:
        say(f"    {run.refused}")
        return
    if not run.started:
        say("    the check was not started")
        return
    say(f"    arguments of the check: {shlex.join(run.arguments or [])}; versions: {run.versions}")
    say(f"    first line of the check: {run.first or 'none'}")
    say(f"    control: {run.control.text if run.control else 'none'} ({_control_text(run, tests)})")
    end = []
    if run.cut_off is not None:
        end.append(f"cut off by signal {run.cut_off}")
    end.append(f"exit code {run.exit_code}" if run.exit_code is not None else "no exit code")
    if run.after is None:
        end.append("no state after")
    elif run.before is not None and _differs(run.before, run.after):
        end.append("STATE AFTER DIFFERS: " + ", ".join(_differs(run.before, run.after)))
    say(f"    ended: {'; '.join(end)}; last line {run.end}")
    for line in run.lines:
        status = "counts" if line.counts else "does not count: " + "; ".join(line.why)
        shown = line.tests if line.failed is not None and line.failed <= 5 else (
            f" ({line.failed} failing)" if line.failed is not None else "")
        say(f"    {line.item.time} {line.verdict} {line.name!r}{shown}: {status}")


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
