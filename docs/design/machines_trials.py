#!/usr/bin/env python3
"""The trials of tests/mutation_machines.py on false machines.

Usage, as root on Linux with unshare of util-linux, from the root of a clone with a clean tree
    python -B docs/design/machines_trials.py make DIRECTORY
    python -B docs/design/machines_trials.py run DIRECTORY [--jobs N] [TRIAL ...]
    python -B docs/design/machines_trials.py list

A false machine is a part of this computer: it has processes of its own, a /tmp
of its own in memory, a name, a boot id and a load of its own, and a directory
CHECK of its own, which lies at the same path on every one of them.  Nothing of
the computer itself is changed but DIRECTORY.  The PC of a trial is a false
machine as well, and in place of ssh stands this script, which hands a command
to the other machine through a socket and fails as ssh does, with an address and
a name in what it says, when the machine is down or cut off.  Everything else
happens for real: the script is started as its introduction says, and the parts
run tests/mutation_part.py and tests/mutation_check.py.  Only where a trial is
about what a look makes of the records, "by hand" in its text, it writes them
itself, with docs/design/records_trials.py, and no test runs for them.

make builds DIRECTORY/check once: a clone of this commit with the narrowed check
of docs/design/part_trials.py, with five entries, and the two environments, with
the Python that runs this script; pip gets their packages from the network.
Neither the clone nor DIRECTORY nor the Python may lie below /tmp, which every
false machine has for itself, and what the trials run may have no change that is
not committed, since no trial would show it.  The commit of the trials has three
changes besides, by which a trial brings about what happens seldom:
  * an entry that survives where the environment variable TRIAL_SURVIVES is set
  * a test that fails where TRIAL_FAILS is set, for a control that fails
  * tests/mutation_records.py cannot read a record with the line of UNREADABLE,
    nor one with that of BESIDE among others, and never ends with that of ENDLESS
A part that has to take longer gets NARROW_SLEEP of the narrowed check.

run makes the machines of each trial anew in DIRECTORY/runs/TRIAL/, N trials at
a time (four without --jobs), and says of each what was not as it has to be.
DIRECTORY/runs/TRIAL.txt keeps every command with what it printed.  In a trial
without a mistake its machines are removed at the end.  They end with the run in
any case, also when it is stopped or killed.  No output of the script may have an
address or a name of a machine, and no look may change anything on a machine:
each one is searched for them, and each machine compared.  DIRECTORY has to be
made from the commit of the clone, and serves one run at a time.

Exit codes: 0 when every trial went as it has to; 1 when not; 2 when a trial
cannot be made.

Section 6 of pytest-waves-architecture-plan.md says when these trials run.
"""
from __future__ import annotations

import base64
import contextlib
import fcntl
import itertools
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import traceback
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

SCRIPT = Path(__file__).resolve()
REPO = SCRIPT.parents[2]
#: The entries of the narrowed check, by a piece of the name that no other entry has: two of them of scheduler.py.
ENTRIES = (
    "blocked tests not skipped",
    "worker parks only on the next wave, not the nearest that has a group left",
    "report counted for the first wave, not for the wave of its test",
    "skips count as failures",
)
#: The fifth one, which the commit of the trials puts before them.
OWN = "an entry of the trials, which survives where TRIAL_SURVIVES is set"
#: What the look says of an entry that has to run with pytest-xdist 3.8.0 too.
NEEDS_THE_LOWEST = "needs a run with pytest-xdist 3.8.0 as well, and has no line yet that only this version keeps from counting"
#: What it changes in plugin.py: the reason of a blocked test gets another end, but not where the variable is set.
REASON = '            pytest.skip(f"wave {wave!r} is blocked: wave {cause!r} failed")\n'
SURVIVES = ' + ("" if "TRIAL_SURVIVES" in os.environ else " it did"))\n'
#: Lines that tests/mutation_records.py of the commit of the trials cannot read: at all, but where the record is the first of
#: those that it is given, by their paths, and within any time.
UNREADABLE, BESIDE, ENDLESS = "a record that cannot be read", "a record that is read alone", "a record that has no end"
#: The seconds after which a trial does not wait for something any longer, and for a command of the PC.
PATIENCE, LONGEST = 180, 900


# A false machine, seen from inside.


@contextlib.contextmanager
def _address(directory: Path) -> Iterator[str]:
    """The socket of the machine whose files lie in ``directory``, by a short name: an address of Linux has at most 107
    characters, whatever the name of DIRECTORY."""
    number = os.open(directory, os.O_PATH)
    try:
        yield f"/proc/self/fd/{number}/socket"
    finally:
        os.close(number)


def _machine(directory: Path) -> None:
    """Make this process, the first of a new namespace, the machine whose files lie in ``directory``, and serve its commands."""
    if os.getpid() != 1:
        raise SystemExit("--machine is for this script alone: elsewhere it would change this computer")
    told = json.loads((directory / "machine.json").read_text(encoding="utf-8"))
    socket.sethostname(told["host"])
    for command in (
        ["mount", "-t", "tmpfs", "-o", f"size={told['tmp']}", "tmpfs", "/tmp"],
        ["mount", "--bind", str(directory / "check"), told["check"]],
        ["mount", "--bind", str(directory / "boot_id"), "/proc/sys/kernel/random/boot_id"],
        ["mount", "--bind", str(directory / "loadavg"), "/proc/loadavg"],
    ):
        subprocess.run(command, check=True)
    server = os.fork()
    while server:  # the first process of a machine is the parent of every process whose own one has ended
        if os.wait()[0] == server:
            os._exit(1)
    with contextlib.suppress(FileNotFoundError):
        (directory / "socket").unlink()
    with socket.socket(socket.AF_UNIX) as listening:
        with _address(directory) as address:
            listening.bind(address)
        listening.listen(20)
        while True:
            connection, _ = listening.accept()
            if not os.fork():
                if os.fork():
                    os._exit(0)
                _serve(connection, directory)
                os._exit(0)
            connection.close()


def _serve(connection: socket.socket, directory: Path) -> None:
    """Run one command and answer with what it said; when nobody waits for the answer any more, it has run all the same."""
    with connection, connection.makefile("rwb") as stream:
        told = json.loads(stream.readline())
        environment = os.environ | json.loads((directory / "environment.json").read_text(encoding="utf-8"))
        run = subprocess.run(
            ["sh", "-c", told["command"]], input=base64.b64decode(told["input"]), capture_output=True, env=environment,
            start_new_session=True,
        )
        with contextlib.suppress(OSError):
            stream.write(json.dumps([run.returncode, *(base64.b64encode(text).decode() for text in (run.stdout, run.stderr))])
                         .encode() + b"\n")
            stream.flush()


def _ask(
    directory: Path, command: str, data: bytes = b"", *, wait: bool = True, limit: float | None = None
) -> tuple[int, bytes, bytes]:
    """Have a machine run a command.  OSError when it is down, or when it has not answered within ``limit`` seconds."""
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(limit)
        with _address(directory) as address:
            connection.connect(address)
        with connection.makefile("rwb") as stream:
            stream.write(json.dumps({"command": command, "input": base64.b64encode(data).decode()}).encode() + b"\n")
            stream.flush()
            if not wait:
                return 255, b"", b""
            answer = stream.readline()
    if not answer:
        raise ConnectionResetError("the machine went down")
    code, out, err = json.loads(answer)
    return code, base64.b64decode(out), base64.b64decode(err)


def _ssh(world: Path, arguments: list[str]) -> int:
    """Stand in for ``ssh ADDRESS COMMAND``."""
    address, command = arguments[-2:]
    name = json.loads((world / "addresses.json").read_text(encoding="utf-8"))[address.rpartition("@")[2]]
    directory = world / name
    cut = (directory / "cut").read_text(encoding="utf-8") if (directory / "cut").exists() else ""
    if cut == "once":
        (directory / "cut").unlink()
    where = f"connect to host {address.rpartition('@')[2]} ({_host(name)}) port 22"
    lost = cut and f" --here {cut} " in command
    try:
        if cut == "no answer":
            time.sleep(LONGEST)
        if cut in ("no way", "once"):
            raise TimeoutError
        code, out, err = _ask(directory, command, sys.stdin.buffer.read(), wait=not lost)
    except OSError as error:
        print(f"ssh: {where}: {'Connection timed out' if cut else error.strerror or error}", file=sys.stderr)
        return 255
    if lost:
        print(f"Connection to {_host(name)} closed by remote host.", file=sys.stderr)
        return 255
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()
    sys.stderr.buffer.write(err)
    return code


def _host(name: str) -> str:
    return f"host-of-{name}.example"


# The machines of a trial, seen from outside.


class Wrong(Exception):
    """A trial cannot go on."""


class Answer(NamedTuple):
    """What a command of tests/mutation_machines.py printed, and its exit code."""

    code: int
    text: str


class World:
    """The machines of one trial, and what it finds."""

    def __init__(self, made: dict, directory: Path, name: str) -> None:
        self.made, self.root, self.directory = made, directory, directory / "runs" / name
        self.check = directory / "check"
        self.log = directory / "runs" / f"{name}.txt"
        self.log.write_text("", encoding="utf-8")
        self.processes: dict[str, subprocess.Popen] = {}
        self.wrong: list[str] = []
        self.keys: dict[str, dict] = {}
        self.parts = len(ENTRIES) + 1
        #: How often a slow moment of this computer has sent entries back, and the hours of the records written by hand.
        self.slow, self.hours = 0, itertools.count(1)

    # Making the machines.

    def machines(self, *, second: bool = False, **shares: int) -> None:
        """The PC, named pc, and the boards, each with its share of the parts; all of them are up."""
        self.parts = sum(shares.values())
        shutil.rmtree(self.directory, ignore_errors=True)
        self.directory.mkdir(parents=True)
        addresses = {}
        for number, (name, share) in enumerate(shares.items(), 1):
            name = name.replace("_", "-")
            machine = self.directory / name
            machine.mkdir()
            subprocess.run(["cp", "-a", str(self.check), str(machine / "check")], check=True)
            self.keys[name] = {"options": "--nice 1", "workers": 4, "share": share, "quiet": 30}
            (machine / "environment.json").write_text('{"NARROW_SLEEP": "2"}', encoding="utf-8")
            (machine / "loadavg").write_text(self._load(1), encoding="ascii")
            if name == "pc":  # with other options than the boards, and than the check has by itself
                self.keys[name] |= {"options": f"--nice 2 --cores 0-{os.cpu_count() - 1}", "workers": 3, "second": ""}
                if second:
                    self.keys[name] |= {"second": "env-xdist-3.8.0", "entries": [ENTRIES[0], ENTRIES[2]]}
            else:
                address = f"192.0.2.{number}"
                addresses[address] = name
                user = "root@" if number % 2 else "-l root "  # the word "root" stands in the paths of the commands as well
                self.keys[name]["ssh"] = f"{self.directory / 'ssh'} -o BatchMode=yes {user}{address}"
        (self.directory / "addresses.json").write_text(json.dumps(addresses), encoding="utf-8")
        ssh = self.directory / "ssh"
        ssh.write_text(f'#!/bin/sh\nexec {sys.executable} -I -B {SCRIPT} --ssh {self.directory} "$@"\n', encoding="utf-8")
        ssh.chmod(0o755)
        self.file()
        for name in self.keys:
            self.up(name)

    def file(self, **changes: object) -> Path:
        """Write FILE; ``changes`` are for its first lines."""
        first = {"check": str(self.check), "commit": self.made["commit"], "tests": self.made["tests"], "parts": self.parts}
        lines = [f"{key} = {json.dumps(value)}" for key, value in (first | changes).items()]
        for name, keys in self.keys.items():
            lines += ["", f"[machine.{name}]", *(f"{key} = {json.dumps(value)}" for key, value in keys.items())]
        file = self.directory / "machines.toml"
        file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return file

    def up(self, name: str, *, tmp: str = "900m") -> None:
        """Start a machine, with an empty /tmp and a new boot id."""
        directory = self.directory / name
        (directory / "boot_id").write_text(f"{uuid.uuid4()}\n", encoding="ascii")
        (directory / "machine.json").write_text(
            json.dumps({"host": _host(name), "tmp": tmp, "check": str(self.check)}), encoding="utf-8")
        with contextlib.suppress(FileNotFoundError):
            (directory / "socket").unlink()
        with open(directory / "log.txt", "ab") as log:
            self.processes[name] = subprocess.Popen(  # it ends with the thread that started it, that of the trial
                ["setpriv", "--pdeathsig", "KILL", "unshare", "--mount", "--pid", "--uts", "--fork", "--kill-child", "--mount-proc",
                 sys.executable, "-I", "-B", str(SCRIPT), "--machine", str(directory)],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
            )
        self.until(f"{name} is up", lambda: (directory / "socket").exists() and self._answers(name))
        self.note(f"# {name} is up")

    def _answers(self, name: str) -> bool:
        try:
            return _ask(self.directory / name, "true", limit=10)[0] == 0
        except OSError:
            return False

    def down(self, name: str) -> None:
        """Take the power from a machine: none of its processes is told."""
        self.processes[name].kill()
        self.processes.pop(name).wait()
        self.until(f"{name} is down", lambda: not self._answers(name))
        self.note(f"# {name} is down")

    def gone(self, name: str) -> None:
        """A machine goes down, and FILE says that it is gone for good."""
        self.down(name)
        self.keys[name]["gone"] = True
        self.file()

    def cut(self, name: str, how: str = "") -> None:
        """Cut a machine off: "no way" there, that "once", "no answer" for ever, or lose the answer to the command ``how``;
        without a word all is as before."""
        file = self.directory / name / "cut"
        file.write_text(how, encoding="utf-8") if how else file.unlink()
        self.note(f"# the way to {name}: {how or 'as before'}")

    @staticmethod
    def _load(load: float) -> str:
        return f"{load:.2f} {load:.2f} {load:.2f} 1/100 1000\n"

    def load(self, name: str, load: float) -> None:
        """Give a machine another load; the file stays the same one, since it is bound over that of the machine."""
        (self.directory / name / "loadavg").write_text(self._load(load), encoding="ascii")
        self.note(f"# the load of {name}: {load}")

    def environment(self, name: str, **variables: str) -> None:
        """The variables of the commands that a machine is given from now on."""
        (self.directory / name / "environment.json").write_text(
            json.dumps({"NARROW_SLEEP": "2"} | variables), encoding="utf-8")
        self.note(f"# the environment of {name}: {variables}")

    def end(self) -> None:
        for name in [*self.processes]:
            self.down(name)

    # What a trial does.

    def at(self, name: str) -> Path:
        """The directory CHECK of a machine, from outside."""
        return self.directory / name / "check"

    def record(self, name: str, record: str) -> str:
        return (self.at(name) / "records" / record).read_text(encoding="utf-8", errors="replace")

    def on(self, name: str, command: str) -> str:
        """Run a command on a machine, which has to succeed.  A pattern for the command line of a process needs a letter in
        brackets, as in ``pgrep -f '[t]ests/mutation_part.py'``, or it finds the shell of this command as well."""
        try:
            code, out, err = _ask(self.directory / name, command, limit=PATIENCE)
        except OSError as error:
            raise Wrong(f"{name} did not answer {command!r}: {error}") from None
        text = (out + err).decode(errors="replace")
        self.note(f"{name}$ {command}\n{text}[{code}]")
        if code:
            raise Wrong(f"exit code {code} of {command!r} on {name}: {text[-400:]}")
        return text

    def machines_py(self, *arguments: str, file: Path | None = None, script: str = "tests/mutation_machines.py") -> Answer:
        """Run tests/mutation_machines.py on the PC."""
        words = [str(self.check / "env/bin/python"), "-B", script, str(file or self.directory / "machines.toml"), *arguments]
        try:
            code, out, err = _ask(self.directory / "pc", f"cd {self.check / 'clone'} && {shlex.join(words)}", limit=LONGEST)
        except OSError as error:
            raise Wrong(f"the PC did not answer {shlex.join(arguments)}: {error}") from None
        text = (out + err).decode(errors="replace")
        self.note(f"$ {shlex.join(arguments)}\n{text}[{code}]")
        for name in self.keys:
            for word in (_host(name), "192.0.2.", "127.0.0.1"):
                if word in text:
                    self.wrong.append(f"the output of {arguments[0]} has {word}")
        return Answer(code, text)

    def start(self, *arguments: str) -> Answer:
        return self.machines_py("start", *arguments)

    def with_other(self, constants: dict[str, float], *arguments: str) -> Answer:
        """Run a copy of tests/mutation_machines.py that has other numbers for these constants, and lies beside the clone."""
        text = (self.at("pc") / "clone/tests/mutation_machines.py").read_text(encoding="utf-8")
        for name, value in constants.items():
            text, found = re.subn(rf"^{name} = \d+$", f"{name} = {value}", text, flags=re.MULTILINE)
            if found != 1:
                raise Wrong(f"tests/mutation_machines.py has {found} lines {name} = NUMBER")
        (self.at("pc") / "with-other-numbers.py").write_text(text, encoding="utf-8")
        return self.machines_py(*arguments, script="../with-other-numbers.py")

    def look(self, *arguments: str) -> Answer:
        before = {name: self._files(name) for name in self.processes}
        answer = self.machines_py("look", *arguments)
        for name, (log, still, files) in before.items():
            if still and not arguments and name in self.processes and self._files(name)[0] == log:
                self.expect(f"the look changed nothing on {name}", self._files(name)[2] == files)
        return answer

    def _files(self, name: str) -> tuple[bytes, bool, list[object]]:
        """The log of the queue of a machine; whether the queue is not between two parts, where it writes something of itself;
        and what of its CHECK no look may change: what lies there, but for gathered on the PC, the list and the readings."""
        check, log = self.at(name), self.at(name) / "queue.log"
        queue, records = self.runs(name)
        files = [path for path in (check / "list.txt", *sorted(check.glob("readings/*"))) if path.exists()]
        return log.read_bytes() if log.exists() else b"", bool(records) or not queue, [
            sorted(path.name for path in check.iterdir() if path.name != "gathered"),
            *((str(path), path.stat().st_mtime_ns) for path in files)]

    def at_once(self, *commands: list[str]) -> list[Answer]:
        """Several commands of the PC at the same time."""
        with ThreadPoolExecutor(len(commands)) as pool:
            return [*pool.map(lambda words: self.machines_py(*words), commands)]

    def last_look(self) -> Answer:
        """Look at the end of every list.  What a slow moment of this computer has sent back for its time runs again before."""
        while True:
            answer = self.look()
            slow = [name for name in self.again(answer) if name not in self.again(answer, slow=False)]
            if not slow or self.slow == 5:
                return answer
            self.slow += 1
            self.machines_py("add", "pc", f"slow-{self.slow}.txt", "env", *slow)
            self.start("pc")
            self.until_idle("pc")

    def finish(self) -> None:
        """The last look, which has to pass, and the output of tests/mutation_records.py that it leaves on the PC."""
        answer = self.last_look()
        trial = "; this is a trial and no check: FILE has no environment with pytest-xdist 3.8.0"
        self.says(answer, 0, "every list has run to its end, and tests/mutation_records.py ends with 0"
                  f"{'' if self.keys['pc']['second'] else trial}\n", '\nLINES "NOT AGAIN"')
        kept = (self.at("pc") / "gathered/mutation-records-output.txt").read_text(encoding="utf-8")
        verdicts = kept.partition("\nOVER ALL RECORDS\n")[2].partition("\n\n")[0]
        self.expect("the PC keeps all that tests/mutation_records.py said over all records",
                    "\nTHE RUNS, " in kept and "\nexit code 0\n" in kept and verdicts and verdicts in answer.text)

    # The records of a trial by hand.

    def by_hand(self, *names: str) -> None:
        """Give machines, or all, what the first start and a queue that has ended leave there but for the records."""
        for name in names or self.keys:
            for folder in "records", "output":
                (self.at(name) / folder).mkdir(exist_ok=True)
            self.write(name, *self.lists()[name])
            self.logs(name, "the queue starts, in process group 1", "ended: every line of the list has its record")

    def write(self, name: str, *lines: str) -> None:
        """Write the list of a machine, for the commit of the check."""
        (self.at(name) / "list.txt").write_text("\n".join([f"commit {self.made['commit']}", *lines, ""]), encoding="utf-8")

    def logs(self, name: str, *texts: str) -> None:
        """Write lines into the log of the queue of a machine."""
        with open(self.at(name) / "queue.log", "a", encoding="utf-8") as log:
            log.writelines(f"{_script('mutation_machines')._now()} {text}\n" for text in texts)

    def lay(self, name: str, *records: str, ago: float | None = None, commit: str = "", **what: object) -> None:
        """Write the records of these lines of the list of a machine, or of all that have none, each of an hour of its own, or
        begun so many seconds ago.  ``what`` is for Records.run of docs/design/records_trials.py."""
        machines, trials = _script("mutation_machines"), _script("records_trials")
        lines = (self.at(name) / "list.txt").read_text(encoding="utf-8").splitlines()[1:]
        for line in machines._list(machines.Check(self.directory / "machines.toml"), name, lines):
            if line.record in records or not records and not (self.at(name) / "records" / line.record).exists():
                hour = next(self.hours) if ago is None else (time.time() - ago - trials.BEGIN) / 3600
                self._records(name, line.environment, commit).run(
                    "records", line.record.removesuffix(".txt"), hour, [*line.arguments],
                    **{"entries": [entry for entry in trials.ENTRIES if entry in line.entries],
                       "tests": self.made["tests"], "pip": self.made["pip"][line.environment]} | what)

    def state(self, name: str, record: str, environment: str = "env") -> None:
        """Write what the --state form writes for a run that was cut off, an hour after the record before."""
        self._records(name, environment).state(
            "records", record.removesuffix(".txt"), next(self.hours), pip=self.made["pip"][environment])

    def _records(self, name: str, environment: str, commit: str = ""):
        python = f"{self.check / environment}/bin/python {sys.version.split()[0]}"
        return _script("records_trials").Records(self.at(name), commit or self.made["commit"], python)

    def hold(self, name: str, file: str) -> str:
        """Have a process of a machine hold the lock of a file of its CHECK, as its queue or a part does; its number."""
        process = self.on(name, f"setsid flock --no-fork {self.check / file} sleep {LONGEST} > /dev/null 2>&1 < /dev/null & "
                          "echo $!")
        self.until(f"{file} of {name} is locked", lambda: _script("mutation_machines")._locked([self.at(name) / file]))
        return process.strip()

    def let_go(self, name: str, *numbers: str) -> None:
        self.on(name, f"kill {' '.join(numbers)}")
        self.until_idle(name)

    def lists(self) -> dict[str, list[str]]:
        """The lines that the check gives each machine."""
        return _script("mutation_machines").Check(self.directory / "machines.toml").lists()

    def times(self, name: str, record: str) -> int:
        """How often the line of a record has started the check."""
        file = self.at(name) / "records" / record
        return file.read_text(encoding="utf-8", errors="replace").count(" command: ") if file.exists() else 0

    def records(self, name: str) -> list[str]:
        """The records of the lines that the check gives a machine."""
        return [line.split()[0] for line in self.lists()[name]]

    def arguments(self, name: str, record: str) -> list[str]:
        """The arguments of a line that the check gives a machine."""
        return next(shlex.split(line)[2:] for line in self.lists()[name] if line.startswith(f"{record} "))

    def add(self, name: str, record: str, *arguments: str, environment: str = "env") -> None:
        self.says(self.machines_py("add", name, record, environment, *arguments), 0, f"{name}: is in the list")

    def to_be_done(self, answer: Answer) -> list[str]:
        """What a look says is to be done, but for the entries that it sends back for their time, as at a slow moment."""
        section = answer.text.partition("\nTO BE DONE\n")[2].partition("\n\n")[0]
        return [text for text in re.findall(r"^  (\S.*)$", section, re.M)
                if text != "nothing" and " counts, and is sent back once" not in text]

    def asks(self, answer: Answer, *pieces: str) -> None:
        """A look says that this is to be done, in this order, and nothing else."""
        found = self.to_be_done(answer)
        self.expect(f"what is to be done, and no more: {len(pieces)}: {found}", len(found) == len(pieces) and all(
            piece in text for piece, text in zip(pieces, found)))

    def again(self, answer: Answer, *, slow: bool = True) -> list[str]:
        """The entries that a look names to run again by name and that no list has; without ``slow`` not those that are sent
        back for their time, as every slow moment of this computer can do it."""
        named = re.findall(r"^  runs again by name: \d+ '(.*?)': (.*)$", answer.text.partition("TOLD, which")[0], re.M)
        return [name for name, why in named if slow or " counts, and is sent back once" not in why]

    def to_add(self, answer: Answer) -> list[list[str]]:
        """The commands that a look gives as an example of what is to be written into a list, each in its words."""
        return [shlex.split(command) for command in re.findall(r" for example: (add .*)$", answer.text, re.M)]

    def with_the_lowest(self, answer: Answer) -> list[str]:
        """The records that a look lists as runs with pytest-xdist 3.8.0."""
        section = answer.text.partition("\nRUNS WITH PYTEST-XDIST 3.8.0")[2].partition("\n\n")[0]
        return re.findall(r"^  (\S+) #\d+ \(", section, re.M)

    def moved(self, answer: Answer) -> tuple[list[str], list[str]]:
        """What a look gives from the lists of machines that are gone to the others: lines, and entries by their names."""
        to = r"^  [\w-]+: goes into the list of another machine"
        return re.findall(rf"{to}: (.*)$", answer.text, re.M), re.findall(rf"{to} by its name: \d+ '(.*)'$", answer.text, re.M)

    def standin(self, name: str) -> str:
        """Start a process on a machine that reads like one of a check, and give its number."""
        return self.on(name, f"cd {self.check / 'clone'}; setsid {self.check}/env/bin/python -B docs/design/part_trials.py standin "
                             f"{LONGEST} > /dev/null 2>&1 < /dev/null & echo $!").strip()

    def state_command(self, name: str, answer: Answer) -> str:
        """The one command for the --state form that a look prints for a machine."""
        commands = re.findall(rf"^ +{name}: (cd .* --state 'after the part was cut off')$", answer.text, re.M)
        self.expect(f"the look has one command for the --state form of {name}: {len(commands)}", len(commands) == 1)
        return commands[0] if commands else "true"

    def by_the_look(self, name: str, answer: Answer) -> None:
        """Run the command for the --state form as the look prints it."""
        self.on(name, self.state_command(name, answer))

    def until_ends(self, name: str, record: str) -> None:
        self.until(f"{record} of {name} ends", lambda: self.times(name, record) and record not in self.runs(name)[1])

    def runs(self, name: str) -> tuple[bool, list[str]]:
        """Whether the queue of a machine runs, and the records that a run is writing."""
        queue, _, records = _script("mutation_machines")._runs(self.at(name))
        return queue, [record.name for record in records]

    def until(self, what: str, holds: Callable[[], object]) -> None:
        end = time.monotonic() + PATIENCE
        while not holds():
            if time.monotonic() > end:
                raise Wrong(f"not within {PATIENCE} s: {what}")
            time.sleep(0.1)

    def until_idle(self, *names: str) -> None:
        """Until neither the queue of these machines, or of all, nor a part runs.  PATIENCE is for one step of the queue."""
        for name in names or [*self.processes]:
            log = self.at(name) / "queue.log"
            for step in itertools.count():
                if self.runs(name) == (False, []):
                    break
                if step == 200:
                    raise Wrong(f"the queue of {name} goes on without an end")
                size = log.stat().st_size if log.exists() else 0
                self.until(f"the queue of {name} ends, or writes a line", lambda: (
                    self.runs(name) == (False, []) or (log.stat().st_size if log.exists() else 0) != size))

    def until_runs(self, name: str, record: str, line: str = "command: ") -> None:
        """Until the record of a machine has a line with this text."""
        file = self.at(name) / "records" / record
        self.until(f"{record} of {name} has a line with {line!r}",
                   lambda: file.exists() and line in file.read_text(encoding="utf-8", errors="replace"))

    # What it finds.

    def note(self, text: str) -> None:
        with open(self.log, "a", encoding="utf-8") as log:
            log.write(f"{time.strftime('%H:%M:%S')} {text}\n")

    def expect(self, what: str, holds: object) -> None:
        self.note(f"  {'right' if holds else 'WRONG'}: {what}")
        if not holds:
            self.wrong.append(what)

    def says(self, answer: Answer, code: int | tuple[int, ...], *pieces: str, without: tuple[str, ...] = ()) -> None:
        """The exit code of an answer, or those that it can have, what it has to say, in any order, and what it may not say."""
        right = answer.code in (code if isinstance(code, tuple) else (code,))
        self.expect(f"exit code {code}" if right else f"exit code {code}, not {answer.code}", right)
        for piece in pieces:
            self.expect(f"it says {piece!r}", piece in answer.text)
        for piece in without:
            self.expect(f"it does not say {piece!r}", piece not in answer.text)


_loaded: dict[str, object] = {}
_check: Path | None = None


def _script(name: str):
    """A script of the commit of the trials."""
    if name not in _loaded:
        import importlib.util

        folder = "docs/design" if name.endswith("_trials") else "tests"
        spec = importlib.util.spec_from_file_location(name, _check / "clone" / folder / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        _loaded[name] = module
    return _loaded[name]


# The trials.

TRIALS: dict[str, Callable[[World], None]] = {}
#: Commits on a machine, in its clone.
COMMIT = "git -c user.name=trials -c user.email=trials@example.com commit -q"


def trial(function: Callable[[World], None]) -> Callable[[World], None]:
    TRIALS[function.__name__.removeprefix("_").replace("_", "-")] = function
    return function


@trial
def _whole(world: World) -> None:
    """Every machine runs its list to the end, with its options, and the check passes."""
    world.machines(pc=2, board_1=2, board_2=1, second=True)
    world.on("board-2", f"cd {world.check / 'clone'} && {_ahead(5)}")  # which is right
    answer = world.start()
    world.says(answer, 0, "the versions of the check, from pc:", "pytest-xdist", "pc: is as it has to be",
               "board-2: is as it has to be")
    lists = {name: (world.at(name) / "list.txt").read_text(encoding="utf-8").splitlines() for name in world.keys}
    world.expect("every list begins with the commit", all(lines[0] == f"commit {world.made['commit']}" for lines in lists.values()))
    given = [line.split()[0] for lines in lists.values() for line in lines[1:]]
    world.expect("every part stands once in the lists",
                 sorted(given) == [*(f"part-{part}-of-5.txt" for part in range(1, 6)), "xdist-3.8.0-1.txt"])
    world.expect("the PC has the entries of the versions last",
                 lists["pc"][-1].startswith("xdist-3.8.0-1.txt env-xdist-3.8.0 --part 1/1 "))
    files = [entry.file for entry in _script("mutation_check").MUTATIONS]
    first = {files[int(line.split()[-1].partition("/")[0]) - 1] for name in ("pc", "board-1") for line in lists[name][1:2]}
    world.expect(f"the two parts with an entry of scheduler.py come first, one on each machine: {first}", first == {"scheduler.py"})
    ids = world.on("board-1", "ps -o pid=,pgid=,sid= -p $(pgrep -f '[m]utation_machines.py --here queue')").split()
    world.expect(f"the queue has a process group and a session of its own: {ids}", len(ids) == 3 and len({*ids}) == 1)
    world.expect("its log names the group", f" the queue starts, in process group {ids[0]}\n" in (
        world.at("board-1") / "queue.log").read_text(encoding="utf-8"))
    answer = world.look()
    world.says(answer, 1, " runs since ", "the check goes on", without=("cut off", "no state after"))
    world.until_idle("board-1", "board-2")
    world.until_runs("pc", "xdist-3.8.0-1.txt")
    world.says(world.look(), (1, 3), "pc: xdist-3.8.0-1.txt runs since ", without=("every list has run to its end",))
    world.until_idle()
    answer = world.last_look()
    world.says(answer, 0, "OVER ALL RECORDS", "NOT CHECKED",
               "board-1: 2 of 2 lines of its list have a record; ended: every line of the list has its record")
    world.expect("the entries of the versions ran with pytest-xdist 3.8.0",
                 world.with_the_lowest(answer) == ["pc:xdist-3.8.0-1.txt"])
    for name, lines in lists.items():
        niceness, workers = world.keys[name]["options"], world.keys[name]["workers"]
        record = world.record(name, lines[1].split()[0])
        world.expect(f"a part of {name} has its options", f"{niceness} -- --workers {workers} --part " in record.splitlines()[0]
                     and f"niceness: {niceness.split()[1]}; " in record)
        world.expect(f"the readings of {name} hold what tests/mutation_records.py said", all(
            "TO BE DEALT WITH BEFORE THE NEXT PART" in file.read_text() for file in (world.at(name) / "readings").glob("*.txt")))
        for line in lines[1:]:
            record = line.split()[0]
            world.expect(f"{record} ran once on {name}, and the PC has it",
                         world.record(name, record).count(" command: ") == 1
                         and (world.at("pc") / "gathered" / name / record).read_text() == world.record(name, record))
        world.expect(f"{name} read its records before each line and at the end",
                     name == "pc" and world.slow or len([*(world.at(name) / "readings").glob("*.txt")]) == len(lines) - 1)
    world.says(world.start(), 0, "pc: is as it has to be", "every line of the list has its record")
    world.finish()


def _ahead(seconds: int) -> str:
    """Sets the clock of a machine ahead for the Python of its environment.  It is given in the clone, as every command below."""
    return f"echo 'import time; time.time = lambda now=time.time: now() + {seconds}' > {PACKAGES}/zz.pth"


#: The packages of the environment of a machine, seen from its clone.
PACKAGES = "$(echo ../env/lib/python3*/site-packages)"
#: Sets the clock of a machine further ahead than it may be, and back.
AHEAD, BACK = _ahead(15), f"rm {PACKAGES}/zz.pth"
#: What keeps a machine from a start, by what a trial does there, how it is undone and what the start says of it.
NOT_AS_IT_HAS_TO_BE = {
    "another commit": ("git checkout -q HEAD~1", "git checkout -q -", "its clone is not at the commit of the check: "),
    "another Python": (
        "mv ../env/bin/python ../env/bin/python.real && printf '#!/bin/sh\\n[ \"$1\" = -V ] && echo Python 3.14.0 && exit\\n"
        "exec \"$(dirname \"$0\")/python.real\" \"$@\"\\n' > ../env/bin/python && chmod +x ../env/bin/python",
        "mv ../env/bin/python.real ../env/bin/python",
        "its versions are not those of the check: has Python 3.14.0",
    ),
    "another pip list": (
        f"d={PACKAGES}/zz_more-1.0.dist-info && mkdir $d && "
        "printf 'Metadata-Version: 2.1\\nName: zz-more\\nVersion: 1.0\\n' > $d/METADATA",
        f"d={PACKAGES}/zz_more-1.0.dist-info && rm $d/METADATA && rmdir $d",
        "its versions are not those of the check: has zz-more 1.0",
    ),
    "a tree that is not clean": ("echo >> README.md", "git checkout -q README.md", "its tree is not clean: "),
    "a file that git status does not show": (
        "mkdir build && touch build/x", "rm build/x && rmdir build", "its tree is not clean: "),
    "a clock that is off": (AHEAD, BACK, "its clock is +"),
    "a file system whose locks are not shown": (
        "echo 'import pathlib; pathlib.Path.read_text = lambda *a, r=pathlib.Path.read_text, **k: "
        f"r(*a, **k).replace(\"FLOCK\", \"OTHER\")' > {PACKAGES}/zx.pth",
        f"rm {PACKAGES}/zx.pth",
        "/proc/locks does not show the locks of its file system, so nothing would tell what runs there",
    ),
    "an entry that does not apply": (  # tests/mutation_list.py alone reads another text there
        "echo 'import pathlib, sys; pathlib.Path.read_text = lambda *a, r=pathlib.Path.read_text, to=\"cause is None\" if "
        "any(\"mutation_list\" in word for word in sys.orig_argv) else \"cause is not None\", **k: "
        f"r(*a, **k).replace(\"cause is not None\", to)' > {PACKAGES}/zy.pth",
        f"rm {PACKAGES}/zy.pth",
        "tests/mutation_list.py ended with exit code 1: ",
    ),
}


@trial
def _compared(world: World) -> None:
    """A machine that is not as it has to be keeps every one from the first start, and from a later one only itself."""
    boards = {f"board-{number}": wrong for number, wrong in enumerate(NOT_AS_IT_HAS_TO_BE.values(), 1)}
    broken = [f"board-{number}" for number, what in enumerate(NOT_AS_IT_HAS_TO_BE, 1) if what == "another commit"]
    world.machines(pc=0, **dict.fromkeys(boards, 1))

    def do(what: int) -> None:
        for name, wrong in boards.items():
            world.on(name, f"cd {world.check / 'clone'} && {wrong[what]}")

    do(0)
    answer = world.start("pc")
    world.says(answer, 3, "pc: is as it has to be", *(f"{name}: {wrong[2]}" for name, wrong in boards.items()),
               "nothing was started: before the first part every machine has to be as it has to be")
    world.expect("nothing was started, and no list written",
                 not any((world.at(name) / "list.txt").exists() for name in world.keys))
    world.says(world.look(), 3, *(f"{name}: has no list yet: start it" for name in world.keys if name not in broken),
               *(f"\n  {name}: has no list yet\n" for name in world.keys if name not in broken))
    do(1)
    world.says(world.start(), 0, *(f"{name}: is as it has to be" for name in world.keys))
    world.until_idle()
    for name in world.keys:
        world.says(world.machines_py("add", name, "by-name-1.txt", "env", "--workers", "4", "skips count as failures"), 0,
                   f"{name}: is in the list, whose queue does not run: start it")
    do(0)
    for name, wrong in boards.items():  # alone, so that no other machine of this start says what is right
        world.says(world.start(name), 3, f"{name}: {wrong[2]}")
    answer = world.start()
    world.says(answer, 3, "pc: is as it has to be", "by-name-1.txt starts",
               *(f"{name}: {wrong[2]}" for name, wrong in boards.items()))
    world.until_idle()
    world.expect("of the lines that were added only that of the PC has run",
                 [name for name in world.keys if world.times(name, "by-name-1.txt")] == ["pc"])
    do(1)
    for name in boards:
        world.says(world.start(name), 0, f"{name}: is as it has to be", "by-name-1.txt starts")
    world.until_idle()
    world.finish()


@trial
def _interrupted_first_start(world: World) -> None:
    """A first start that is interrupted while it compares the machines is none: the next one compares all of them."""
    world.machines(pc=1, board_1=1, board_2=1)
    world.on("board-2", f"cd {world.check / 'clone'} && git checkout -q HEAD~1")
    slow = "import sys, time; time.sleep(20 * (sys.orig_argv[5:6] == [\"clock\"]))"
    world.on("board-1", f"cd {world.check / 'clone'} && echo '{slow}' > {PACKAGES}/zz.pth")
    with ThreadPoolExecutor(1) as pool:
        started = pool.submit(world.start)
        world.until("the clock of board-1 is asked", lambda: "--here clock" in world.on("board-1", "ps axww"))
        world.on("pc", "kill -s INT $(pgrep -f '[t]ests/mutation_machines.py .* start$')")
        world.says(started.result(), -signal.SIGINT, "the versions of the check, from pc:")
    world.on("board-1", f"cd {world.check / 'clone'} && {BACK}")
    world.says(world.start("pc"), 3, "board-2: its clone is not at the commit of the check: ",
               "nothing was started: before the first part every machine has to be as it has to be")
    world.on("board-2", f"cd {world.check / 'clone'} && git checkout -q -")
    world.says(world.start(), 0, "the versions of the check, from pc:")
    world.until_idle()
    world.finish()


@trial
def _broken_list(world: World) -> None:
    """Nothing starts with a list that does not apply, with versions that no machine can say, or with a wrong second environment."""
    world.machines(pc=1, board_1=1, second=True)
    packages = f"$(echo {world.check}/env/lib/python3*/site-packages)"
    for name in world.keys:
        world.on(name, f"mv {packages}/pip {world.check}/pip")
    told = "-m pip list --disable-pip-version-check ended with exit code 1: "
    world.says(world.start(), 3, told, "No module named pip", "nothing was started", without=("is as it has to be",))
    for name in world.keys:
        world.on(name, f"mv {world.check}/pip {packages}/pip")
    for name in world.keys:
        world.on(name, f"cd {world.check / 'clone'} && export GIT_AUTHOR_DATE='2026-01-01T00:00:00Z' "
                 "GIT_COMMITTER_DATE='2026-01-01T00:00:00Z' && sed -i 's/pytest.skip(f\"wave /pytest.skip(f\"the wave /' "
                 f"src/pytest_waves/plugin.py && {COMMIT} -am 'an entry that does not apply'")
    head = world.on("pc", f"git -C {world.check / 'clone'} rev-parse HEAD").strip()
    world.file(commit=head)
    answer = world.start()
    world.says(answer, 3, "pc: tests/mutation_list.py ended with exit code 1: ",
               "board-1: tests/mutation_list.py ended with exit code 1: ", "nothing was started")
    for name in world.keys:
        world.on(name, f"git -C {world.check / 'clone'} reset -q --hard HEAD~1")
    world.file()
    second = "$(echo ../env-xdist-3.8.0/lib/python3*/site-packages)/zz_more-1.0.dist-info"
    world.on("pc", f"cd {world.check / 'clone'} && mkdir {second} && "
             f"printf 'Metadata-Version: 2.1\\nName: zz-more\\nVersion: 1.0\\n' > {second}/METADATA")
    world.says(world.start(), 3, "pc: env-xdist-3.8.0 has other versions besides pytest-xdist: has zz-more 1.0",
               "nothing was started")
    world.on("pc", f"cd {world.check / 'clone'} && rm {second}/METADATA && rmdir {second}")
    other, back = (command.replace("../env/", "../env-xdist-3.8.0/") for command in NOT_AS_IT_HAS_TO_BE["another Python"][:2])
    world.on("pc", f"cd {world.check / 'clone'} && {other}")
    world.says(world.start(), 3, "pc: env-xdist-3.8.0 has other versions besides pytest-xdist: has Python 3.14.0",
               "nothing was started")
    world.on("pc", f"cd {world.check / 'clone'} && {back}")
    world.on("pc", f"cd {world.check} && mv env-xdist-3.8.0 away && cp -a env env-xdist-3.8.0")
    world.says(world.start(), 3, "pc: env-xdist-3.8.0 has not pytest-xdist 3.8.0", "nothing was started")
    world.on("pc", f"cd {world.check} && mv env-xdist-3.8.0 wrong && mv away env-xdist-3.8.0")
    world.by_hand()
    world.lay("pc")
    world.lay("board-1")
    world.says(world.start(), 0, "pc: is as it has to be")
    world.add("pc", "by-name-1.txt", "skips count")
    world.on("pc", f"cd {world.check} && mv env-xdist-3.8.0 away && mv wrong env-xdist-3.8.0")
    world.says(world.start("pc"), 3, "pc: env-xdist-3.8.0 has not pytest-xdist 3.8.0")
    world.expect("it keeps the PC from a later start as well", not world.times("pc", "by-name-1.txt"))


@trial
def _another_list(world: World) -> None:
    """A list that is of another check, of another machine, or has other parts, is not taken; further lines are no difference."""
    world.machines(pc=1, board_1=2, board_2=1)
    lists = world.lists()
    file = world.at("board-1") / "list.txt"
    file.write_text("\n".join(["commit 0123456789", *lists["board-1"], ""]), encoding="utf-8")
    answer = world.start()
    world.says(answer, 3, "board-1: refused: a list lies there that is of another check: commit 0123456789", "pc: ", "board-2: ")
    world.expect("nothing runs on board-1, and its list is as it was",
                 world.runs("board-1") == (False, []) and file.read_text(encoding="utf-8").startswith("commit 0123456789"))
    world.says(world.look(), 3, "board-1: its list is that of another check: commit 0123456789")
    world.write("board-1", *lists["board-1"][1:])
    world.says(world.start("board-1"), 3, "board-1: refused: the list that lies there has other parts than this check gives the "
               f"machine: it lacks, in this order, {lists['board-1'][0]}")
    world.write("board-1", lists["board-1"][0], "", "by-name-1.txt env --workers 4 'skips count'", lists["board-1"][1])
    world.says(world.start("board-1"), 0, "part-")
    world.until_idle()

    def gathered() -> dict[str, bytes]:
        return {str(path): path.read_bytes() for path in (world.at("pc") / "gathered").glob("board-*/*.txt")}

    before = gathered()
    one, other = world.keys["board-1"], world.keys["board-2"]
    one["ssh"], other["ssh"] = other["ssh"], one["ssh"]  # a mistake in FILE
    world.file()
    told = "answers with the list of another machine, so nothing of it was gathered: see its ssh in FILE"
    world.says(world.look(), 3, f"board-1: {told}", f"board-2: {told}")
    world.expect("nothing of a board was gathered", gathered() == before)
    one["ssh"], other["ssh"] = other["ssh"], one["ssh"]
    world.file()
    world.finish()
    lines = file.read_text(encoding="utf-8").splitlines()[1:]
    begun = [re.search(r"\S+Z", world.record("board-1", line.split()[0]))[0] for line in lines if line]
    world.expect(f"its lines ran in the order of the list: {begun}", begun == sorted(begun))


@trial
def _lines_taken_out(world: World) -> None:
    """Records without a list keep a machine from a start, and the look tells what somebody took out of a list."""
    world.machines(pc=1, board_1=2, second=True)
    records = world.check / "records"
    world.on("board-1", f"mkdir {records} && touch {records}/part-1-of-9.txt")
    world.says(world.start(), 3, "board-1: refused: records lie there without a list", "pc: ")
    world.on("board-1", f"rm {records}/part-1-of-9.txt")
    world.says(world.start("board-1"), 0, " starts")
    first, second = world.lists()["board-1"]
    versions = world.lists()["pc"][-1]
    world.until_runs("board-1", first.split()[0])
    for name, line in ("board-1", second), ("pc", versions):
        world.on(name, f"sed -i '/^{line.split()[0]} /d' {world.check}/list.txt")
    world.until_idle()
    told = "its list lacks a line that this check gives it, in this order: "
    world.says(world.look(), 3, f"board-1: {told}{second}", f"pc: {told}{versions}")
    for name, line in ("board-1", second), ("pc", versions):
        world.on(name, f"echo {shlex.quote(line)} >> {world.check}/list.txt")
    world.says(world.start(), 0)
    world.until_idle()
    world.finish()
    world.expect("both have run", world.times("board-1", second.split()[0]) == world.times("pc", versions.split()[0]) == 1)


@trial
def _at_the_same_time(world: World) -> None:
    """Of two starts at the same time one starts the queues; a start, two looks and two adds beside another change nothing."""
    world.machines(pc=2, board_1=1)
    first, second = world.at_once(["start"], ["start"])
    world.expect("one of them starts both, and the other is told that they run",
                 sorted(answer.text.count("runs already") for answer in (first, second)) == [0, 2])
    world.expect("both end with exit code 0", first.code == second.code == 0)
    for name in world.keys:
        world.until(f"a part runs on {name}", lambda name=name: world.runs(name)[1])
    world.says(world.start(), 0, "pc: runs already, part-", "board-1: runs already, part-", without=("is as it has to be",))
    for answer in world.at_once(["look"], ["look"]):
        world.says(answer, 1, " runs since ", "nothing is to be done; the check goes on", without=("no state after", "cut off"))
    world.until_idle()
    world.finish()
    for name in world.keys:
        for line in world.lists()[name]:
            world.expect(f"{line.split()[0]} ran once on {name}", world.times(name, line.split()[0]) == 1)
    for number in range(5):
        names = [f"{letter}-{number}.txt" for letter in "abc"]
        for answer in world.at_once(*(["add", "pc", name, "env", "skips count"] for name in names)):
            world.says(answer, 0, "pc: is in the list")
        text = (world.at("pc") / "list.txt").read_text(encoding="utf-8")
        world.expect(f"the list has all of them: {names}", all(f"\n{name} " in text for name in names))


@trial
def _stray_file(world: World) -> None:
    """A refused start stops its machine alone, until a word is given and the line runs again."""
    world.machines(pc=1, board_1=2)
    world.on("board-1", f"touch /tmp/pytest.ini && cd {world.check / 'clone'} && {_slow(6)}")
    world.start()
    refused, following = (line.split() for line in world.lists()["board-1"])
    log = world.at("board-1") / "queue.log"
    world.until("the first line is refused", lambda: f"{refused[0]} ended with exit code 2" in log.read_text(encoding="utf-8"))
    # Its queue still reads the records, and ends then: a start does not say that it runs.
    world.says(world.start("board-1"), 3, "board-1: refused: to be dealt with: ", without=("runs already",))
    world.on("board-1", f"cd {world.check / 'clone'} && {BACK}")
    world.until_idle()
    answer = world.look()
    world.says(answer, 3, "board-1: its queue does not run, and of the 2 lines of its list 1 are still to run: stopped: ",
               f"{refused[0]} ended with exit code 2",
               f"board-1: {refused[0]}: its record holds no run that started its check: write a further line with the same "
               "environment and arguments, for example: add ",
               "/tmp/pytest.ini", without=("Something is to be reported to the user",))
    again, = world.to_add(answer)
    world.expect(f"the command that it gives as an example: {again}",
                 again == ["add", "board-1", f"{refused[0].removesuffix('.txt')}-again.txt", *refused[1:]])
    world.expect("the list of the PC has run to its end", all(world.times("pc", line.split()[0]) for line in world.lists()["pc"]))
    world.says(world.machines_py("dealt", "board-1"), 3, "board-1: the last look told nothing of it that this word is for")
    world.on("board-1", "rm /tmp/pytest.ini")
    world.says(world.start("board-1"), 3, "board-1: refused: to be dealt with: ", "/tmp/pytest.ini")
    world.expect("nothing has run", not world.times("board-1", following[0]))
    world.environment("board-1", NARROW_SLEEP="10")
    world.says(world.start("--dealt-with", "board-1"), 0, f"{following[0]} starts")
    world.until_runs("board-1", following[0])
    answer = world.look()
    world.says(answer, 3, "DEALT WITH, by a word given\n  board-1: ")
    world.asks(answer, f"board-1: {refused[0]}: its record holds no run that started its check")
    world.says(world.machines_py(*again), 0, "board-1: is in the list")
    answer = world.look()
    world.says(answer, (1, 3), "DEALT WITH, by a word given\n  board-1: ")
    world.asks(answer)
    world.until_idle()
    world.finish()


@trial
def _report_to_the_user(world: World) -> None:
    """What is to be reported to the user stops its machine; the others stop by a command, and go on after the word."""
    world.machines(pc=2, board_1=2, board_2=1)
    world.environment("pc", NARROW_SLEEP="15")  # its first part still runs when that of the board has ended
    world.start()
    first, second = world.records("board-1")
    world.until_runs("board-1", first)
    process = world.standin("board-1")
    world.until("the queue of board-1 stops", lambda: not world.runs("board-1")[0])
    answer = world.look()
    waits = ": start it once what is reported to the user is dealt with\n"
    reported = f"board-1: report it to the user: {first} #1 ("
    world.says(answer, 3, "TOLD, which stops nothing\n  board-1: its queue does not run, and of the 2 lines of its list 1 are "
               "still to run: stopped: something was to be dealt with (at ", waits, "its state after shows a process of a check")
    world.asks(answer, reported, "Something is to be reported to the user: stop the other machines at once: cd ")
    command = world.to_be_done(answer)[-1].partition(" at once: ")[2]
    world.expect("the command to stop works wherever it is given",
                 "pc: starts nothing more after part-" in (told := world.on("pc", f"cd / && {command}"))
                 and "board-1: no queue runs there" in told)
    world.until_idle()
    world.environment("pc")
    world.expect("the PC has ended its part and started no other",
                 [world.times("pc", record) for record in world.records("pc")] == [1, 0])
    answer = world.look()
    world.asks(answer, reported, "Something is to be reported to the user; no machine starts another part by itself")
    stopped = "pc: its queue does not run, and of the 2 lines of its list 1 are still to run: stopped: told to stop (at "
    world.says(answer, 3, f"TOLD, which stops nothing\n  {stopped}", waits)
    world.on("board-1", f"kill {process}")
    world.says(world.start("board-1"), 3, "board-1: refused: to be dealt with: ")
    world.says(world.machines_py("dealt", "board-1"), 0, "board-1: dealt with: ")
    answer = world.look()
    world.says(answer, 3, f"DEALT WITH, by a word given\n  board-1: {first} #1 (", without=(waits,))
    world.asks(answer, stopped, "board-1: its queue does not run")
    world.expect("the start of board-1 alone needs a word of its own",
                 [text.endswith("; its start needs --dealt-with") for text in world.to_be_done(answer)] == [False, True])
    world.says(world.start("pc"), 0, "pc: ", " starts")
    world.expect("board-2 is still told to stop, and the PC is not",
                 [(world.at(name) / "stop").exists() for name in ("pc", "board-2")] == [False, True])
    world.says(world.start("board-1"), 3, "board-1: refused: to be dealt with: ")
    world.says(world.start("--dealt-with", "board-1"), 0, f"{second} starts")
    world.until_idle()
    world.says(world.last_look(), 0, "DEALT WITH, by a word given", "every name of the list has a line that counts",
               without=("Something is to be reported",))


@trial
def _power_of_a_board(world: World) -> None:
    """A board goes down during a part and comes back: the --state form as the look prints it, and what has no line by name."""
    world.machines(pc=1, board_1=2)
    world.start()
    first, second = world.records("board-1")
    world.until_runs("board-1", first, "| ok ")
    world.down("board-1")
    log = world.at("board-1") / "queue.log"
    log.write_bytes(log.read_bytes()[:-5])  # its last line is not on the disk as a whole
    with open(world.at("board-1") / "records" / first, "ab") as record:
        record.write(bytes(700))  # and of the last one of its record only the length is
    answer = world.look()
    world.says(answer, 3, "board-1: does not answer: exit code 255: ssh could not reach it, or lost it",
               without=("no state after",))
    world.up("board-1")
    world.on("board-1", f"cd {world.check / 'clone'} && {_ahead(-3600)}")  # as one comes back whose clock has no battery
    answer = world.look()
    world.says(answer, 3, "\nthe clock of board-1 is -3")
    world.expect("the clocks come first, and then what stands below", "the clock of pc and that of board-1 differ by more than 10 "
                 "seconds: set right the one that is wrong before anything else" in world.to_be_done(answer)[0]
                 and len(world.to_be_done(answer)) > 2)
    world.on("board-1", f"cd {world.check / 'clone'} && {BACK}")
    answer = world.look()
    world.says(answer, 3, "its queue is gone without a word, killed or with its machine", f"board-1: {first} #1",
               ": no state after: write it before anything else", without=("the clock of ", "; its start needs --dealt-with"))
    world.says(world.start("--dealt-with", "board-1"), 3, "board-1: refused: to be dealt with: ",
               ": no state after: write it before")
    world.by_the_look("board-1", answer)
    answer = world.look()
    names = world.again(answer)
    world.expect(f"the look names the entries without a line: {names}", names)
    world.add("board-1", "by-name-1.txt", *names)
    answer = world.look()
    world.says(answer, 3, "[in the list: board-1:by-name-1.txt]", "TOLD, which stops nothing")
    world.expect("they are not named to be done any more", not world.again(answer))
    world.says(world.start("board-1"), 0, f"{second} starts")
    world.expect("every line of its log but the cut one is whole", all(
        re.match(r"\d{4}-\S+Z (?!.*\d{4}-\d\d-)", line) for line in log.read_text(encoding="utf-8").splitlines()))
    world.until_idle()
    world.finish()


@trial
def _power_of_the_pc(world: World) -> None:
    """The PC goes down during a part: a board goes on by itself, and the PC starts again once its clock is that of a board."""
    world.machines(pc=2, board_1=2, board_2=1)
    world.start()
    first, second = world.records("pc")
    world.until_runs("pc", first, "| ok ")
    world.down("pc")
    world.until_idle("board-1", "board-2")
    world.expect("the board has run its whole list",
                 [world.times("board-1", record) for record in world.records("board-1")] == [1, 1])
    world.up("pc")
    world.on("pc", f"cd {world.check / 'clone'} && {_ahead(3600)}")
    answer = world.look()
    world.says(answer, 3, "the clock of board-1 is -3", "the clock of board-2 is -3")
    world.expect("the clocks are the first thing that is to be done", world.to_be_done(answer)[0].startswith(
        "the clock of pc and that of board-1, board-2 differ by more than 10 seconds: "))
    world.on("pc", f"cd {world.check / 'clone'} && {AHEAD}")
    for name in "pc", "board-2":
        world.says(world.start(name), 3, "pc: it was down since the last start, and the clock of board-1 is -",
                   " s from its own, the clock of board-2 is -", " s from its own; nothing was started")
    world.on("pc", f"cd {world.check / 'clone'} && {BACK}")
    for board in ("board-1", "board-2"):
        world.cut(board, "no way")
    world.says(world.start("pc"), 3, "pc: it was down since the last start, and no other machine answers with whose clock to "
               "compare its own; nothing was started")
    for board in ("board-1", "board-2"):
        world.cut(board)
    world.on("board-1", f"cd {world.check / 'clone'} && {AHEAD}")  # that of one board alone: the other one agrees with the PC
    world.says(world.start("pc"), 3, "pc: is as it has to be", "pc: refused: to be dealt with: ",
               ": no state after: write it before")
    world.on("board-1", f"cd {world.check / 'clone'} && {BACK}")
    answer = world.look()
    world.says(answer, 3, "pc: its queue does not run")
    world.by_the_look("pc", answer)
    world.add("pc", "by-name-1.txt", *world.again(world.look()))
    world.says(world.start("pc"), 0, f"{second} starts")
    world.until_idle()
    world.finish()
    for board in ("board-1", "board-2"):
        world.cut(board, "no way")
    world.says(world.start("pc"), 0, "pc: is as it has to be")  # its clock was compared since it came back


@trial
def _connection(world: World) -> None:
    """A machine that is cut off works on, one whose answer to the start is lost has started, and one that does not answer keeps
    every machine from the first start, and from a later one only itself."""
    world.machines(pc=1, board_1=2)
    world.cut("board-1", "no way")
    for start in "the first", "the first once more":
        world.says(world.start(), 3, "board-1: does not answer: exit code 255: ssh could not reach it, or lost it",
                   "nothing was started: before the first part every machine has to be as it has to be")
        world.expect(f"nothing runs on the PC either after {start}", world.runs("pc") == (False, []))
    world.cut("board-1", "start")
    world.says(world.start(), 3, "board-1: does not answer: exit code 255: ssh could not reach it, or lost it", "pc: ")
    world.cut("board-1")
    first, second = world.records("board-1")
    world.until_runs("board-1", first)
    world.says(world.start(), 0, f"board-1: runs already, {first} at this moment")
    world.look()
    world.cut("board-1", "no way")
    answer = world.look()
    world.says(answer, 3, "board-1: does not answer; at ", f"it was so: {first} runs since ", without=("no state after",))
    world.cut("board-1", "no answer")
    world.says(world.with_other({"LIMIT": 20}, "look"), 3, "board-1: does not answer: no answer within 20 s")
    world.until_idle()
    world.cut("board-1", "no way")
    world.expect("its list has run to the end", [world.times("board-1", record) for record in (first, second)] == [1, 1])
    world.add("pc", "by-name-1.txt", "skips count")
    world.says(world.start(), 3, "board-1: does not answer: ", "pc: is as it has to be", "by-name-1.txt starts")
    world.cut("board-1")
    world.until_idle()
    world.finish()


@trial
def _stop_and_start(world: World) -> None:
    """A machine that is told to stop ends its part and starts no other; a start takes the command back."""
    world.machines(pc=1, board_1=3)
    world.start()
    first, second, third = world.records("board-1")
    world.until_runs("board-1", first)
    world.says(world.machines_py("stop", "board-1"), 0, f"board-1: starts nothing more after {first}", without=("pc: ",))
    world.expect("the PC is not told to stop", not (world.at("pc") / "stop").exists())
    world.says(world.look(), 1, "; told to stop after it")  # and does not take the command back
    world.says(world.start("board-1"), 0, f"board-1: runs already, {first} at this moment; the command to stop is taken back")
    world.says(world.start("board-1"), 0, f"board-1: runs already, {first} at this moment", without=("taken back",))
    world.until_runs("board-1", second)
    world.machines_py("stop", "board-1")
    world.look()
    world.until_idle()
    world.expect("the third part has not run", not world.times("board-1", third))
    world.says(world.look(), 3, "board-1: its queue does not run, and of the 3 lines of its list 1 are still to run: stopped: told "
               "to stop")
    world.says(world.start("board-1"), 0, f"{third} starts")
    world.until_idle()
    world.finish()


def _slow(seconds: int) -> str:
    """Makes tests/mutation_records.py take some seconds more on a machine, as many records on a slow board do."""
    return (f"echo 'import sys, time; time.sleep({seconds} * any(\"mutation_records\" in word for word in sys.orig_argv))' "
            f"> {PACKAGES}/zz.pth")


@trial
def _stop_at_any_moment(world: World) -> None:
    """A command to stop holds while a start compares the machines and while a queue reads, and a start takes it back."""
    world.machines(pc=1, board_1=4)
    with ThreadPoolExecutor(1) as pool:
        started = pool.submit(world.start)
        world.until("board-1 is compared", lambda: "--here compare" in world.on("board-1", "ps axww"))
        world.says(world.machines_py("stop"), 0, "pc: no queue runs there", "board-1: no queue runs there")
        world.says(started.result(), 3, "pc: refused: told to stop", "board-1: refused: told to stop")
    world.expect("nothing runs", all(world.runs(name) == (False, []) for name in world.keys))
    world.on("board-1", f"cd {world.check / 'clone'} && {_slow(6)}")
    world.says(world.start(), 0, "pc: ", "board-1: ")
    first, second, third, fourth = world.records("board-1")

    def until_reads(record: str) -> None:
        world.until_ends("board-1", record)
        world.until("its queue reads the records", lambda: "mutation_records.py" in world.on("board-1", "ps axww"))

    until_reads(first)
    world.says(world.machines_py("stop", "board-1"), 0, "board-1: starts nothing more", without=(" after ",))
    world.expect("the queue has ended and started no other part",
                 world.runs("board-1") == (False, []) and not world.times("board-1", second))
    world.says(world.start("board-1"), 0, f"{second} starts")
    world.until_runs("board-1", second)
    world.says(world.machines_py("stop", "board-1"), 0, f"board-1: starts nothing more after {second}")
    until_reads(second)
    world.says(world.start("board-1"), 0, "board-1: runs already", "; the command to stop is taken back")
    world.until_idle()
    world.expect("the queue has gone on to the end of its list",
                 world.times("board-1", third) == world.times("board-1", fourth) == 1)
    world.finish()


@trial
def _queue_that_stands_still(world: World) -> None:
    """A queue that hangs between two parts is named, and the command of the look ends it."""
    world.machines(pc=1, board_1=2)
    world.keys["board-1"]["quiet"] = 0.2
    world.file()
    folder = world.check / "bin"
    world.on("board-1", f"mkdir {folder} && printf '#!/bin/sh\\n[ -e {folder}/hang ] && [ \"$1\" = rev-parse ] && sleep 900\\n"
             f"exec /usr/bin/git \"$@\"\\n' > {folder}/git && chmod +x {folder}/git")
    world.environment("board-1", PATH=f"{folder}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    world.start()
    first, second = world.records("board-1")
    world.until_runs("board-1", first)
    world.on("board-1", f"touch {folder}/hang")
    world.until_ends("board-1", first)
    time.sleep(14)
    answer = world.look()
    world.says(answer, 3, "board-1: no part runs at this moment; 1 of 2 lines", "board-1: its queue has started nothing since ",
               ": see what its processes do; to end it, there: kill -s TERM -- -")
    world.on("board-1", f"rm {folder}/hang && {re.search(r'kill -s TERM -- -[0-9]+', answer.text)[0]}")
    world.until_idle()
    world.says(world.look(), 3, "stopped: ended by signal 15")
    world.says(world.start("board-1"), 0, f"{second} starts")
    world.until_idle()
    world.finish()


@trial
def _queue_that_does_not_end(world: World) -> None:
    """A start waits for a queue that got a signal, and starts nothing while that has not ended."""
    world.machines(pc=1, board_1=2)
    world.start()
    first, second = world.records("board-1")
    world.until_runs("board-1", first, "| ok ")
    log = world.at("board-1") / "queue.log"
    queue = re.search(r"in process group (\d+)", log.read_text(encoding="utf-8"))[1]
    world.on("board-1", f"kill -s TERM -- -{queue}")
    world.until("the queue has got the signal", lambda: "ends with its part: signal 15" in log.read_text(encoding="utf-8"))
    world.on("board-1", f"kill -s STOP {queue}")
    told = "board-1: nothing was started: its queue got a signal and has not ended yet: start it once it has"
    world.says(world.with_other({"ENDS": 5}, "start", "board-1"), 3, told)
    with ThreadPoolExecutor(1) as pool:
        answer = pool.submit(world.start, "board-1")
        world.until("the start waits", lambda: "--here resume" in world.on("board-1", "ps axww"))
        world.on("board-1", f"kill -s CONT {queue}")
        # It has waited: what the part left is named only once that has its state after.
        world.says(answer.result(), 3, "board-1: refused: to be dealt with: ", without=("runs already",))
    answer = world.look()
    world.on("board-1", f"rm -r {re.search(r'a directory of a check, (/tmp/[^ :]+)', answer.text)[1]}")
    world.says(world.start("--dealt-with", "board-1"), 0, f"{second} starts")
    # The next signal comes while its queue reads the records, which that ends as well.
    world.add("board-1", "by-name-1.txt", *world.again(answer))
    world.on("board-1", f"cd {world.check / 'clone'} && {_slow(6)}")
    world.until_ends("board-1", second)
    world.until("its queue reads the records", lambda: "mutation_records.py" in world.on("board-1", "ps axww"))
    queue = re.findall(r"in process group (\d+)", log.read_text(encoding="utf-8"))[-1]
    world.on("board-1", f"kill -s TERM -- -{queue}")
    world.until_idle()
    world.on("board-1", f"cd {world.check / 'clone'} && {BACK}")
    world.says(world.look(), 3, "1 are still to run: stopped: ended by signal 15 (at ", without=("cannot be read",))
    world.says(world.start("board-1"), 0, "by-name-1.txt starts")
    world.until_idle()
    world.finish()


@trial
def _no_record(world: World) -> None:
    """A run that ends as it should and leaves no record stops the queue, which would start it again for ever; why it stopped
    is told with the first line that the run printed and with its last three."""
    world.machines(pc=1, board_1=2)
    python = world.check / "env/bin/python"
    world.on("board-1", f"mv {python} {python}.real && printf '#!/bin/sh\\ncase \"$*\" in *tests/mutation_part.py*) seq 7; "
             f"exit 0;; esac\\nexec {python}.real \"$@\"\\n' > {python} && chmod +x {python}")
    world.start()
    world.until_idle()
    first, _ = world.records("board-1")
    told = (f"board-1: its queue does not run, and of the 2 lines of its list 2 are still to run: stopped: {first} ended with "
            "exit code 0 and left no record: ")
    world.says(world.look(), 3, f"{told}1 / ... / 5 / 6 / 7 (at ")
    world.on("board-1", f"sed -i 's/seq 7/seq 8 9/' {python}")
    world.start("board-1")
    world.until_idle()
    world.says(world.look(), 3, f"{told}8 / 9 (at ")
    world.on("board-1", f"sed -i 's/seq 8 9/:/' {python}")
    world.start("board-1")
    world.until_idle()
    world.says(world.look(), 3, f"{told}it printed nothing (at ")
    world.on("board-1", f"mv {python}.real {python}")
    world.says(world.start("board-1"), 0, f"{first} starts")
    world.until_idle()
    world.finish()


#: Makes each state of tests/mutation_part.py take 25 seconds more on a machine; no other command says ``pip list`` in this way.
SLOW_STATE = ("echo 'import sys, time; time.sleep(25 * (sys.orig_argv[1:] == [\"-m\", \"pip\", \"list\"]))' "
              f"> {PACKAGES}/zz.pth")


@trial
def _hang(world: World) -> None:
    """A part whose check writes no line is named, and the command of the look ends it; its entries run by name."""
    world.machines(pc=1, board_1=2)
    world.keys["board-1"]["quiet"] = 0.2
    world.file()
    world.start()
    first, second = world.records("board-1")
    again = "; when an entry hangs that hung before, report it to the user"  # which is said of a run by name alone
    world.until_runs("board-1", first, "| ok ")
    world.on("board-1", "kill -STOP $(pgrep -f '[t]ests/mutation_check.py')")
    time.sleep(13)
    answer = world.look()
    last = re.findall(r"^(\S+Z) \| ", world.record("board-1", first), re.M)[-1]
    world.says(answer, 3, f"its check wrote its last line at {last}; ", f"board-1: {first}: its check has written no line since "
               f"{last}: see what its processes do; to end it, there: kill -s TERM -- -", without=(again,))
    world.on("board-1", re.search(r"kill -s TERM -- -\d+", answer.text)[0])
    world.until_idle("board-1")
    answer = world.look()
    world.says(answer, 3, "stopped: ended by signal 15", "a directory of a check, /tmp/", without=("no state after",))
    left = sorted({*re.findall(r"a directory of a check, (/tmp/[^\s:]+)", answer.text)})
    world.on("board-1", f"rm -r {' '.join(left)}")
    # The state before of the next part takes 25 seconds: that is told, and not as a run that did not start its check.
    world.on("board-1", f"cd {world.check / 'clone'} && {SLOW_STATE}")
    world.says(world.start("--dealt-with", "board-1"), 0, f"{second} starts")
    time.sleep(13)
    world.expect("its check has not started", not world.times("board-1", second))
    world.says(world.look(), 3, f"board-1: {second}: its check has written no line since ",
               without=(f"{second}: its record holds no run",))
    world.says(world.start("board-1"), 0, f"board-1: runs already, {second} at this moment")  # the signal was for the queue before
    world.on("board-1", f"cd {world.check / 'clone'} && {BACK}")
    world.add("board-1", "by-name-1.txt", *world.again(answer))
    world.until_idle()
    world.says(world.machines_py("add", "board-1", "by-name-2.txt", "env", "skips count"), 0)
    world.environment("board-1", NARROW_SLEEP="20")
    world.says(world.start("board-1"), 0, "by-name-2.txt starts")
    world.until_runs("board-1", "by-name-2.txt")
    time.sleep(15)
    world.says(world.look(), 3, "board-1: by-name-2.txt: its check has written no line since ", again)
    world.until_idle()
    # One that somebody started by hand has a process group of its own.
    world.on("board-1", f"cd {world.check / 'clone'} && setsid {world.check}/env/bin/python tests/mutation_part.py "
             f"{world.check}/records/by-hand.txt --nice 1 -- 'skips count as failures' > /dev/null 2>&1 < /dev/null &")
    world.until_runs("board-1", "by-hand.txt")
    time.sleep(15)
    group = world.on("board-1", "ps -o pgid= -p $(pgrep -o -f '[t]ests/mutation_part.py')").strip()
    world.says(world.look(), 3, "board-1: by-hand.txt: its check has written no line since ", f"kill -s TERM -- -{group}")
    world.says(world.machines_py("add", "board-1", "by-hand.txt", "env", "skips count"), 3,
               "board-1: could not do it: the name of the record is taken: by-hand.txt")
    world.until_idle()
    world.finish()


@trial
def _queue_killed(world: World) -> None:
    """When its queue alone is killed, a part runs on, and nothing starts beside it."""
    world.machines(pc=1, board_1=2)
    world.start()
    first, second = world.records("board-1")
    world.until_runs("board-1", first)
    world.on("board-1", "kill -KILL $(pgrep -f '[m]utation_machines.py --here queue')")
    answer = world.look()
    world.says(answer, 3, "its queue is gone without a word, killed or with its machine", f"; {first} runs on without a queue",
               without=("no state after",))
    world.says(world.start("board-1"), 3, f"board-1: nothing was started: {first} runs, and its queue is gone: end it, or wait for "
               "its end")
    world.until_idle()
    world.says(world.start("board-1"), 0, f"{second} starts")
    world.until_idle()
    world.finish()


@trial
def _script_killed(world: World) -> None:
    """When the script of a part alone is killed, its check goes on, and nothing starts beside it."""
    world.machines(pc=1, board_1=2)
    world.environment("board-1", NARROW_SLEEP="30")
    world.start()
    first, second = world.records("board-1")
    world.until_runs("board-1", first, "| part ")
    world.on("board-1", "kill -KILL $(pgrep -f '[t]ests/mutation_part.py')")
    world.until("the queue of board-1 stops", lambda: not world.runs("board-1")[0])
    answer = world.look()
    world.says(answer, 3, f"{first} ended with exit code -9", "; a check runs there whose script is gone: ")
    world.says(world.start("--dealt-with", "board-1"), 3, "board-1: nothing was started: a check runs whose script or queue is "
               "gone: ")
    world.on("board-1", "kill $(pgrep -f '[t]ests/mutation_check.py')")
    world.until("the check has ended", lambda: "tests/mutation_check.py" not in world.on("board-1", "ps ax"))
    world.by_the_look("board-1", world.look())
    answer = world.look()
    world.says(answer, 3, "a directory of a check, /tmp/", without=("no state after",))
    left = sorted({*re.findall(r"a directory of a check, (/tmp/[^\s:]+)", answer.text)})
    world.on("board-1", f"rm -r {' '.join(left)}")
    world.environment("board-1")
    world.says(world.start("--dealt-with", "board-1"), 0, f"{second} starts")
    world.add("board-1", "by-name-1.txt", *world.again(world.look()))
    world.until_idle()
    world.start("board-1")
    world.until_idle()
    world.finish()


@trial
def _full_disk(world: World) -> None:
    """A full disk stops its machine and is told, and the others run on."""
    world.machines(pc=1, board_1=2)
    records = world.check / "records"
    world.on("board-1", f"mkdir {records} && mount -t tmpfs -o size=4k tmpfs {records}")  # a record is longer
    world.start()
    world.until_idle()
    first, _ = world.records("board-1")
    answer = world.look()
    world.says(answer, 3, "board-1: its queue does not run, and of the 2 lines of its list 1 are still to run: stopped: ",
               f"{first} ended with exit code ", "No space left on device", "pc: 1 of 1 lines of its list have a record; ended: ")
    world.on("board-1", f"umount {records} && mkdir -p {records}")
    world.on("board-1", f"mount -t tmpfs -o size=4k tmpfs {records} && : > {records}/queue.log && "
             f"head -c 4096 /dev/zero > {records}/full && mount --bind {records}/queue.log {world.check}/queue.log")
    world.says(world.start("board-1"), 3, "board-1: its queue ended at once, and could not write into queue.log")
    world.says(world.look(), 3, "board-1: its queue does not run")
    gathered = world.check / "gathered"  # that of the PC, where the copies lie
    world.on("pc", f"mount -t tmpfs -o size=4k tmpfs {gathered}")
    world.says(world.look(), 5, "tests/mutation_machines.py failed: OSError: No space left on device, in line ")
    world.on("pc", f"umount {gathered}")
    world.says(world.look(), 3, "board-1: its queue does not run")


@trial
def _reason_of_several_lines(world: World) -> None:
    """A clone that belongs to another user between two parts: what git says of it, in several lines, is why the queue stopped."""
    world.machines(pc=1, board_1=2)
    world.start()
    first, second = world.records("board-1")
    world.until_runs("board-1", first, "| ok ")
    clone = world.check / "clone"
    world.on("board-1", f"chown 1000 {clone} {clone}/.git")
    world.until_idle()
    answer = world.look()
    world.says(answer, 4, "stopped: the clone is not at the commit of the check: fatal: detected dubious ownership",
               " / To add an exception", without=("without a word",))
    world.expect("the second part has not run", not world.times("board-1", second))
    world.on("board-1", f"chown 0 {clone} {clone}/.git")
    world.by_the_look("board-1", world.look())
    if names := world.again(world.look()):
        world.add("board-1", "by-name-1.txt", *names)
    world.says(world.start("board-1"), 0, f"{second} starts")
    world.until_idle()
    world.finish()


@trial
def _changed_clone(world: World) -> None:
    """A clone that is at another commit when a part has ended stops its machine; at the end the look says that the part runs again
    as a whole."""
    world.machines(pc=1, board_1=2)
    world.start()
    first, second = world.records("board-1")
    world.until_runs("board-1", first)
    world.on("board-1", f"cd {world.check / 'clone'} && {COMMIT} --allow-empty -m another")
    world.until_idle()
    answer = world.look()
    world.says(answer, 3, "stopped: the clone is not at the commit of the check: ", "its state after differs from its state before",
               "Something is to be reported to the user", without=("no list has anything left",))
    world.expect("the second part has not run", not world.times("board-1", second))
    world.on("board-1", f"git -C {world.check / 'clone'} reset -q --hard HEAD~1")
    world.says(world.start("--dealt-with", "board-1"), 0, f"{second} starts")
    world.until_idle()
    answer = world.look()
    world.asks(answer, "no list has anything left, and no run of this part counts as one: it runs again as a whole, not by the "
                       "names of ")
    again, = world.to_add(answer)
    world.expect(f"the command that it gives as an example: {again}", again == [
        "add", "board-1", f"{first.removesuffix('.txt')}-again.txt", "env", *world.arguments("board-1", first)])
    world.says(world.machines_py(*again), 0, "board-1: is in the list")
    world.says(world.look(), 3, without=("no list has anything left",))
    world.says(world.start("board-1"), 0, f"{again[2]} starts")
    world.until_idle()
    world.finish()


@trial
def _named_after_the_word(world: World) -> None:
    """What is named after a word was given stops the machine again, and that word does not hold for it."""
    world.machines(pc=1, board_1=3)
    world.start()
    first, second, third = world.records("board-1")
    world.until_runs("board-1", first)
    process = world.standin("board-1")  # reported to the user, so it stays named to the end
    world.until("the queue of board-1 stops", lambda: not world.runs("board-1")[0])
    world.look()
    world.on("board-1", f"kill {process}")
    world.says(world.start("--dealt-with", "board-1"), 0, f"{second} starts")
    world.until_runs("board-1", second, "| ok ")
    world.on("board-1", "touch /tmp/tox.ini")
    world.until_idle()
    world.expect("the third part has not run", not world.times("board-1", third))
    world.on("board-1", "rm /tmp/tox.ini")
    for word in (), ("--dealt-with",):  # the last look told nothing of it
        answer = world.start(*word, "board-1")
        world.says(answer, 3, "board-1: refused: to be dealt with: ", "/tmp/tox.ini")
        world.expect("the first word still holds for what it was given for", "a process of a check" not in answer.text)
    answer = world.look()
    world.says(answer, 3, "stopped: something was to be dealt with (at ", "/tmp/tox.ini", "DEALT WITH, by a word given")
    world.says(world.start("--dealt-with", "board-1"), 0, f"{third} starts")
    world.until_idle()
    if names := world.again(world.look()):  # those of the second part that ran beside the file
        world.add("board-1", "by-name-1.txt", *names)
        world.says(world.start("--dealt-with", "board-1"), 0, "by-name-1.txt starts")
        world.until_idle()
    world.says(world.last_look(), 0, "DEALT WITH, by a word given", "every name of the list has a line that counts",
               without=("/tmp/tox.ini", "Something is to be reported"))


@trial
def _report_of_a_state_alone(world: World) -> None:
    """What only the --state form brings, with a report to the user, is not passed over by a word given before it."""
    world.machines(pc=1, board_1=2)
    world.start()
    first, second = world.records("board-1")
    world.until_runs("board-1", first, "| ok ")
    world.down("board-1")
    world.up("board-1")
    answer = world.look()
    process = world.standin("board-1")
    world.by_the_look("board-1", answer)
    world.on("board-1", f"kill {process}")
    world.says(world.start("--dealt-with", "board-1"), 3, "board-1: refused: to be dealt with: ", "(the --state form of ",
               "shows a process of a check")
    world.expect("the second part has not run", not world.times("board-1", second))
    answer = world.look()
    world.says(answer, 3, "Something is to be reported to the user")
    world.says(world.start("--dealt-with", "board-1"), 0, f"{second} starts")
    world.add("board-1", "by-name-1.txt", *world.again(answer))
    world.until_idle()
    world.finish()


@trial
def _whole_copies(world: World) -> None:
    """A record that is gone, empty or cut after the PC had it whole: the copy stays, and the new record is read beside it."""
    world.machines(pc=1, board_1=4)
    world.environment("board-1", TRIAL_SURVIVES="1")
    world.start()
    world.until_idle()
    world.look()
    records = world.records("board-1")
    survived = next(record for record in records if "| SURVIVED" in world.record("board-1", record))
    empty, gone, _ = (record for record in records if record != survived)
    world.environment("board-1")
    # The survivor is among the lines that are lost.
    world.on("board-1", f"cd {world.check / 'records'} && : > {empty} && rm {gone} && sed -i '/SURVIVED/,$d' {survived}")
    # The machine names what is left of them, or cannot read it.
    world.says(world.look(), (3, 4), f"{gone}: the record is gone from the machine; its copy here is whole and stays",
               *(f"{record}: the record lost lines on the machine, or is damaged there; its copy here is whole and stays"
                 for record in (empty, survived)))
    world.on("board-1", f"cd {world.check / 'records'} && rm {empty} {survived}")
    world.look()
    world.says(world.start("board-1"), 0, " starts")
    world.until_idle()
    answer = world.last_look()
    world.expect("each of the three has run again, and the new record lies beside the copy",
                 [world.times("board-1", record) for record in (empty, gone, survived)] == [1, 1, 1]
                 and all((world.at("pc") / "gathered/board-1" / f"{record.removesuffix('.txt')}~2.txt").read_text()
                         == world.record("board-1", record) for record in (empty, gone, survived)))
    # The line of the survivor counts, and so does the one that says killed.
    world.says(answer, 1, "nothing is to be done; the check has not passed",
               "report it to the user; it stops nothing: REPORTED, no verdict, decided by the user: 1 ",
               without=("whole and stays",))
    copies = world.at("pc") / "gathered/board-1"  # a copy that somebody took away leaves its number free
    first, second, third = (copies / f"{gone.removesuffix('.txt')}{number}.txt" for number in ("", "~2", "~3"))
    before = second.read_bytes()
    first.unlink()
    world.on("board-1", f"rm {world.check / 'records' / gone}")
    world.says(world.start("board-1"), 0, f"{gone} starts")
    world.until_idle()
    world.look()
    world.expect("the new record lies behind the copy that is there", second.read_bytes() == before
                 and third.read_text() == world.record("board-1", gone))


@trial
def _empty_record(world: World) -> None:
    """A machine that goes down before the first line of a record is on its disk leaves an empty one, and the line runs again."""
    world.machines(pc=1, board_1=2)
    world.start()
    first, second = world.records("board-1")
    world.until("the first record is there", lambda: (world.at("board-1") / "records" / first).exists())
    world.down("board-1")
    (world.at("board-1") / "records" / first).write_bytes(b"")
    world.up("board-1")
    world.says(world.look(), (3, 4), f"board-1: {first}: its record holds no run that started its check: write a further line")
    world.add("board-1", "empty-again.txt", *world.arguments("board-1", first))
    answer = world.start("--dealt-with", "board-1")
    if answer.code:  # when the script of the records does not read it, it has to go
        world.says(answer, 3, "board-1: refused: ")
        world.on("board-1", f"mv {world.check / 'records' / first} {world.check}/empty.txt")
        world.says(world.start("--dealt-with", "board-1"), 0, " starts")
    world.until_idle()
    world.expect("the second part has run", world.times("board-1", second) == 1)
    world.finish()


@trial
def _shorter_record(world: World) -> None:
    """A board goes down and loses lines that the PC has, a survivor among them: the copy stays, and a command replaces it."""
    world.machines(pc=0, board_1=1)
    world.environment("board-1", TRIAL_SURVIVES="1")
    world.start()
    record, = world.records("board-1")
    world.until_runs("board-1", record, "| killed ")
    world.says(world.look(), 1, f"board-1: {record} runs since ")
    copy = world.at("pc") / "gathered/board-1" / record
    world.expect("the copy has the survivor", "| SURVIVED" in copy.read_text(encoding="utf-8"))
    world.down("board-1")
    file = world.at("board-1") / "records" / record
    file.write_text(file.read_text(encoding="utf-8").partition("| SURVIVED")[0] + "| SURVIVED  an ent", encoding="utf-8")
    world.up("board-1")
    world.environment("board-1")
    waits = (f"board-1: {record}: the record on the machine lacks lines that its copy here holds: the copy stays until the record "
             "has its state after or its line has run again")
    answer = world.look()
    world.says(answer, 3, waits)
    world.says(world.machines_py("replace", "board-1", record), 3, "is not replaced yet: the record has no state after")
    world.by_the_look("board-1", answer)
    answer = world.look()
    world.says(answer, 3, f"{record}: the record on the machine lacks lines that its copy here holds: put it in the place of the "
               f"copy: replace board-1 {record}", without=(waits, ": no state after: write it"))
    held = copy.read_bytes()
    world.says(world.machines_py("replace", "board-1", record), 3, f"board-1: {record} is replaced; the old copy is ",
               "board-1: only the old copy has this line, report it to the user: ", "| SURVIVED")
    world.expect("the old copy is kept, and the new one is the record",
                 [path.read_bytes() for path in (world.at("pc") / "gathered/replaced").iterdir()] == [held]
                 and copy.read_bytes() == file.read_bytes())
    world.says(world.machines_py("replace", "board-1", record), 3, "is not replaced: it is the beginning of the record, or whole")
    names = world.again(world.look(), slow=False)
    world.expect(f"every entry without a line is named, five: {names}", len(names) == 5)
    world.add("board-1", "by-name-1.txt", *names)
    world.says(world.start("board-1"), 0, "by-name-1.txt starts")
    world.until_idle()
    world.finish()


@trial
def _record_gone(world: World) -> None:
    """A record that is gone before the PC had it whole: the copy stays until the line has run again, and a command replaces it."""
    world.machines(pc=1, board_1=2)
    world.start()
    first, second = world.records("board-1")
    world.until_runs("board-1", first, "| ok ")
    world.look()
    world.down("board-1")
    (world.at("board-1") / "records" / first).unlink()
    world.up("board-1")
    answer = world.look()
    world.says(answer, 3, f"board-1: {first}: the record is gone from the machine, and its copy here has no state after: it stays "
               "until the line has run again",
               "board-1: its queue does not run, and of the 2 lines of its list 2 are still to run: ",
               without=(": no state after: write it",))  # which would make a new record
    world.expect("its entries are not to be added, since they run with it", not world.again(answer))
    world.cut("board-1", "no way")
    world.says(world.look(), 3, "board-1: does not answer: ", without=(": no state after: write it",))  # nor while it is away
    world.cut("board-1")
    world.says(world.start("board-1"), 0, f"{first} starts")
    world.until_runs("board-1", first)
    begun = re.search(r"\S+Z", world.record("board-1", first))[0]
    world.says(world.look(), 1, "nothing is to be done; the check goes on", f"board-1: {first} runs since {begun}, ",
               f"board-1: {first}: the record on the machine lacks lines that its copy here holds: the copy stays until ")
    world.says(world.machines_py("replace", "board-1", first), 3, f"board-1: the copy of {first} is not replaced yet: ")
    world.until_idle()
    printed = (world.at("board-1") / "output" / first).read_text(encoding="utf-8")
    world.expect("what both runs printed is there", printed.count(" command: ") == 2)
    world.says(world.look(), 3, f"put it in the place of the copy: replace board-1 {first}")
    world.says(world.machines_py("replace", "board-1", first), 0, f"board-1: {first} is replaced; the old copy is ")
    world.expect("both lines have run", [world.times("board-1", record) for record in (first, second)] == [1, 1])
    world.finish()


@trial
def _records_that_cannot_be_read(world: World) -> None:
    """A machine whose records cannot be read stops, and the look says of which machine they are, with an exit code of its own."""
    world.machines(pc=1, board_1=2, board_2=1)
    world.start()
    first, second = world.records("board-1")
    world.until_runs("board-1", first)
    world.on("board-1", f"echo {shlex.quote(UNREADABLE)} >> {world.check / 'records' / first}")
    world.until_idle()
    world.expect("the second part has not run", not world.times("board-1", second))
    unread = f"the records cannot be read: cannot read the records: ValueError('{UNREADABLE}')"
    world.says(world.look(), 4, f"board-1: {unread}", "exit code 4: records cannot be read",
               without=(f"board-2: {unread}", f"pc: {unread}"))
    readings = world.at("board-1") / "readings"
    world.says(world.start("--dealt-with", "board-1"), 3, f"board-1: refused: {unread}")
    (readings / "0001.txt").unlink()  # that of the queue, as somebody does whose disk is full
    world.says(world.start("--dealt-with", "board-1"), 3, f"board-1: refused: {unread}")
    kept = sorted(readings.glob("*.txt"))
    world.expect(f"the reading of each start is kept, in the place of no other: {[path.name for path in kept]}",
                 kept == [readings / "0002.txt", readings / "0003.txt"]
                 and all(UNREADABLE in path.read_text(encoding="utf-8") for path in kept))
    world.on("board-1", f"sed -i '/^{UNREADABLE}$/d' {world.check / 'records' / first}")
    world.on("pc", f"rm {world.check / 'gathered/board-1' / first}")
    world.says(world.start("board-1"), 0, f"{second} starts")
    world.until_idle()
    copy = world.check / "gathered/board-2/by-hand.txt"
    world.on("pc", f"echo {shlex.quote(UNREADABLE)} > {copy}")
    world.says(world.look(), 4, f"board-2: {unread}", without=(f"board-1: {unread}", f"pc: {unread}"))
    world.gone("board-2")
    world.says(world.machines_py("dealt", "board-2"), 3, "board-2: the last look told nothing of it that this word is for")
    world.says(world.look(), 4, f"board-2: {unread}")
    world.on("pc", f"rm {copy}")
    world.finish()


@trial
def _refused_with_the_second_environment(world: World) -> None:
    """A refused start with pytest-xdist 3.8.0 is named until its arguments have run with that version, not with 3.9.0; and the
    command for the --state form of such a run has the Python of its environment."""
    world.machines(pc=2, board_1=1, second=True)
    word = "skips count as failures"
    world.write("pc", shlex.join(["early.txt", "env-xdist-3.8.0", "--workers", "3", word]), *world.lists()["pc"])
    world.on("pc", "touch /tmp/pytest.ini")
    world.start()
    world.until_idle()
    named = "pc: early.txt: its record holds no run that started its check: write a further line"
    answer = world.look()
    world.says(answer, 3, named)
    world.expect("the command that it gives as an example has the environment and the arguments",
                 world.to_add(answer) == [["add", "pc", "early-again.txt", "env-xdist-3.8.0", "--workers", "3", word]])
    world.on("pc", "rm /tmp/pytest.ini")
    world.add("pc", "with-3.9.0.txt", word)
    world.says(world.start("--dealt-with", "pc"), 0, " starts")
    world.until_idle()
    world.expect("the same arguments have run with 3.9.0", world.times("pc", "with-3.9.0.txt") == 1)
    world.says(world.look(), 3, named)
    world.add("pc", "early-again.txt", word, environment="env-xdist-3.8.0")
    world.says(world.start("--dealt-with", "pc"), 0, "early-again.txt starts")
    world.until_idle()
    answer = world.last_look()
    world.says(answer, 0, without=("early.txt: its record holds no run",))
    found = world.with_the_lowest(answer)
    world.expect(f"both lines of that environment ran with 3.8.0: {found}",
                 sorted(found) == ["pc:early-again.txt", "pc:xdist-3.8.0-1.txt"])
    world.add("pc", "cut.txt", word, environment="env-xdist-3.8.0")
    world.start("pc")
    world.until_runs("pc", "cut.txt", "| ok ")
    world.down("pc")
    world.up("pc")
    answer = world.look()
    world.says(answer, 3, f"{world.check}/env-xdist-3.8.0/bin/python tests/mutation_part.py {world.check}/records/cut.txt --state ")
    world.by_the_look("pc", answer)
    world.asks(world.look(), "pc: cut.txt #1 (")  # and no other Python
    world.add("pc", "cut-again.txt", word, environment="env-xdist-3.8.0")
    world.says(world.start("--dealt-with", "pc"), 0, "cut-again.txt starts")
    world.until_idle()
    world.finish()


@trial
def _marked(world: World) -> None:
    """A part more than half of whose entries have a mark is told, not one with fewer nor a run by name, until a start or the word
    of the user.  By hand but for a part with a load."""
    world.machines(pc=1, board_1=0, second=True)
    record, _ = world.records("pc")
    many = ("more than half of its entries have a line marked DOES NOT COUNT: stop this machine (stop pc) and report it to the "
            "user; start it after that, or, when its list has nothing left, give dealt pc")

    def told(record: str) -> str:
        """What is told of the run that the record holds now."""
        return f"{record} ({world.record('pc', record)[:20]}): {many}"

    world.start()
    world.until_runs("pc", record, "| ok ")
    world.load("pc", 20)
    world.until_runs("pc", record, "DOES NOT COUNT")
    world.load("pc", 1)
    world.until_idle()
    marks = world.record("pc", record).count("DOES NOT COUNT")
    answer = world.look()
    world.says(answer, 3, "its line of ", " does not count: ", without=(many,))
    names = world.again(answer, slow=False)
    world.expect(f"the first entry is marked, and at most the next one with it: {marks}; they run again by name",
                 0 < marks < 3 and len(names) == marks)
    world.add("pc", "with-3.8.0.txt", *names, environment="env-xdist-3.8.0")
    world.expect("a line with pytest-xdist 3.8.0 is not the one that they wait for",
                 world.again(world.look(), slow=False) == names)
    trials = _script("records_trials")
    marked = dict.fromkeys(trials.ENTRIES, trials.Line(marked=True, seconds=0))  # each later than the start of the queue
    for name, arguments, lines in (
        ("marked", ["--part", "1/1"], marked),
        ("fewer", ["--part", "1/1"], {entry: marked[entry] for entry in trials.ENTRIES[1:3]}),
        ("half", ["--part", "1/2"], {entry: marked[entry] for entry in trials.ENTRIES[:1]}),  # of two entries
        ("by-name", ["--part", "1/1", ENTRIES[3]], marked),  # as one runs alone whose name is part of another's
    ):
        world.says(world.machines_py("add", "pc", f"{name}.txt", "env", *arguments), 0)
        world.lay("pc", f"{name}.txt", ago=10, lines=lines)
    world.add("board-1", "other.txt", "--part", "1/2")
    answer = world.look()
    world.says(answer, 3, f"pc: {told('marked.txt')}")
    world.expect("no other is told", answer.text.count(many) == 1)
    stopped = dict(re.findall(r"^  (\S+): its queue does not run, (.*)$", answer.text, re.M))
    waits = ": start it once what is reported to the user is dealt with"
    world.expect(f"its queue waits for the user, and that of the other machine does not: {stopped}",
                 {name: text.endswith(waits) for name, text in stopped.items()} == {"pc": True, "board-1": False})
    world.lay("board-1", ago=5)
    world.environment("pc", NARROW_SLEEP="20")
    world.says(world.start("pc"), 0, "with-3.8.0.txt starts")
    world.says(world.look(), 3, without=(many,))
    world.says(world.machines_py("add", "pc", "marked-now.txt", "env", "--part", "1/1"), 0)
    world.lay("pc", "marked-now.txt", ago=10, lines=marked)
    world.says(world.look(), 3, f"pc: {told('marked-now.txt')}")
    time.sleep(2)  # the marks have the time at which they were laid, and this start is a later one
    world.says(world.start("pc"), 0, "pc: runs already, with-3.8.0.txt at this moment", without=("taken back",))
    world.says(world.look(), 3, f"pc: {told('marked-now.txt')}")  # that start changed nothing
    world.machines_py("stop", "pc")
    world.says(world.start("pc"), 0, "pc: runs already, with-3.8.0.txt at this moment; the command to stop is taken back")
    answer = world.look()
    world.says(answer, 3, without=(many,))
    world.until_idle()
    world.environment("pc")
    world.add("pc", "by-name-1.txt", *world.again(answer, slow=False))
    world.says(world.start("pc"), 0)
    world.until_idle()
    world.says(world.machines_py("add", "pc", "marked-last.txt", "env", "--part", "1/1"), 0)
    now = time.time()
    world.lay("pc", "marked-last.txt", ago=20, lines=marked)
    world.add("pc", "by-name-2.txt", *trials.ENTRIES)
    world.lay("pc", "by-name-2.txt", ago=5)
    world.asks(world.look(), f"pc: {told('marked-last.txt')}")
    world.says(world.machines_py("dealt", "pc"), 0, f"pc: dealt with: {told('marked-last.txt')}")
    world.says(world.look(), 0)
    (world.at("pc") / "records/marked-last.txt").unlink()  # its line runs again, and the word was not for this run
    world.lay("pc", "marked-last.txt", ago=time.time() - now + 10, lines=marked)
    world.asks(world.look(), f"pc: {told('marked-last.txt')}")
    world.says(world.machines_py("dealt", "pc"), 0, f"pc: dealt with: {told('marked-last.txt')}")
    world.finish()


@trial
def _survivor_and_control(world: World) -> None:
    """A survivor stops nothing and runs again by name; a control that failed stops its machine until its part has run again."""
    world.machines(pc=2, board_1=2, board_2=1, second=True)
    survives = next(name for name, lines in world.lists().items() if any(line.endswith(" --part 1/5") for line in lines))
    fails = next(name for name in ("board-1", "board-2") if name != survives)
    world.environment(survives, TRIAL_SURVIVES="1")
    world.environment(fails, TRIAL_FAILS="1")
    world.start()
    world.add(survives, "after-it.txt", "skips count as failures")
    world.until_idle()
    world.expect(f"the list of {survives} has run to its end", world.times(survives, "after-it.txt") == 1
                 and "| SURVIVED" in world.record(survives, "part-1-of-5.txt"))
    failed, *rest = world.records(fails)
    world.expect(f"that of {fails} stopped after the first part", not any(world.times(fails, record) for record in rest))
    answer = world.look()
    world.says(answer, 3, f"{fails}: {failed} #1", "no line of it counts; find the cause and run the part again",
               f"  runs again by name: 1 {OWN!r}: its line of ", "is SURVIVED: with 3.9.0 and 3.8.0, alone",
               without=("Something is to be reported to the user",))
    world.environment(survives)
    world.environment(fails)
    world.add(fails, "control-again.txt", *world.arguments(fails, failed))
    world.says(world.start("--dealt-with", fails), 0, " starts")
    world.add("pc", "survivor.txt", OWN)
    answer = world.look()
    world.says(answer, 3, "[in the list: pc:survivor.txt]", f"{NEEDS_THE_LOWEST}: 1 {OWN!r}: ")
    lowest, = world.to_add(answer)
    world.expect(f"the command that it gives as an example: {lowest}",
                 lowest == ["add", "pc", "xdist-3.8.0-2.txt", "env-xdist-3.8.0", "--part", "1/1", OWN])
    world.says(world.machines_py(*lowest), 0)
    answer = world.look()
    world.says(answer, (1, 3), "[in the list: pc:survivor.txt]", without=(NEEDS_THE_LOWEST,))
    world.expect("the survivor is not to be added any more", OWN not in world.again(answer))
    world.start("pc")
    world.until_idle()
    answer = world.last_look()
    world.says(answer, 1, "nothing is to be done; the check has not passed",
               "report it to the user; it stops nothing: REPORTED, no verdict, decided by the user: 1 ",
               without=("find the cause",))
    world.expect("it was killed with both versions", "pc:xdist-3.8.0-2.txt" in world.with_the_lowest(answer) and all(
        "| killed " in world.record("pc", f"{record}.txt") for record in ("survivor", "xdist-3.8.0-2")))


@trial
def _gone_during_a_part(world: World) -> None:
    """A board that is gone for good during a part: a survivor in it is told, and its entries go to the PC by their names."""
    world.machines(pc=0, board_1=1)
    world.environment("board-1", TRIAL_SURVIVES="1")
    world.start()
    record, = world.records("board-1")
    world.until("the lines of two entries are whole", lambda: world.record("board-1", record).count(" this run: ") == 3)
    world.look()
    world.cut("board-1", "no way")
    world.says(world.look(), 3, "board-1: does not answer: ", without=("goes into the list",))
    world.gone("board-1")
    answer = world.look()
    names, (lines, killed) = world.again(answer), world.moved(answer)
    world.says(answer, 3, "board-1: is gone for good; 1 of 1 lines of its list have a record",
               f"board-1: {record} has no state after, so this line does not count: report it to the user: ", "| SURVIVED",
               ": no state after, and none can be written, since the machine is gone",
               without=("--state 'after the part was cut off'", "does not answer"))
    world.expect(f"its five entries run again by their names, each told once: {names}, {killed}, {lines}", killed == [ENTRIES[0]]
                 and len(names) == 4 and ENTRIES[0] not in names and not lines)
    world.says(world.start("board-1"), 2, "FILE says that this machine is gone for good: board-1")
    world.add("pc", "by-name-1.txt", *names, *killed)
    answer = world.look()
    world.expect("none is to be added any more", answer.code == 3 and not world.again(answer) and not any(world.moved(answer)))
    world.says(world.machines_py("dealt", "board-1"), 0, "board-1: dealt with: ", "| SURVIVED")
    world.says(world.start(), 0, "by-name-1.txt starts", without=("board-1",))
    world.until_idle("pc")
    world.finish()


@trial
def _gone_with_the_rest_of_its_list(world: World) -> None:
    """Of machines that are gone for good the lines go to the PC that were refused or have a control that failed in any way."""
    world.machines(pc=0, board_1=1, board_2=1, board_3=1, board_4=1, board_5=1)
    boards = [name for name in world.keys if name not in ("pc", "board-5")]
    record = {name: world.records(name)[0] for name in boards}
    world.environment("board-1", TRIAL_FAILS="1")
    for name in "board-2", "board-5":
        world.on(name, "touch /tmp/pytest.ini")
    world.environment("board-3", NARROW_SLEEP="20")
    world.start()
    world.until_runs("board-3", record["board-3"], "| part ")
    world.on("board-3", "kill -KILL $(pgrep -f '[t]ests/mutation_check.py')")  # its control has no line
    world.until_idle()
    tests = world.made["tests"]  # and that of board-4 lacks a test, as when one was skipped
    world.on("board-4", f"sed -i 's/: {tests} tests passed/: {tests - 1} tests passed/' {world.check}/records/{record['board-4']}")
    world.on("board-5", "rm /tmp/pytest.ini")  # that of board-5 runs again there, and goes to no other
    world.look()
    world.add("board-5", "again.txt", *world.arguments("board-5", world.records("board-5")[0]))
    world.says(world.start("--dealt-with", "board-5"), 0, "again.txt starts")
    world.until_idle()
    world.look()
    for name in (*boards, "board-5"):
        world.gone(name)
    answer = world.look()
    lines = world.moved(answer)[0]
    world.expect(f"the line of each: {lines}", sorted(lines) == sorted(world.lists()[name][0] for name in boards))
    world.expect("nothing is to be done for board-5", not any(text.startswith("board-5: ") for text in world.to_be_done(answer)))
    for line in lines:
        world.says(world.machines_py("add", "pc", *shlex.split(line)), 0, "pc: is in the list")
    world.says(world.look(), 3, without=("goes into the list",))
    for name in boards:
        world.says(world.machines_py("dealt", name), 0, f"{name}: dealt with: ")
    world.says(world.start(), 0, " starts")
    world.until_idle("pc")
    world.finish()


@trial
def _gone_before_a_look(world: World) -> None:
    """A board that is gone before the first start, and one that is gone before a look reached it: every part goes to the PC."""
    world.machines(pc=1, board_1=2, board_2=1)
    world.gone("board-1")
    world.says(world.start(), 0, "pc: ", "board-2: ", without=("board-1",))
    world.gone("board-2")
    answer = world.look()
    lines, names = world.moved(answer)
    world.says(answer, 3, "board-1: is gone for good; 0 of 2 lines of its list have a record", without=("no look has reached it",))
    world.expect(f"every line of the two: {lines}",
                 sorted(lines) == sorted(world.lists()["board-1"] + world.lists()["board-2"]) and not names)
    for line in lines:
        world.says(world.machines_py("add", "pc", *shlex.split(line)), 0, "pc: is in the list")
    world.says(world.start(), 0, "pc: ")
    world.until_idle("pc")
    world.start()  # the queue may have ended before the lines were in the list
    world.until_idle("pc")
    world.finish()


@trial
def _gone_one_after_another(world: World) -> None:
    """What went from a board that is gone to another one goes to the PC when that is gone as well, each once, but not what ran
    there."""
    world.machines(pc=1, board_1=3, board_2=1)
    world.start()
    first, second, third = world.records("board-1")
    world.until_runs("board-1", first, "| ok ")
    world.look()
    world.gone("board-1")
    answer = world.look()
    (lines, moved), names = world.moved(answer), world.again(answer)
    world.expect(f"the lines that did not run, and the entries of the other by their names, once: {lines}, {names}, {moved}",
                 [line.split()[0] for line in lines] == [second, third] and names and not moved)
    world.says(world.machines_py("add", "board-2", *shlex.split(lines[0])), 0, "board-2: is in the list")  # this one runs there
    world.add("board-2", "by-name-1.txt", *names)
    world.says(world.machines_py("add", "board-2", *shlex.split(lines[1])), 0, "board-2: is in the list")
    world.add("board-2", "more.txt", "skips count")  # and this one stands nowhere else
    world.says(world.look(), 3, without=("goes into the list",))
    world.start("board-2")
    world.until_runs("board-2", "by-name-1.txt", "| ok ")
    world.look()
    world.gone("board-2")
    lines = sorted([lines[1], "more.txt env 'skips count'"])
    answer = world.look()
    (moved, by_name), again = world.moved(answer), world.again(answer)
    world.expect(f"what has not run on the second goes to the PC now, each named once: {moved}, {again}, {by_name}",
                 sorted(moved) == lines and again == names and not by_name)
    world.add("pc", "by-name-1.txt", *names)
    for line in lines:
        world.says(world.machines_py("add", "pc", *shlex.split(line)), 0, "pc: is in the list")
    for name in ("board-1", "board-2"):
        world.says(world.machines_py("dealt", name), 0, f"{name}: dealt with: ")
    world.start("pc")
    world.until_idle("pc")
    world.finish()


@trial
def _wrong_lines(world: World) -> None:
    """A line of a list that is not understood, and a name that stands there twice, stop the machine and are told."""
    world.machines(pc=1, board_1=2)
    file = world.at("board-1") / "list.txt"
    right = [f"commit {world.made['commit']}", *world.lists()["board-1"]]
    first, second = world.records("board-1")
    world.says(world.machines_py("add", "board-1", "by-name-1.txt", "env", "skips count"), 3,
               "board-1: could not do it: it has no list yet: start it first")
    for wrong, told in (
        ("by-name-1.txt env 'skips count", "a line of its list is not understood: by-name-1.txt env 'skips count"),
        ("by-name-1.txt no-such-env 'skips count'", "a line of its list is not understood: by-name-1.txt no-such-env"),
        ("by-name-1 env 'skips count'", "a line of its list is not understood: by-name-1 env"),  # nobody would read its record
        ("by-name-1.txt env", "a line of its list is not understood: by-name-1.txt env"),
        (f"{first} env 'skips count'", f"a record name stands twice in its list: {first}"),
    ):
        file.write_text("\n".join([*right, wrong, ""]), encoding="utf-8")
        world.says(world.start("board-1"), 3, f"board-1: refused: {told}")
        world.says(world.look(), 3, f"board-1: {told}")
        world.expect("nothing has run", not world.times("board-1", first))
    file.write_text("\n".join([*right, ""]), encoding="utf-8")
    world.says(world.start(), 0, f"{first} starts")
    for words, told in (
        ([second, "env", "skips count"], f"the name of the record is taken: {second}"),
        (["by-name-1.txt", "no-such-env", "skips count"], "the line is not understood: "),
        (["by-name-1", "env", "skips count"], "the line is not understood: "),
        (["by-name-1.txt", "env", "skips\ncount"], "the line has a character that no record can hold: "),
        (["by-name-1.txt", "env", "skips\tcount"], "the line has a character that no record can hold: "),
    ):
        before = file.read_bytes()
        world.says(world.machines_py("add", "board-1", *words), 3, told)
        world.expect("the list is as it was", file.read_bytes() == before)
    with open(file, "a", encoding="utf-8") as text:
        text.write("a line\n")
    world.until_idle()
    world.expect("the second part has not run", not world.times("board-1", second))
    world.says(world.look(), 3, "stopped: a line of its list is not understood: a line")
    file.write_text("\n".join(right), encoding="utf-8")  # without the end of its last line, as an editor can leave it
    world.add("board-1", "by-name-1.txt", "skips count")
    world.expect("the further line stands by itself",
                 file.read_text(encoding="utf-8").splitlines() == [*right, "by-name-1.txt env 'skips count'"])
    world.says(world.start("board-1"), 0, f"{second} starts")
    world.until_idle()
    world.finish()


@trial
def _wrong_file(world: World) -> None:
    """A FILE that is not right, and a command that is not understood, start nothing on any machine."""
    world.machines(pc=1, board_1=1)
    text = world.file().read_text(encoding="utf-8")
    pc, board = text.index("[machine.pc]"), text.index("[machine.board-1]")
    file = world.directory / "wrong.toml"
    path = "check has to be an absolute path that does not lie below /tmp"
    numbers = "commit has to be a whole hash, and tests and parts numbers from 1 on"
    first = "the first machine has to be the PC, the only one without ssh"
    values = "workers and quiet have to be more than 0, share 0 or more, and ssh a command"
    second = "the PC has a second, also an empty one, and no other machine has one"
    name = "a machine has a name of letters, digits, _ and -, and a table: one has not"
    for what, wrong, told in (
        ("no TOML", text + "=", "FILE is no TOML: at line "),
        ("an address that stands twice", text + 2 * '[machine."192.0.2.9"]\n', "FILE is no TOML: at line "),
        ("an unknown key", "more = 1\n" + text, "not understood: more"),
        ("an address in place of a key", '"192.0.2.9" = 1\n' + text, "not understood: a key that is no word"),
        ("an unknown key of a machine", text + "more = 1\n", "board-1: not understood: more"),
        ("a check below /tmp", text.replace(f'"{world.check}"', '"/tmp/check"'), path),
        ("a check that is no whole path", text.replace(f'"{world.check}"', '"check"'), path),
        ("a commit that is cut", text.replace(world.made["commit"], world.made["commit"][:12]), numbers),
        ("no tests", text.replace(f"tests = {world.made['tests']}", "tests = 0"), numbers),
        ("no parts", text.replace("parts = 2", "parts = 0").replace("share = 1", "share = 0"), numbers),
        ("shares that are not all parts", text.replace("parts = 2", "parts = 3"),
         "the shares of the machines are not the parts of the check together"),
        ("a board before the PC", text[:pc] + text[board:] + "\n" + text[pc:board], first),
        ("two machines without ssh", re.sub("ssh = .*", 'second = ""', text), first),
        ("no machine", text[:pc] + "[machine]\n", "the shares of the machines are not the parts of the check together"),
        ("a PC that is gone", text.replace("workers = 3", "workers = 3\ngone = true"), "the PC is not gone"),
        ("a number that is none", text.replace("workers = 3", "workers = true"), "pc: workers is missing or is no number"),
        ("no workers", text.replace("workers = 4", "workers = 0"), f"board-1: {values}"),
        ("less than no part", text.replace("share = 1", "share = 3", 1).replace("share = 1", "share = -1"), f"board-1: {values}"),
        ("no time after which a part is told", text.replace("quiet = 30", "quiet = 0", 1), f"pc: {values}"),
        ("a time that is none", text.replace("quiet = 30", "quiet = nan", 1), f"pc: {values}"),
        ("a command of ssh that is none", re.sub("ssh = .*", 'ssh = ""', text), f"board-1: {values}"),
        ("two machines behind one command of ssh", text + "\n" + text[board:].replace("board-1", "board-2").replace(
            "share = 1", "share = 0"), "two machines have the same command of ssh"),
        ("a PC that names no second environment", text.replace('second = ""\n', ""), f"pc: {second}"),
        ("a board with a second environment", text + 'second = "env"\n', f"board-1: {second}"),
        ("no entry for the second environment", text.replace('second = ""', 'second = "env-xdist-3.8.0"\nentries = []'),
         "pc: entries names one or more"),
        ("an address in place of a name", text.replace("[machine.board-1]", '[machine."192.0.2.9"]'), name),
        *((f"a machine with the name {other}", text.replace("board-1", other), f"a machine is not called {other}: ")
          for other in ("replaced", "lock")),
        ("an option with which no line counts", text.replace("--nice 2", "--nice 2 --start-anyway"),
         "pc: options takes --nice and --cores alone"),
        ("a niceness that is none", text.replace("--nice 2", "--nice low"), "pc: "),
    ):
        file.write_text(wrong, encoding="utf-8")
        answer = world.machines_py("start", file=file)
        world.says(answer, 2, "Usage", without=("Traceback",))
        world.expect(f"{what} is refused, and why: {answer.text.splitlines()[0]}", answer.text.startswith(told) and wrong != text)
    world.says(world.machines_py("start", file=world.directory / "none.toml"), 2, "Usage")
    for words in (["go"], ["start", "192.0.2.9"], ["start", "--dealt-with"], ["start", "--dealt-with", "pc", "board-1"],
                  ["look", "now"], *(["look", "--wait", minutes] for minutes in ("101", "0", "x", "nan")),
                  ["add", "pc", "x.txt", "env"], ["dealt"], ["replace", "pc"]):
        world.says(world.machines_py(*words), 2, "Usage")
    world.expect("nothing was written on a machine", not any(
        (world.at(name) / what).exists() for name in world.keys for what in ("list.txt", "queue.log", "gathered")))
    file.write_text(text.replace('second = ""', 'second = "env-xdist-3.8.0"\nentries = ["no such entry"]'), encoding="utf-8")
    world.says(world.machines_py("start", file=file), 3, "pc: the list has not one entry with this name: no such entry")
    world.expect("nothing was started", not any((world.at(name) / "list.txt").exists() for name in world.keys))


@trial
def _waits(world: World) -> None:
    """A look that waits answers at once when it has something new to tell or nothing runs, and else only at its end.

    New is what was not told before it began, whatever another look tells while it waits.
    """
    world.machines(pc=1, board_1=3)

    def wait(minutes: str) -> tuple[Answer, float]:
        begin = time.monotonic()
        return world.look("--wait", minutes), time.monotonic() - begin

    world.on("board-1", "touch /tmp/pytest.ini")
    world.start()
    world.until_idle()
    answer, seconds = wait("5")
    world.says(answer, 3, "board-1: its queue does not run")
    world.expect(f"it told at once of the queue that had stopped before: {seconds:.0f} s", seconds < 45)
    answer, seconds = wait("5")
    world.says(answer, 3, "board-1: its queue does not run")
    world.expect(f"nothing was new, but nothing runs that could bring something new: {seconds:.0f} s", seconds < 45)
    world.on("board-1", "rm /tmp/pytest.ini")
    first, second, third = world.records("board-1")
    world.environment("board-1", NARROW_SLEEP="25")
    world.start("--dealt-with", "board-1")
    world.until_runs("board-1", second)
    begin = time.monotonic()
    answer, seconds = world.with_other({"LONGEST_WAIT": 1}, "look", "--wait"), time.monotonic() - begin
    world.says(answer, 3, f"board-1: {second} runs since ")
    world.expect(f"it waited as long as it may, since nothing was new: {seconds:.0f} s", 59 < seconds < 100)
    with ThreadPoolExecutor(1) as pool:
        told = pool.submit(wait, "5")
        time.sleep(10)
        world.on("board-1", "touch /tmp/tox.ini")
        answer, seconds = told.result()
    world.says(answer, 3, "stopped: something was to be dealt with (at ", "/tmp/tox.ini")
    world.expect(f"it told of the queue that stopped while it waited, before its end: {seconds:.0f} s", 10 < seconds < 240)
    world.cut("board-1", "no way")
    with ThreadPoolExecutor(1) as pool:
        told = pool.submit(wait, "5")
        time.sleep(20)  # after its first look, and before its second one
        world.says(world.look(), 3, "board-1: does not answer: ")
        answer, seconds = told.result()
    world.says(answer, 3, "board-1: does not answer: ")
    world.expect("it told of the machine that does not answer in its second look, though another look had told it meanwhile: "
                 f"{seconds:.0f} s", 55 < seconds < 120)


@trial
def _real_ssh(world: World) -> None:
    """What the real ssh says of a closed port is not passed on."""
    world.machines(pc=1, board_1=0)
    for number, address in enumerate(("root@127.0.0.1", "ssh://root@localhost:1"), 2):
        port = "" if ":1" in address else "-p 1 "
        world.keys[f"board-{number}"] = {"options": "", "workers": 4, "share": 0, "quiet": 30,
                                         "ssh": f"ssh -F none -o BatchMode=yes -o ConnectTimeout=10 {port}{address}"}
    world.file()
    lost = "does not answer: exit code 255: ssh could not reach it, or lost it"
    for words in ["start"], ["look"], ["stop"], ["add", "board-2", "x.txt", "env", "x"]:
        answer = world.machines_py(*words)
        world.says(answer, 3, f"board-2: {lost}", without=("127.0.0.1", "localhost", "root@", "port 1", "refused"))
    world.expect("nothing was started", world.runs("pc") == (False, []))


@trial
def _failures(world: World) -> None:
    """A failure of the script has an exit code of its own, and prints the place and no address."""
    world.machines(pc=1, board_1=1)
    state = world.at("pc") / "gathered/state.json"
    code = world.on("pc", f"cd {world.check / 'clone'} && {world.check}/env/bin/python -B tests/mutation_machines.py "
                    f"{world.directory / 'machines.toml'} look > /dev/full; echo $?")
    world.expect(f"a look that could print nothing ends with 5, and has told nothing: {code.strip()}",
                 code == "5\n" and json.loads(state.read_text(encoding="utf-8"))["told"] == [])
    world.look()
    kept = state.read_text(encoding="utf-8")
    state.write_text(kept[:-20], encoding="utf-8")
    world.says(world.look(), 5, "tests/mutation_machines.py failed: JSONDecodeError, in line ", without=("Traceback",))
    state.write_text(kept.replace(world.made["commit"], "1" * 40, 1), encoding="utf-8")
    for words in ["start"], ["look"]:
        world.says(world.machines_py(*words), 3, f"/gathered is that of a check of another commit, {'1' * 40}: each check gets a "
                   "directory of its own")
    state.write_text(kept, encoding="utf-8")
    world.on("pc", f"cd {world.check} && mv gathered away && touch gathered")
    world.says(world.start(), 5, "tests/mutation_machines.py failed: FileExistsError: File exists, in line ",
               without=("Traceback",))
    world.on("pc", f"cd {world.check} && rm gathered && mv away gathered")
    world.on("board-1", f"mv {world.check}/env {world.check}/away")
    world.says(world.look(), 3, "board-1: does not answer: exit code 127: its answer is none")
    world.on("board-1", f"mv {world.check}/away {world.check}/env")
    world.on("pc", f"git -C {world.check / 'clone'} checkout -q HEAD~1")
    world.says(world.start(), 3, "the clone of this machine is not at the commit of the check: ")
    world.on("pc", f"git -C {world.check / 'clone'} checkout -q - && mv {world.check}/clone/.git {world.check}/git")
    world.says(world.start(), 3, "the clone of this machine is not at the commit of the check: fatal: not a git repository")
    world.on("pc", f"mv {world.check}/git {world.check}/clone/.git")
    address = world.keys["board-1"]["ssh"].split()[-1]
    said = world.on("pc", f"cd {world.check / 'clone'} && {world.check}/env/bin/python -B -c 'import sys; "
                    "from pathlib import Path; sys.path.insert(0, \"tests\"); import mutation_machines as script; "
                    f"script._say(script.Check(Path(\"{world.directory}/machines.toml\")), "
                    f"\"{address}, root and none in /root/{address}/x\")'")
    world.expect(f"the guard of the output takes the address of a machine out, and no other word: {said}",
                 said == f"board-1, root and none in /root/{address}/x\n")
    world.says(world.start(), 0, "pc: ", "board-1: ")
    world.until_idle()
    world.finish()

@trial
def _signal_before_a_part(world: World) -> None:
    """A signal that reaches a queue right before it starts a part ends that part, and a start waits for the end of a queue that
    got one."""
    world.machines(pc=0, board_1=2)
    first, second = world.records("board-1")
    output, log = world.check / "output" / first, world.at("board-1") / "queue.log"
    end = "kill -s TERM -- -$(ps -o pgid= -p $(pgrep -f '[m]utation_machines.py --here queue') | tr -d ' ')"
    world.on("board-1", f"mkdir {output.parent} && mkfifo {output}")  # the queue waits here for a reader, before the part
    world.says(world.start(), 0, f"{first} starts")
    world.on("board-1", end)
    world.until("the queue has got the signal", lambda: "signal 15" in log.read_text(encoding="utf-8"))
    world.expect("no part runs yet", world.runs("board-1") == (True, []))
    # A reader, under another name: the queue reads the file when the part has ended.
    world.on("board-1", f"mv {output} {output}.pipe && touch {output} && cat {output}.pipe > /dev/null")
    world.until_idle()
    world.expect("neither part has run its control", not any(
        "| ok " in path.read_text(encoding="utf-8") for path in (world.at("board-1") / "records").glob("*.txt")))
    world.says(world.look(), 3, "stopped: ended by signal 15")
    world.on("board-1", f"rm {output} {output}.pipe && rm -f {world.check}/records/*.txt")
    world.on("board-1", f"cd {world.check / 'clone'} && {SLOW_STATE}")
    world.says(world.start(), 0, f"{first} starts")
    world.until_runs("board-1", first, "| ok ")
    world.on("board-1", end)  # its part writes its state after for 25 seconds
    world.expect("the queue runs on", world.runs("board-1") == (True, [first]))
    answer = world.start()
    world.says(answer, 3, "board-1: refused: to be dealt with: ", without=("runs already",))
    world.expect("the first queue has ended before", world.runs("board-1") == (False, []))
    world.on("board-1", f"cd {world.check / 'clone'} && {BACK}")
    answer = world.look()
    left = sorted({*re.findall(r"a directory of a check, (/tmp/[^\s:]+)", answer.text)})
    world.on("board-1", f"rm -r {' '.join(left)}")
    world.add("board-1", "by-name-1.txt", *world.again(answer))
    world.says(world.start("--dealt-with", "board-1"), 0, f"{second} starts")
    world.until_idle()
    world.finish()


@trial
def _second_start(world: World) -> None:
    """A start whose answer was lost goes on on its machine: the next one finds its queue, and says so."""
    world.machines(pc=0, board_1=2)
    world.by_hand()
    first, second = world.records("board-1")
    world.lay("board-1", first)
    world.on("board-1", f"cd {world.check / 'clone'} && {_slow(15)}")  # each of the two reads the records before its queue
    world.cut("board-1", "start")
    world.says(world.start(), 3, "board-1: does not answer: exit code 255: ssh could not reach it, or lost it")
    world.cut("board-1")
    world.says(world.start(), 0, "board-1: runs already: another start came before this one")
    world.until_idle()
    world.expect("the second part has run once", world.times("board-1", second) == 1)
    world.finish()


@trial
def _something_left_at_the_end(world: World) -> None:
    """What the last part of a machine leaves is named until a start with the word, though no line of its list is left."""
    world.machines(pc=0, board_1=1)
    world.start()
    record, = world.records("board-1")
    world.until_runs("board-1", record, "| ok ")
    world.on("board-1", "mkdir -p /tmp/left/control")
    world.until_idle()
    world.says(world.look(), 3, "/tmp/left")
    world.on("board-1", "rmdir /tmp/left/control /tmp/left")
    world.says(world.look(), 3, "/tmp/left")
    world.says(world.machines_py("dealt", "board-1"), 3, "board-1: the last look told nothing of it that this word is for")
    world.says(world.start("board-1"), 3, "board-1: refused: to be dealt with: ")
    world.says(world.start("--dealt-with", "board-1"), 0, "ended: every line of the list has its record")
    world.finish()


# By hand: what a look makes of the records.


@trial
def _with_the_lowest_version(world: World) -> None:
    """By hand: an entry of the versions, or one with a line SURVIVED or BROKEN, is named until a run with pytest-xdist 3.8.0 has a
    line of it that counts for that, whatever word is given; one that only the five tests kill there is reported the second time."""
    world.machines(pc=1, board_1=1, second=True)
    trials = _script("records_trials")
    named = NEEDS_THE_LOWEST
    world.by_hand()
    world.lay("board-1")
    world.lay("pc", world.records("pc")[0])
    world.lay("pc", "xdist-3.8.0-1.txt", cut=True, entries=[])  # the PC went down in its last line
    answer = world.look()
    world.asks(answer, ": no state after: write it", "that was cut off: run it again with pytest-xdist 3.8.0", named, named)
    file = world.at("pc") / "records/xdist-3.8.0-1.txt"
    record = file.read_bytes()
    file.unlink()  # had the PC lost it, its line would run again by itself
    answer = world.look()
    world.asks(answer, "pc: its queue does not run, and of the 2 lines of its list 1 are still to run: ")
    world.says(answer, 3, without=("its start needs --dealt-with",))
    file.write_bytes(record)
    world.state("pc", "xdist-3.8.0-1.txt", "env-xdist-3.8.0")
    world.look()
    world.says(world.start("--dealt-with", "pc"), 0, "every line of the list has its record")

    def add(answer: Answer, *lines: dict[str, object]) -> None:
        """Follow the commands that a look gives, one that it gives twice once, and write what their runs bring."""
        commands = [*dict.fromkeys(map(tuple, world.to_add(answer)))]
        world.expect(f"a command for each, with a record of its own: {commands}",
                     len(commands) == len(lines) == len({command[2] for command in commands}))
        for command, what in zip(commands, lines):
            world.says(world.machines_py(*command), 0, "pc: is in the list")
            world.lay("pc", command[2], **what)

    both = shlex.join(world.arguments("pc", "xdist-3.8.0-1.txt"))

    def of_both(answer: Answer, record: str, *cause: str) -> None:
        """After a run that brought nothing, one further line with its arguments is the example for each of its entries."""
        world.asks(answer, *cause, *(f"{named}: {number} {entry!r}: for example: add pc {record} env-xdist-3.8.0 {both}"
                                     for number, entry in ((2, ENTRIES[0]), (4, ENTRIES[2]))))

    answer, failed = world.look(), "its control failed: no line of it counts; find the cause and run the part again"
    of_both(answer, "xdist-3.8.0-1-again.txt")
    add(answer, {"passed": False})
    answer = world.look()
    of_both(answer, "xdist-3.8.0-1-again-2.txt", failed)
    add(answer, {"lines": {ENTRIES[0]: trials.Line(marked=True), ENTRIES[2]: trials.Line(marked=True)}})
    answer = world.look()
    world.asks(answer, f"{named}: 2 {ENTRIES[0]!r}: ",
               f": 4 {ENTRIES[2]!r}: for example: add pc xdist-3.8.0-3.txt env-xdist-3.8.0 --part 1/1 ")
    add(answer, {"lines": {ENTRIES[0]: trials.Line(marked=True)}}, {"passed": False})
    answer = world.look()
    world.asks(answer, failed, named, named)
    add(answer, {}, {"after": {"tree": " M README.md"}})
    answer, differs = world.look(), "its state after differs from its state before (a tree that is not clean): no line of it counts"
    world.asks(answer, differs, f"{named}: 4 ", "Something is to be reported to the user")
    world.says(world.machines_py("dealt", "pc"), 0, f": {differs}")
    five = {"lines": {ENTRIES[2]: trials.Line(five=1)}}
    for _ in range(2):
        answer = world.look()
        world.asks(answer, f"{named}: 4 ")
        add(answer, five)
    second = f"with pytest-xdist 3.8.0 a second line meets the rule of the five tests: report it to the user: 4 {ENTRIES[2]!r}"
    world.asks(world.look(), f"pc: {second}")
    world.says(world.machines_py("dealt", "pc"), 0, f"pc: dealt with: {second}")
    answer = world.look()
    world.says(answer, 0, "DEALT WITH, by a word given", second)
    world.asks(answer)
    lines = {OWN: trials.Line("SURVIVED"), ENTRIES[1]: trials.Line("SURVIVED", marked=True), ENTRIES[3]: trials.Line("BROKEN")}
    world.says(world.machines_py("add", "pc", "again.txt", "env", "--part", "1/1", *lines), 0)
    world.lay("pc", "again.txt", lines=lines)
    answer = world.look()
    again = "runs again by name: "
    world.asks(answer, f"{again}1 {OWN!r}", f"{again}3 {ENTRIES[1]!r}", f"{again}5 {ENTRIES[3]!r}",
               f": 1 {OWN!r}", f": 3 {ENTRIES[1]!r}", f": 5 {ENTRIES[3]!r}")
    add(answer, {}, {}, {})
    answer = world.look()
    world.asks(answer, f"{again}1 {OWN!r}", f"{again}3 {ENTRIES[1]!r}", f"{again}5 {ENTRIES[3]!r}")


@trial
def _killed_with_the_versions_of_the_check_alone(world: World) -> None:
    """By hand: a line SURVIVED or BROKEN with pytest-xdist 3.8.0 is reported, each by itself, also of an entry that survived with
    the versions of the check in a line that does not count, but not where that line counts."""
    world.machines(pc=1, board_1=0, second=True)
    trials = _script("records_trials")
    stray, other, survivor = ENTRIES[0], ENTRIES[2], ENTRIES[1]
    world.by_hand()
    world.lay("pc", world.records("pc")[0], lines={
        stray: trials.Line("SURVIVED", file="/tmp/tox.ini"), other: trials.Line("BROKEN", marked=True),
        survivor: trials.Line("SURVIVED", marked=True)})
    world.lay("pc", "xdist-3.8.0-1.txt", lines={stray: trials.Line("SURVIVED", marked=True), other: trials.Line("BROKEN")})
    world.add("pc", "by-name-1.txt", stray, other, survivor)
    world.lay("pc")
    answer, alone = world.look(), "pc: with pytest-xdist 3.8.0 this entry is not killed: report it to the user: "
    world.says(answer, 3, without=("stop the other machines", "no machine starts another part"))
    world.asks(answer, f"{alone}2 SURVIVED {stray!r}, in xdist-3.8.0-1.txt #1 (", f"{NEEDS_THE_LOWEST}: 3 {survivor!r}",
               f"{alone}4 BROKEN {other!r}, in xdist-3.8.0-1.txt #1 (")
    command, = world.to_add(answer)
    world.says(world.machines_py(*command), 0, "pc: is in the list")
    world.lay("pc", command[2], lines={survivor: trials.Line("SURVIVED")})
    world.says(world.machines_py("dealt", "pc"), 0, "pc: dealt with: with pytest-xdist 3.8.0 this entry is not killed: ")
    answer = world.look()
    world.says(answer, 1, "DEALT WITH, by a word given", alone, "nothing is to be done; the check has not passed",
               "report it to the user; it stops nothing: REPORTED, no verdict, decided by the user: 3 ")
    world.asks(answer)
    world.add("pc", "lowest.txt", stray, environment="env-xdist-3.8.0")
    world.lay("pc", "lowest.txt", lines={stray: trials.Line("SURVIVED")})
    world.asks(world.look(), f"{alone}2 SURVIVED {stray!r}, in lowest.txt #1 (")  # the word was not for this one
    world.add("pc", "not-asked.txt", ENTRIES[3], environment="env-xdist-3.8.0")  # an entry for which no rule asks such a line
    world.lay("pc", "not-asked.txt", lines={ENTRIES[3]: trials.Line("BROKEN")})
    world.asks(world.look(), f"{alone}2 SURVIVED {stray!r}, in lowest.txt #1 (",
               f"{alone}5 BROKEN {ENTRIES[3]!r}, in not-asked.txt #1 (")
    asked = f"{NEEDS_THE_LOWEST}: 1 {OWN!r}: "
    world.add("pc", "another-commit.txt", OWN)
    world.lay("pc", "another-commit.txt", commit="1" * 40, lines={OWN: trials.Line("SURVIVED")})
    world.says(world.look(), 3, "\nRUNS OF ANOTHER COMMIT", without=(asked,))
    world.add("pc", "differs.txt", OWN)  # a survivor in a run no line of which counts
    world.lay("pc", "differs.txt", lines={OWN: trials.Line("SURVIVED")}, after={"tree": " M README.md"})
    world.says(world.look(), 3, f"  runs again by name: 1 {OWN!r}: ", asked)


@trial
def _check_that_does_not_pass(world: World) -> None:
    """By hand: what keeps a check from passing though nothing of it runs again is told: an entry that survives its run again as
    well, with the tests that fail under it with pytest-xdist 3.8.0, and a name that the list lacks."""
    world.machines(pc=1, board_1=0, second=True)
    trials = _script("records_trials")
    survivor = trials.ENTRIES[-1]
    survives = {"lines": {survivor: trials.Line("SURVIVED")}}
    world.by_hand()
    world.lay("pc", world.records("pc")[0], **survives)
    world.lay("pc")
    told = f"report it to the user; it stops nothing: {len(trials.ENTRIES)} {survivor!r}: SURVIVED"
    answer = world.look()
    world.asks(answer, f"runs again by name: {len(trials.ENTRIES)} {survivor!r}: ", NEEDS_THE_LOWEST)
    world.says(answer, 3, without=(told,))
    world.says(world.machines_py(*world.to_add(answer)[0]), 0, "pc: is in the list")
    world.lay("pc")
    world.add("pc", "by-name-1.txt", survivor)
    world.lay("pc", **survives)
    answer = world.look()
    world.asks(answer)
    world.says(answer, 1, f"TOLD, which stops nothing\n  {told}; with pytest-xdist 3.8.0: killed {survivor!r} (1 failing: tests/",
               ", in xdist-3.8.0-2.txt #1 (", "nothing is to be done; the check has not passed: report it to the user, with the "
               "verdicts above that keep it from that")
    record = world.at("pc") / "records/by-name-1.txt"
    record.write_text(record.read_text(encoding="utf-8").replace(survivor, "no entry"), encoding="utf-8")
    (world.at("pc") / "gathered/pc/by-name-1.txt").unlink()
    world.says(world.look(), 3, "report it to the user; it stops nothing: a line with a name that the list lacks: "
               "pc:by-name-1.txt #1", ": 'SURVIVED  no entry: ")


@trial
def _part_without_a_line_that_counts(world: World) -> None:
    """By hand: a part whose state after differs from its state before runs again as a whole, and nothing else does, though no
    line of the entries with pytest-xdist 3.8.0 counts either; once one of its entries has a line that counts, the others are
    named."""
    world.machines(pc=0, board_1=1, second=True)
    trials = _script("records_trials")
    world.by_hand()
    world.lay("pc")
    world.lay("board-1", after={"tree": " M README.md"})
    record, = world.records("board-1")
    world.asks(world.look(), f"board-1: report it to the user: {record} #1 (", "Something is to be reported to the user; ")
    world.says(world.machines_py("dealt", "board-1"), 0, "board-1: dealt with: ")
    answer = world.look()
    world.asks(answer, "no list has anything left, and no run of this part counts as one: it runs again as a whole, not by the "
                       "names of ")
    world.expect("the whole part, on its machine", world.to_add(answer) == [
        ["add", "board-1", f"{record.removesuffix('.txt')}-again.txt", "env", *world.arguments("board-1", record)]])
    world.add("board-1", "by-name-1.txt", trials.ENTRIES[0])
    world.lay("board-1")
    numbers = _script("mutation_records")._numbers([*range(2, len(trials.ENTRIES) + 1)])
    world.asks(world.look(), f"no list has anything left, and no line of these entries counts: {numbers}: ")
    world.add("board-1", "by-name-2.txt", *trials.ENTRIES[1:])
    world.lay("board-1")
    world.finish()


@trial
def _part_that_counts_for_nothing(world: World) -> None:
    """By hand: a part whose run has other versions, or is of another commit, runs again as a whole; its entries by name are not
    enough, and one of a machine that is gone goes to the PC."""
    world.machines(pc=1, board_1=3)
    world.by_hand()
    world.lay("pc")
    right, first, second = world.records("board-1")
    world.lay("board-1", right)
    world.lay("board-1", first, pip="pytest 1.0")
    world.lay("board-1", second, commit="1" * 40)
    reported = "Something is to be reported to the user; no machine starts another part by itself"
    world.asks(world.look(), f"board-1: report it to the user: {first} #1 (", reported)
    world.says(world.machines_py("dealt", "board-1"), 0, "its Python or pip list is neither that of the measure nor differs")
    missing = "no list has anything left, and no run of this part counts as one: it runs again as a whole, not by the names of its "
    answer = world.look()
    world.asks(answer, missing, missing)
    world.expect("on the same machine", world.to_add(answer) == [
        ["add", "board-1", f"{record.removesuffix('.txt')}-again.txt", "env", *world.arguments("board-1", record)]
        for record in (first, second)])
    world.add("board-1", "by-name-1.txt", *_script("records_trials").ENTRIES)
    world.lay("board-1", "by-name-1.txt")
    answer = world.look()
    world.says(answer, 3, "every name of the list has a line that counts", "\nRUNS OF ANOTHER COMMIT", f"\n  board-1:{second} #1 (")
    world.asks(answer, missing, missing)
    world.gone("board-1")
    world.add("pc", f"{first.removesuffix('.txt')}-again.txt", "skips count")  # so this name is taken
    world.lay("pc")
    answer = world.look()
    world.asks(answer, missing, missing)
    world.expect("with names that no line has", [command[2] for command in world.to_add(answer)] == [
        f"{first.removesuffix('.txt')}-again-2.txt", f"{second.removesuffix('.txt')}-again.txt"])
    for command in world.to_add(answer):
        world.says(world.machines_py(*command), 0, "pc: is in the list")
    world.asks(world.look(), "pc: its queue does not run, and of the 4 lines of its list 2 are still to run: ")
    world.lay("pc")
    world.finish()


@trial
def _word_for_one_machine(world: World) -> None:
    """By hand: a word given with a start is for all that the last look told of its machine, and for nothing of another one."""
    world.machines(pc=1, board_1=1, board_2=1)
    world.by_hand()
    world.lay("pc")
    left = "/tmp/tox.ini", "/tmp/check-1"
    for name in "board-1", "board-2":
        world.lay(name, after=dict(zip(("file", "directory"), left)))
    world.asks(world.look(), *(what for _ in ("board-1", "board-2") for what in left))
    for name in "board-1", "board-2":
        world.says(world.start(name), 3, f"{name}: refused: to be dealt with: ", *left)
        world.says(world.start("--dealt-with", name), 0, f"{name}: ", "ended: every line of the list has its record")
        world.asks(world.look(), *(left if name == "board-1" else ()))
    world.finish()


@trial
def _machine_that_no_look_has_reached(world: World) -> None:
    """By hand: a machine that has not answered yet is all that is to be done, also when every other one has ended."""
    world.machines(pc=1, board_1=1)
    world.by_hand()
    world.lay("pc")
    world.lay("board-1")
    world.cut("board-1", "no way")
    for wait in (), ("--wait", "0.1"):
        answer = world.look(*wait)
        world.says(answer, 3, "board-1: no look has reached it yet")
        world.asks(answer, "board-1: does not answer: ")
    world.cut("board-1")
    world.finish()


@trial
def _readings_that_fail(world: World) -> None:
    """By hand: records of which each machine's can be read, but not all together, and a reading that does not end."""
    world.machines(pc=1, board_1=1)
    world.by_hand()
    world.lay("pc")
    world.lay("board-1")
    world.look()
    copy = world.check / "gathered/pc" / world.records("pc")[0]  # its path comes after that of the copy of board-1
    unread = "the records cannot be read: "
    for text, constants, told in (
        (BESIDE, {}, f"{unread}cannot read the records: ValueError('{UNREADABLE}')"),
        (ENDLESS, {"LIMIT": 20}, f"pc: {unread}tests/mutation_records.py did not end within 20 s"),
    ):
        world.on("pc", f"sed -i -E 's/^(\\S+Z) command: .*/&\\n\\1 | {text}/' {copy} && grep -c {shlex.quote(text)} {copy}")
        answer = world.with_other(constants, "look")
        world.says(answer, 4, f"\nTO BE DONE\n  {told}", "exit code 4: records cannot be read")
        world.asks(answer, told)
        world.on("pc", f"sed -i '/{text}/d' {copy}")
    world.finish()


@trial
def _word_for_a_machine_that_is_gone(world: World) -> None:
    """By hand: no word holds for a line that another machine still has to run, also when that one is gone as well."""
    world.machines(pc=1, board_1=1, board_2=1)
    world.by_hand()
    world.lay("pc")
    world.lay("board-2")
    world.look()
    world.gone("board-1")
    line, = world.lists()["board-1"]
    moves = f"board-1: goes into the list of another machine: {line}"
    none = "board-1: the last look told nothing of it that this word is for"
    world.asks(world.look(), moves)
    world.says(world.machines_py("dealt", "board-1"), 3, none)
    world.asks(world.look(), moves)
    world.says(world.machines_py("add", "board-2", *shlex.split(line)), 0, "board-2: is in the list")
    world.asks(world.look(), "board-2: its queue does not run, and of the 2 lines of its list 1 are still to run: ")
    world.says(world.machines_py("dealt", "board-1"), 3, none)
    world.gone("board-2")
    world.asks(world.look(), moves)
    world.says(world.machines_py("add", "pc", *shlex.split(line)), 0, "pc: is in the list")
    world.lay("pc")
    world.finish()


@trial
def _gone_with_the_same_entries(world: World) -> None:
    """By hand: entries whose lines on two machines that are gone count for nothing, since no state after can be written, go to
    another one by their names, each once, and one with a line BROKEN there is told as one that runs again."""
    world.machines(pc=1, board_1=1, board_2=0)
    names = _script("records_trials").ENTRIES
    number = int(world.arguments("board-1", world.records("board-1")[0])[-1].partition("/")[0])
    entries = [*names[slice(*_script("mutation_check")._bounds(len(names), number, 2))]]
    broken, *others = entries
    world.by_hand()
    world.lay("pc")
    world.says(world.machines_py("add", "board-2", "by-name-1.txt", "env", *entries), 0, "board-2: is in the list")
    for name in "board-1", "board-2":
        world.lay(name, cut=True, lines={broken: _script("records_trials").Line("BROKEN")} if name == "board-2" else None)
    world.look()
    for name in "board-1", "board-2":
        world.gone(name)
    answer = world.look()
    world.says(answer, 3, "board-2: by-name-1.txt has no state after, so this line does not count: report it to the user: ",
               f"| BROKEN    {broken}: ")
    (lines, moved), again = world.moved(answer), world.again(answer)
    world.expect(f"each is told once: {moved}, {again}", moved == others and again == [broken] and not lines)
    world.add("pc", "by-name-1.txt", *moved, *again)
    answer = world.look()
    world.expect("none is to be added any more", not any(world.moved(answer)) and not world.again(answer))
    world.lay("pc")
    for name in "board-1", "board-2":
        world.says(world.machines_py("dealt", name), 0, f"{name}: dealt with: ")
    world.finish()


@trial
def _gone_with_a_line_by_name(world: World) -> None:
    """By hand: an entry that waits for a line of a machine that is gone goes to another one with that line, and is not named by
    itself as well."""
    world.machines(pc=1, board_1=1)
    trials = _script("records_trials")
    world.by_hand()
    world.lay("board-1")
    number = int(world.arguments("pc", world.records("pc")[0])[-1].partition("/")[0])
    entry = trials.ENTRIES[_script("mutation_check")._bounds(len(trials.ENTRIES), number, 2)[0]]
    world.lay("pc", lines={entry: trials.Line(marked=True)})
    world.add("board-1", "by-name-1.txt", entry)
    world.look()
    world.gone("board-1")
    answer = world.look()
    (line,), names = world.moved(answer)
    world.asks(answer, f"board-1: goes into the list of another machine: {line}")
    world.expect(f"the entry is only told: {line}", not names and line.startswith("by-name-1.txt ")
                 and " [in the list: board-1:by-name-1.txt, which goes to another machine]" in answer.text)
    world.says(world.machines_py("add", "pc", *shlex.split(line)), 0, "pc: is in the list")
    world.says(world.look(), 3, " [in the list: pc:by-name-1.txt]", without=("goes into the list",))
    world.lay("pc")
    world.finish()


@trial
def _records_of_an_earlier_check(world: World) -> None:
    """By hand: a machine with the list of an earlier check gives the PC nothing, so nothing of it is there once it is cleared."""
    world.machines(pc=1, board_1=2)
    world.by_hand()
    world.lay("pc")
    check, other = world.at("board-1"), "1" * 40
    world.lay("board-1", commit=other)
    text = (check / "list.txt").read_text(encoding="utf-8")
    (check / "list.txt").write_text(text.replace(world.made["commit"], other), encoding="utf-8")
    world.asks(world.look(), f"board-1: its list is that of another check: commit {other}")
    world.expect("nothing was gathered of it", not [*(world.at("pc") / "gathered").glob("board-1/*")])
    world.on("board-1", f"cd {world.check} && rm -r list.txt queue.log records output")
    world.by_hand("board-1")
    world.lay("board-1", world.records("board-1")[0])
    world.asks(world.look(), "board-1: its queue does not run, and of the 2 lines of its list 1 are still to run: ")
    world.lay("board-1")
    world.finish()


@trial
def _machine_in_the_place_of_another(world: World) -> None:
    """By hand: a machine that has no part of its own and gets the lines of one that is gone.  With the ssh of a third one in FILE
    it is known by the list of that, and nothing of it is gathered."""
    world.machines(pc=1, board_1=1, board_2=1, board_3=0)
    world.by_hand()
    for name in "pc", "board-1", "board-2":
        world.lay(name)
    right = world.keys["board-3"]["ssh"]
    address = world.keys["board-1"]["ssh"].split()[-1].rpartition("@")[2]
    world.keys["board-3"]["ssh"] = f"{world.directory / 'ssh'} -o BatchMode=yes -o ConnectTimeout=10 root@{address}"  # a mistake
    world.file()
    answer = world.look()
    world.asks(answer, "board-3: answers with the list of another machine, so nothing of it was gathered: see its ssh in FILE")
    world.says(world.machines_py("replace", "board-3", world.records("board-1")[0]), 3,
               "board-3: answers with the list of another machine: see its ssh in FILE")
    world.expect("nothing of it lies on the PC", not [*(world.at("pc") / "gathered").glob("board-3/*")])
    world.keys["board-3"]["ssh"] = right
    world.file()
    world.says(world.look(), 0)
    (world.at("board-2") / "records" / world.records("board-2")[0]).unlink()
    (world.at("pc") / "gathered/board-2" / world.records("board-2")[0]).unlink()
    world.gone("board-2")
    answer = world.look()
    line, = world.moved(answer)[0]
    world.asks(answer, f"board-2: goes into the list of another machine: {line}")
    world.says(world.machines_py("add", "board-3", *shlex.split(line)), 0, "board-3: is in the list")
    world.lay("board-3")
    world.says(world.look(), 0, "board-3: 1 of 1 lines of its list have a record")


@trial
def _old_copy_and_its_entries(world: World) -> None:
    """By hand: the entries of a copy without a state after wait for the line of its record, which is to run again, or has run
    again before the copy is replaced; and no further line is asked for, also not for a run that did not start its check.  What the
    copy has for the user is told all the same; and once it is replaced, it is a copy like the others."""
    world.machines(pc=1, board_1=1)
    world.by_hand()
    world.lay("pc")
    record, = world.records("board-1")
    world.lay("board-1", cut=True, entries=[])
    part = world.hold("board-1", f"records/{record}")
    world.look()  # while it runs, so that its copy has neither a state after nor a line of an entry
    world.let_go("board-1", part)
    file = world.at("board-1") / "records" / record
    file.write_bytes(b"")  # its machine went down before anything of it was on the disk
    world.asks(world.look(), f"board-1: {record}: the record is damaged on the machine, and its copy here has no state after: take "
                             "the record out of the records there, and its line runs again")
    file.unlink()
    answer = world.look()
    world.says(answer, 3, f"board-1: {record}: the record is gone from the machine, and its copy here has no state after: it stays "
               "until the line has run again")
    world.asks(answer, "board-1: its queue does not run, and ")
    trials = _script("records_trials")
    number, of = map(int, world.arguments("board-1", record)[-1].split("/"))
    entry = trials.ENTRIES[_script("mutation_check")._bounds(len(trials.ENTRIES), number, of)[0]]
    world.lay("board-1", lines={entry: trials.Line(marked=True)})
    world.on("board-1", f"cd {world.check / 'clone'} && {AHEAD}")
    world.asks(world.look(), "the clock of pc and that of board-1 differ by more than 10 seconds: ",
               f"put it in the place of the copy: replace board-1 {record}")  # the clock before all else
    world.on("board-1", f"cd {world.check / 'clone'} && {BACK}")
    world.asks(world.look(), f"put it in the place of the copy: replace board-1 {record}")
    world.says(world.machines_py("replace", "board-1", record), 0, f"board-1: {record} is replaced")
    world.cut("board-1", "no way")
    answer = world.look()  # which has the new copy, and the machine's last answer from before it
    world.asks(answer, "board-1: does not answer: ", "runs again by name: ")
    world.expect("the entry of the new copy waits for no line", world.again(answer) == [entry])
    world.cut("board-1")
    world.add("board-1", "by-name-1.txt", entry)
    world.lay("board-1", started=False)
    early = world.at("board-1") / "records/by-name-1.txt"
    with open(early, "a", encoding="utf-8") as record:
        record.write("2026-01-01T09:00:00Z tests/mutation_part.py failed: OSError(28, 'No space left on device')\n")
    failed = "board-1: report it to the user: by-name-1.txt #1 ("
    reported = "Something is to be reported to the user"
    world.asks(world.look(), failed, "): it did not start its check: run it again", "board-1: by-name-1.txt: its record holds no "
               "run that started its check: write a further line ", "runs again by name: ", reported)
    early.unlink()  # its line runs again under its own name instead
    world.asks(world.look(), failed, reported)
    world.says(world.machines_py("dealt", "board-1"), 0, "board-1: dealt with: by-name-1.txt #1 (")
    answer = world.look()
    world.asks(answer, "board-1: its queue does not run, and ")
    world.says(answer, 3, without=("its start needs --dealt-with",))
    world.lay("board-1")
    world.asks(world.look(), "put it in the place of the copy: replace board-1 by-name-1.txt")
    world.says(world.machines_py("replace", "board-1", "by-name-1.txt"), 0, "board-1: by-name-1.txt is replaced")
    world.finish()


@trial
def _damaged_from_its_beginning(world: World) -> None:
    """By hand: beside a record that cannot be read nothing is named that the others show as done, nor a further line for its own,
    which runs again by itself once the record is taken out; and its copy does not go without a word when that is forgotten."""
    world.machines(pc=1, board_1=1, board_2=1)
    trials = _script("records_trials")
    world.by_hand()
    world.lay("board-1", cut=True, entries=[])
    for name in "pc", "board-2":
        world.lay(name)
    world.look()
    world.gone("board-1")
    world.add("pc", "by-name-1.txt", *world.again(world.look()))
    world.lay("pc")
    world.says(world.machines_py("dealt", "board-1"), 0, "board-1: dealt with: ")
    world.says(world.look(), 0)
    survivor = trials.ENTRIES[-1]
    world.add("board-2", "other.txt", "--part", "1/1")
    world.lay("board-2", "other.txt", commit="1" * 40, lines={survivor: trials.Line("SURVIVED")})  # of which no line is read
    world.add("board-2", "by-name-1.txt", "skips count")
    file = world.at("board-2") / "records/by-name-1.txt"

    def damage(**what: object) -> Answer:
        """The record begins with zeros, up to its command: line and with that."""
        world.lay("board-2", "by-name-1.txt", **what)
        head, command, rest = file.read_bytes().partition(b" command: ")
        file.write_bytes(bytes(len(head + command)) + rest)
        return world.look()

    answer = damage(lines={survivor: trials.Line("SURVIVED")})
    world.says(answer, 4)
    held = rf"; it holds this line, report it to the user: \S+Z \| SURVIVED  {re.escape(survivor)}: "
    world.expect("the line that is to be reported is told with the record, there and here",
                 [len(re.findall(held, text)) for text in world.to_be_done(answer)] == [1, 1])
    file.unlink()
    world.lay("board-2")
    world.asks(world.look(), "board-2: by-name-1.txt: the record on the machine lacks lines that its copy here holds: put it in "
               "the place of the copy: replace board-2 by-name-1.txt", "board-2: the records cannot be read: cannot read: ")
    world.says(world.machines_py("replace", "board-2", "by-name-1.txt"), 3, "board-2: only the old copy has this line, report it "
               "to the user: ", f" SURVIVED  {survivor}: ")
    world.says(world.look(), 0)
    file.unlink()
    (world.at("pc") / "gathered/board-2/by-name-1.txt").unlink()
    answer = damage()
    world.says(answer, 4)
    world.asks(answer, f"board-2: the records cannot be read: cannot read: {world.check}/records/by-name-1.txt, ",
               "board-2: the records cannot be read: cannot read: board-2:by-name-1.txt, ")  # there and its copy here
    file.unlink()
    (world.at("pc") / "gathered/board-2/by-name-1.txt").unlink()
    world.asks(world.look(), "board-2: its queue does not run, and of the 3 lines of its list 1 are still to run: ")
    world.lay("board-2")
    world.finish()


@trial
def _state_that_was_not_read(world: World) -> None:
    """By hand: a state after with an answer that was not read is none, also in the copy of a record that is gone, or of a machine
    that is; and the copy of a run that did not start its check stays as well, with the line that says why."""
    world.machines(pc=1, board_1=2, board_2=1)
    trials = _script("records_trials")
    world.by_hand()
    world.lay("pc")
    unread, early = world.records("board-1")
    entries = trials.ENTRIES
    survivor, *others = entries[slice(*_script("mutation_check")._bounds(
        len(entries), int(world.arguments("board-2", world.records("board-2")[0])[-1].partition("/")[0]), 4))]
    world.lay("board-1", unread, after={"kills": "not read: ended by signal 9"})
    world.lay("board-1", early, started=False)
    world.lay("board-2", lines={survivor: trials.Line("SURVIVED")}, after={"kills": "not read: ended by signal 9"})
    records = world.at("board-1") / "records"
    with open(records / early, "a", encoding="utf-8") as record:
        record.write("2026-01-01T09:00:00Z tests/mutation_part.py failed: OSError(28, 'No space left on device')\n")
    world.look()
    (records / unread).unlink()  # it goes down, and so does board-2, for good
    (records / early).write_text(world.record("board-1", early).partition("\n")[0] + "\n", encoding="utf-8")
    world.gone("board-2")
    answer = world.look()
    record, = world.records("board-2")
    world.says(answer, 3, f"board-1: {unread}: the record is gone from the machine, and its copy here has no state after",
               f"board-1: report it to the user: {early} #1 (", "): tests/mutation_part.py failed before the command: line",
               "): it did not start its check: run it again", f"board-1: {early}: the record on the machine lacks lines that its "
               "copy here holds: the copy stays until the record", f"board-2: {record} has no state after, so this line does not "
               "count: report it to the user: ", without=("whole and stays",))
    again, = world.to_add(answer)
    world.says(world.machines_py(*again), 0, "board-1: is in the list")
    world.expect(f"the entries of board-2, each once: {world.moved(answer)}, {world.again(answer)}",
                 world.moved(answer)[1] == others and survivor in world.again(answer))
    world.add("pc", "by-name-1.txt", survivor, *others)
    for name in "pc", "board-1":
        world.lay(name)
    world.says(world.machines_py("dealt", "board-2"), 0, "board-2: dealt with: ")
    world.says(world.machines_py("dealt", "board-1"), 0, f"board-1: dealt with: {early} #1 (")
    world.asks(world.look(), f"put it in the place of the copy: replace board-1 {unread}")
    world.says(world.machines_py("replace", "board-1", unread), 0, f"board-1: {unread} is replaced")
    world.finish()


@trial
def _new_disk(world: World) -> None:
    """By hand: a board whose disk is another one is not started, since every part would run again; its records on the PC count,
    without a word of a state after for the part that ran as its disk broke, and it goes on under another name."""
    world.machines(pc=1, board_1=3, board_2=0)
    world.by_hand()
    first, broke, last = world.records("board-1")
    world.lay("pc")
    world.lay("board-1", first, passed=False)
    world.add("board-1", "again.txt", *world.arguments("board-1", first))  # which has run, though no list says so any more
    world.lay("board-1", "again.txt")
    world.lay("board-1", broke, cut=True)
    world.look()
    world.on("board-1", f"cd {world.check} && rm -r list.txt queue.log records output")
    answer = world.look()
    world.says(answer, 3, "\nboard-1: has no list any more\n", without=("the record is gone from the machine",))
    world.asks(answer, "board-1: its list is gone, though the PC has copies of its records, as when its disk is another one: "
                       "report it to the user; ")
    world.says(world.start("board-1"), 3, "board-1: refused: no list lies there, though the PC has copies of its records: ")
    world.expect("no list was written", not (world.at("board-1") / "list.txt").exists())
    world.gone("board-1")
    answer = world.look()
    world.says(answer, 3, f"board-1: {broke} #1 (", "): no state after, and none can be written, since the machine is gone")
    (line,), entries = world.moved(answer)
    world.expect(f"the line that has not run, and the entries of the other: {line}, {entries}",
                 line.split()[0] == last and len(entries) == 2)
    world.says(world.machines_py("add", "board-2", *shlex.split(line)), 0, "board-2: is in the list")
    world.add("board-2", "by-name-1.txt", *entries)
    world.lay("board-2")
    world.says(world.machines_py("dealt", "board-1"), 0, f"board-1: dealt with: {broke} #1 (")
    world.finish()


@trial
def _damaged_record(world: World) -> None:
    """By hand: a record with zeros at its beginning or in its middle, since its machine went down, is told as damaged, and is no
    run of its line again: it takes the place of no copy, and no state after is written into it."""
    world.machines(pc=0, board_1=2)
    world.by_hand()
    whole, cut = world.records("board-1")
    world.lay("board-1", whole)
    world.lay("board-1", cut)
    file = world.at("board-1") / "records" / cut
    text = file.read_bytes()
    file.write_bytes(text[:-1])  # as it is while its last line is written: that lacks its end
    part = world.hold("board-1", f"records/{cut}")
    world.look()
    file.unlink()
    world.let_go("board-1", part)
    answer = world.look()
    world.says(answer, 3, f"board-1: {cut}: the record is gone from the machine, and its copy here has no state after")
    world.asks(answer, "board-1: its queue does not run, and of the 2 lines of its list 1 are still to run: ended: ")
    file.write_bytes(text)
    world.look()
    (world.at("pc") / "gathered/board-1" / cut).unlink()
    file.unlink()
    world.lay("board-1", cut, cut=True)
    part = world.hold("board-1", f"records/{cut}")
    world.look()  # while it runs, so that its copy has no state after
    world.let_go("board-1", part)
    for record in whole, cut:
        file = world.at("board-1") / "records" / record
        text = file.read_bytes()
        begin = 0 if record == whole else text.rindex(b"\n", 0, -1) + 1  # of the first line, or of the last
        file.write_bytes(text[:begin] + bytes(20) + text[begin + 20:])
    answer = world.look()
    world.says(answer, 4, f"board-1: {whole}: the record lost lines on the machine, or is damaged there; its copy here is whole "
               "and stays", without=(": no state after: write it", "put it in the place of the copy"))
    world.asks(answer, f"board-1: {cut}: the record is damaged on the machine, and its copy here has no state after: take the "
               "record out of the records there, and its line runs again", "board-1: the records cannot be read: ")
    damaged = f"the copy of {cut} is not replaced: the record is damaged there"
    world.says(world.machines_py("replace", "board-1", cut), 3, damaged)
    world.state("board-1", cut)  # by somebody who does not go by the look
    world.says(world.machines_py("replace", "board-1", cut), 3, damaged)
    world.on("board-1", f"cd {world.check}/records && rm {whole} {cut}")
    answer = world.look()
    world.says(answer, 3, f"board-1: {whole}: the record is gone from the machine; its copy here is whole and stays",
               f"board-1: {cut}: the record is gone from the machine, and its copy here has no state after")
    world.asks(answer, "board-1: its queue does not run, and of the 2 lines of its list 1 are still to run: ended: ")
    world.lay("board-1", cut)
    world.asks(world.look(), f"put it in the place of the copy: replace board-1 {cut}")
    world.says(world.machines_py("replace", "board-1", cut), 0, f"board-1: {cut} is replaced")
    world.lay("board-1", whole, cut=True)  # its line runs again beside the whole copy, and the machine goes down once more
    answer = world.look()
    world.asks(answer, f"board-1: {whole} #1 (")
    command = world.state_command("board-1", answer)
    world.expect(f"the command names the record, not its copy: {command}", f" {world.check}/records/{whole} --state " in command)
    world.on("board-1", command)
    world.finish()


@trial
def _replaced_copy(world: World) -> None:
    """By hand: replace says which lines only the old copy has before it takes that away, and keeps every old copy; and a look
    that does not reach the machine afterwards goes by the new one."""
    world.machines(pc=0, board_1=1, board_2=1)
    trials = _script("records_trials")
    world.by_hand()
    world.lay("board-1")
    world.lay("board-2")
    world.says(world.machines_py("add", "board-1", "all.txt", "env", "--part", "1/1"), 0)
    file, gathered = world.at("board-1") / "records/all.txt", world.at("pc") / "gathered"
    stays, *others = trials.ENTRIES
    lost = dict(zip(others, map(trials.Line, ("SURVIVED", "BROKEN", "STALE"))))

    def lose() -> None:
        """The line runs, a look finds it so, and the machine goes down and loses what the check wrote of the entries."""
        world.lay("board-1", "all.txt", cut=True, lines={stays: trials.Line("SURVIVED")} | lost)
        part = world.hold("board-1", "records/all.txt")
        world.look()
        world.let_go("board-1", part)
        file.write_text(file.read_text(encoding="utf-8").partition(f"| SURVIVED  {others[0]}: ")[0].rpartition("\n")[0] + "\n",
                        encoding="utf-8")
        world.state_command("board-1", world.look())
        world.state("board-1", "all.txt")
        world.look()

    lose()
    old = (gathered / "board-1/all.txt").read_bytes()
    world.cut("board-1", "no way")
    world.says(world.machines_py("replace", "board-1", "all.txt"), 3, "board-1: does not answer: ")
    world.cut("board-1")
    one, other = world.keys["board-1"], world.keys["board-2"]
    one["ssh"], other["ssh"] = other["ssh"], one["ssh"]  # a mistake in FILE
    world.file()
    world.says(world.machines_py("replace", "board-1", "all.txt"), 3, "board-1: answers with the list of another machine: see its "
               "ssh in FILE")
    one["ssh"], other["ssh"] = other["ssh"], one["ssh"]
    world.file()
    code = world.on("pc", f"cd {world.check / 'clone'} && {world.check}/env/bin/python -B tests/mutation_machines.py "
                    f"{world.directory / 'machines.toml'} replace board-1 all.txt > /dev/full; echo $?")
    world.expect(f"where it cannot print them, it replaces nothing: {code.strip()}",
                 code == "5\n" and (gathered / "board-1/all.txt").read_bytes() == old)
    told = [f"| {line.verdict:9} {entry}: " for entry, line in lost.items()]
    world.says(world.machines_py("replace", "board-1", "all.txt"), 3, *told, "board-1: only the old copy has this line, report it "
               "to the user: ", f"board-1: all.txt is replaced; the old copy is {world.check}/gathered/replaced/board-1-all-1.txt",
               without=(stays,))  # which the record has as well
    file.unlink()  # its copy is whole now, so the record of the next run lies beside it
    lose()
    world.says(world.machines_py("replace", "board-1", "all.txt"), 3, *told, "the old copy is ", "/replaced/board-1-all-2.txt")
    world.expect("both old copies are there", (gathered / "replaced/board-1-all-1.txt").read_bytes() == old
                 and sorted(path.name for path in (gathered / "replaced").iterdir()) == ["board-1-all-1.txt", "board-1-all-2.txt"])
    file.unlink()
    lose()
    file.unlink()
    far = " of 2 lines of its list have a record"
    world.says(world.look(), 3, "board-1: all.txt: the record is gone from the machine, ", f"\nboard-1: 1{far}")
    world.lay("board-1", "all.txt")  # its line runs again, and nobody looks before the command
    world.says(world.machines_py("replace", "board-1", "all.txt"), 3, *told, "/replaced/board-1-all-3.txt")
    world.cut("board-1", "no way")
    world.says(world.look(), 3, "\nboard-1: does not answer; at ", f" it was so: 2{far}")


@trial
def _part_of_a_word(world: World) -> None:
    """By hand: a line with a word and a part waits for the entries that it holds, not for all that have the word."""
    world.machines(pc=1, board_1=1)
    trials = _script("records_trials")
    two = [entry for entry in trials.ENTRIES if "wave," in entry]
    names = SimpleNamespace(check=SimpleNamespace(names=["a wave", "two", "a", "no wave"]))
    world.expect("an entry whose name is part of that of two others runs alone",
                 _script("mutation_machines").Look.alone(names, "a") == ["--part", "2/3", "a"]
                 and _script("mutation_check")._bounds(3, 2, 3) == (1, 2))
    world.by_hand()
    for name in world.keys:
        world.lay(name, lines=dict.fromkeys(two, trials.Line(marked=True)))
    names = world.again(world.look())
    world.expect(f"two entries run again by name: {names}", names == two and len(two) == 2)
    for number, left in (1, two[1:]), (2, []):
        world.says(world.machines_py("add", "pc", f"by-name-{number}.txt", "env", "--part", f"{number}/2", "wave,"), 0)
        names = world.again(world.look())
        world.expect(f"part {number}/2 of the word holds one of them: {names}", names == left)
    world.lay("pc", "by-name-1.txt", cut=True, entries=[])  # it runs, and has no line yet
    part = world.hold("pc", "records/by-name-1.txt")
    names = world.again(world.look())
    world.expect(f"an entry waits for the line that runs as well: {names}", not names)
    world.let_go("pc", part)
    world.state("pc", "by-name-1.txt")
    names = world.again(world.look())
    world.expect(f"and no more once that has ended without a line of it: {names}", names == two[:1])
    world.says(world.machines_py("add", "pc", "by-name-3.txt", "env", "--part", "1/2", "wave,"), 0)
    world.lay("pc")
    world.finish()


@trial
def _news(world: World) -> None:
    """By hand: a look that waits tells at once of anything that was not told, or not any more, and at its end of a machine that
    does not answer for the first time; the number of a process, or one look without an answer, is nothing new."""
    world.machines(pc=1, board_1=2)
    world.by_hand()
    world.lay("pc")
    first, second = world.records("board-1")
    world.lay("board-1", first)
    world.hold("pc", "queue.lock")
    queue = world.hold("board-1", "queue.lock")
    state = world.at("pc") / "gathered/state.json"
    world.says(world.look(), 1, "nothing is to be done; the check goes on")

    def wait(every: int, minutes: float, meanwhile: Callable[[], object]) -> tuple[Answer, float]:
        """A look that waits, with what happens after its first one, and how long it took."""
        begin, looked = time.monotonic(), state.stat().st_mtime_ns
        with ThreadPoolExecutor(1) as pool:
            told = pool.submit(world.with_other, {"EVERY": every}, "look", "--wait", str(minutes))
            world.until("the first look is over", lambda: state.stat().st_mtime_ns != looked)
            meanwhile()
            return told.result(), time.monotonic() - begin

    lost = "board-1: does not answer: exit code 255: ssh could not reach it, or lost it"
    answer, _ = wait(60, 0.2, lambda: world.cut("board-1", "no way"))  # two looks, the second one at its end
    world.says(answer, 3, "  " + lost)
    world.cut("board-1")
    answer, seconds = wait(2, 3, lambda: world.cut("board-1", "no way"))  # what the look before told, and its first one did not
    world.says(answer, 3, "  " + lost)
    world.expect(f"it told of it at once: {seconds:.0f} s", seconds < 90)
    world.cut("board-1")
    world.look()
    answer, seconds = wait(2, 3, lambda: world.lay("board-1", second, refused=True))
    world.says(answer, 3, f"board-1: {second}: its record holds no run that started its check")
    world.expect(f"it told of it at once: {seconds:.0f} s", seconds < 90)
    world.on("board-1", f"rm {world.check / 'records' / second}")  # nothing more would be written into it
    world.says(world.look(), 3, f"board-1: {second}: the record is gone from the machine; its copy here is whole and stays")
    world.add("board-1", "by-name-1.txt", "skips count")
    world.let_go("board-1", queue)
    process = world.standin("board-1")
    answer = world.look()
    world.says(answer, 3, "; a check runs there whose script is gone: ", "are still to run: ended: ")

    cut = world.directory / "board-1/cut"

    def another_process() -> None:
        """Two looks get no answer, with one between them that gets it, and another process takes the place of the first."""
        for _ in range(2):
            world.cut("board-1", "once")
            world.until("a look gets no answer", lambda: not cut.exists())
            for what in "it is over", "the next one is":
                looked = state.stat().st_mtime_ns
                world.until(what, lambda looked=looked: state.stat().st_mtime_ns != looked)
        world.standin("board-1")
        world.on("board-1", f"kill {process}")

    answer, seconds = wait(2, 1.5, another_process)
    world.says(answer, 3, "; a check runs there whose script is gone")
    world.expect(f"it waited to its end, since nothing was new: {seconds:.0f} s", seconds > 89)


# make and run.


def _about(name: str) -> str:
    return " ".join((TRIALS[name].__doc__ or "").split())


def _head() -> str:
    """The commit of this clone, of which the trials run nothing that is not committed."""
    head, changes = (
        subprocess.run(["git", *words], cwd=REPO, capture_output=True, text=True, check=True).stdout.strip()
        for words in (("rev-parse", "HEAD"), ("status", "--porcelain", "--", "tests", "src", "docs/design/part_trials.py")))
    if changes:
        raise Wrong(f"what is not committed would not be tried: {changes}")
    return head


def _make(directory: Path) -> int:
    check, clone = directory / "check", directory / "check/clone"
    if directory.exists() and any(directory.iterdir()):
        raise Wrong(f"{directory} is there already, and not empty")
    if any(path.is_relative_to("/tmp") for path in (directory, REPO, Path(sys.executable).resolve())):
        raise Wrong("neither DIRECTORY nor this clone nor its Python may lie below /tmp: a false machine has a /tmp of its own")
    head = _head()
    check.mkdir(parents=True)

    def run(*command: str, cwd: Path = clone) -> str:
        done = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
        if done.returncode:
            raise Wrong(f"exit code {done.returncode} of {shlex.join(command)}: {(done.stdout + done.stderr)[-1500:]}")
        return done.stdout

    run("git", "clone", "-q", str(REPO), str(clone), cwd=directory)
    global _check
    _check = check
    mutations = _script("mutation_check").MUTATIONS
    numbers = []
    for piece in ENTRIES:
        found = [number for number, entry in enumerate(mutations, 1) if piece in entry.name]
        if len(found) != 1:
            raise Wrong(f"{len(found)} entries of the list have {piece!r} in their names")
        numbers += found
    run(sys.executable, "-B", "docs/design/part_trials.py", "narrow", *map(str, sorted(numbers)))
    for file, old, new in (
        ("tests/mutation_check.py", "NARROWED = (",
         f"MUTATIONS.insert(0, Mutation({OWN!r}, 'plugin.py', {REASON!r},\n    {REASON[:-2] + SURVIVES!r}))\nNARROWED = ("),
        ("tests/mutation_records.py", 'def _items(path: Path, number: int, notes: list[str]) -> list[Item]:\n',
         "def _items(path: Path, number: int, notes: list[str]) -> list[Item]:\n"
         "    text = path.read_text(errors='replace')\n"
         f"    if {UNREADABLE!r} in text or number and {BESIDE!r} in text:\n        raise ValueError({UNREADABLE!r})\n"
         f"    while {ENDLESS!r} in text:\n        __import__('time').sleep(1)\n"
         "    return _items_of(path, number, notes)\n\n\n"
         "def _items_of(path: Path, number: int, notes: list[str]) -> list[Item]:\n"),
        ("tests/test_registration.py", "",
         "\n\ndef test_that_fails_for_a_trial():\n    import os\n\n    assert \"TRIAL_FAILS\" not in os.environ\n"),
    ):
        text = (clone / file).read_text(encoding="utf-8")
        if old and text.count(old) != 1:
            raise Wrong(f"{file} has {text.count(old)} times {old!r}")
        (clone / file).write_text(text.replace(old, new) if old else text + new, encoding="utf-8")
    run("git", "-c", "user.name=trials", "-c", "user.email=trials@example.com", "commit", "-qam", "narrowed check")
    env, second = check / "env", check / "env-xdist-3.8.0"
    for path in (env, second):
        run(sys.executable, "-m", "venv", str(path))
    pip = ("-m", "pip", "--disable-pip-version-check")
    install = (*pip, "--no-cache-dir", "install", "-q")
    run(str(env / "bin/python"), *install, "-U", "pip", "pytest-xdist", "-e", str(clone))
    versions = run(str(env / "bin/python"), *pip, "list", "--format=freeze").splitlines()
    others = [line for line in versions if line.partition("==")[0] not in ("pytest-xdist", "pytest-waves")]
    run(str(second / "bin/python"), *install, *others, "pytest-xdist==3.8.0", "-e", str(clone))
    tests = run(str(env / "bin/python"), "-B", "-m", "pytest", "-p", "no:cacheprovider", "--collect-only", "-q",
                "tests/test_registration.py", "tests/test_failure.py").count("::")
    made = {"from": head, "commit": run("git", "rev-parse", "HEAD").strip(), "tests": tests,
            "pip": {path.name: run(str(path / "bin/python"), *pip, "list").strip() for path in (env, second)}}
    (directory / "made.json").write_text(json.dumps(made), encoding="utf-8")
    print(f"made {check}: commit {made['commit']}, {tests} tests, {len(numbers) + 1} entries")
    return 0


def _run(directory: Path, names: list[str], jobs: int) -> int:
    for number in signal.SIGTERM, signal.SIGINT, signal.SIGHUP:  # at once: every machine ends with this process
        signal.signal(number, lambda number, _frame: os._exit(128 + number))
    global _check
    _check = directory / "check"
    made = json.loads((directory / "made.json").read_text(encoding="utf-8"))
    if made["from"] != (head := _head()):
        raise Wrong(f"{directory} was made from {made['from']}, and this clone is at {head}: make another one")
    lock = open(directory / "made.json", encoding="utf-8")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise Wrong(f"another run uses {directory}, whose machines would be made anew") from None
    for name in ("mutation_check", "mutation_part", "mutation_records", "mutation_machines", "records_trials"):
        _script(name)
    (directory / "runs").mkdir(exist_ok=True)

    def one(name: str) -> tuple[str, list[str], float]:
        begin = time.monotonic()
        world = World(made, directory, name)
        try:
            TRIALS[name](world)
        except Wrong as error:
            world.expect(str(error), False)
        except Exception:
            world.expect(traceback.format_exc(), False)
        finally:
            world.end()
        if not world.wrong:
            shutil.rmtree(world.directory)
        return name, world.wrong, time.monotonic() - begin

    bad = 0
    with ThreadPoolExecutor(jobs) as pool:
        for name, wrong, seconds in pool.map(one, names):
            bad += bool(wrong)
            print(f"{'WRONG' if wrong else 'right'} {name} ({seconds:.0f} s): {_about(name)}", flush=True)
            for text in wrong:
                print("      " + text.replace("\n", "\n      "), flush=True)
    print(f"{len(names)} trials of commit {head}, {bad} not as they have to be")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    if argv[1:2] == ["--machine"]:
        _machine(Path(argv[2]))
        return 0
    if argv[1:2] == ["--ssh"]:
        return _ssh(Path(argv[2]), argv[3:])
    if argv[1:] == ["list"]:
        for name in TRIALS:
            print(f"{name}: {_about(name)}")
        return 0
    try:
        if argv[1:2] == ["make"] and len(argv) == 3:
            return _make(Path(argv[2]).resolve())
        if argv[1:2] == ["run"] and len(argv) > 2:
            directory, names, jobs = Path(argv[2]).resolve(), argv[3:], 4
            if names[:1] == ["--jobs"]:
                jobs, names = int(names[1]), names[2:]
            if all(name in TRIALS for name in names):
                return _run(directory, names or [*TRIALS], jobs)
    except Wrong as error:
        print(error)
        return 2
    print((__doc__ or "").split("\n\n")[1])
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
