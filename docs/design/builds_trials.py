#!/usr/bin/env python3
"""The cases of docs/design/compare_builds.py: copies of two builds with a change each, and what it has to say of them.

Usage
    python -I docs/design/builds_trials.py [KEPT BUILT]
    python -I docs/design/builds_trials.py changes [KEPT BUILT]

The script makes the files of two builds itself, without a build and without
the network: a wheel and an sdist each, with the few members that the cases
need, in the form that setuptools writes and as two builds of one commit have
them, with other times, owners and modes.  With KEPT and BUILT, the directories
of two builds, as those of the packaging checks and of the release workflow
(section 6 of pytest-waves-architecture-plan.md), the same cases use the files
in them, and nothing is written there.  What a case changes and what
compare_builds.py has to say of it, such as the version of setuptools, the
place of a damaged byte, the number of members and their modes, comes from the
files.

Each case is a copy of the files with a change, on one side or on both.
compare_builds.py runs on it as at a release.  It has to end with the exit code
of the case, to give each reason that the case names and no other, and to say
what the case asks for besides, without a traceback or a warning.

changes first runs the cases on compare_builds.py as it is, and goes on only
when each of them ends as it has to, since one that fails there would seem to
notice every change.  Then it breaks one rule of that script after the other
in a copy (CHANGES, below), and says which case notices it.  A change that no
case notices gets a case.

Exit codes: 0 when every case ends as it has to and, with changes, every change
is noticed; 1 when not; 2 when the trials cannot be made.

Section 6 of pytest-waves-architecture-plan.md says when these cases run.
"""
from __future__ import annotations

import base64
import collections
import dataclasses
import gzip
import hashlib
import io
import os
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import warnings
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, NamedTuple

SCRIPT = Path(__file__).resolve().with_name("compare_builds.py")
#: The seconds after which a run of the script counts as one that does not end.
LIMIT = 60
#: What the script says last, by its exit code, and the title of the reasons for it.
LAST = {
    0: "exit code 0: only what differs by nature differs",
    1: "exit code 1: something else differs",
    2: "exit code 2: the script could not compare",
}
TITLES = {1: "DIFFERS OTHERWISE", 2: "CANNOT COMPARE"}


class Trouble(Exception):
    """The trials cannot be made."""


# The files of a build.


@dataclasses.dataclass(frozen=True)
class Member:
    """A member of a wheel or of an sdist.  In a wheel, the mode has the type as well."""

    name: str
    content: bytes
    mode: int
    time: Any
    # In an sdist alone.
    type: bytes = tarfile.REGTYPE
    target: str = ""
    owner: tuple[int, int, str, str] = (0, 0, "", "")


Edit = Callable[[list[Member]], list[Member]]
#: What lies in a directory: the content of each file by its name, and None for a directory.
Files = dict[str, bytes | None]


def _read_wheel(data: bytes) -> list[Member]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return [
            Member(info.filename, archive.read(info), info.external_attr >> 16, info.date_time)
            for info in archive.infolist()
        ]


def _write_wheel(members: list[Member], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", method) as archive:
        for member in members:
            info = zipfile.ZipInfo(member.name, member.time)
            info.create_system, info.external_attr, info.compress_type = 3, member.mode << 16, method
            archive.writestr(info, member.content)
    return data.getvalue()


def _read_sdist(data: bytes) -> list[Member]:
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        return [
            Member(info.name, archive.extractfile(info).read() if info.isreg() else b"", info.mode, info.mtime,
                   info.type, info.linkname, (info.uid, info.gid, info.uname, info.gname))
            for info in archive.getmembers()
        ]


def _write_sdist(members: list[Member]) -> bytes:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz", format=tarfile.PAX_FORMAT, compresslevel=1) as archive:
        for member in members:
            info = tarfile.TarInfo(member.name)
            info.mode, info.mtime, info.type, info.linkname = member.mode, member.time, member.type, member.target
            info.uid, info.gid, info.uname, info.gname = member.owner
            info.size = len(member.content)
            archive.addfile(info, io.BytesIO(member.content))
    return data.getvalue()


class Archive(NamedTuple):
    name: str
    data: bytes
    members: list[Member]


class Build(NamedTuple):
    wheel: Archive
    sdist: Archive

    def files(self, wheel: Edit | None = None, sdist: Edit | None = None) -> Files:
        """The two files; one that has an edit is written anew, with its members changed."""
        return {
            self.wheel.name: _write_wheel(wheel(self.wheel.members)) if wheel else self.wheel.data,
            self.sdist.name: _write_sdist(sdist(self.sdist.members)) if sdist else self.sdist.data,
        }


#: The line of a member in RECORD, and what stands in it.
RIGHT = b"%(name)b,sha256=%(sha256)b,%(size)b"


def _values(name: str, content: bytes) -> dict[bytes, bytes]:
    return {b"name": name.encode(), b"size": b"%d" % len(content), **{
        algorithm.encode(): base64.urlsafe_b64encode(hashlib.new(algorithm, content).digest()).rstrip(b"=")
        for algorithm in ("md5", "sha256", "sha384", "sha512")}}


def _made(begin: int, owner: tuple[int, int, str, str], of_the_tree: int) -> Build:
    """What setuptools writes in a build that begins at a time, by an owner, from a tree whose files have a mode."""
    top, info = "example-1.0", "example-1.0.dist-info"
    module = b"".join(b"VALUE_%d = %d\n" % (number, number) for number in range(200))
    # A long line of which no part repeats: the metadata end with the README, so it comes again from far behind.
    long = base64.b64encode(b"".join(hashlib.sha256(b"%d" % number).digest() for number in range(600)))
    readme = b"# example\n\nA package for the trials.\n\n%b\n" % long
    metadata = b"Metadata-Version: 2.4\nName: example\nVersion: 1.0\n\n" + readme
    sdist = [
        Member(top, b"", 0o755, begin + 16.6115844, tarfile.DIRTYPE),
        Member(f"{top}/PKG-INFO", metadata, 0o644, begin + 16.611551),
        Member(f"{top}/README.md", readme, of_the_tree, begin),
        Member(f"{top}/src", b"", 0o755, begin + 16.6030266, tarfile.DIRTYPE),
        Member(f"{top}/src/example", b"", 0o755, begin + 16.6065924, tarfile.DIRTYPE),
        Member(f"{top}/src/example/module.py", module, of_the_tree, begin),
        Member(f"{top}/src/example/py.typed", b"", of_the_tree, begin),
        Member(f"{top}/tests", b"", 0o755, begin + 16.6107638, tarfile.DIRTYPE),
        Member(f"{top}/tests/conftest.py", b"collect_ignore = []\n", of_the_tree, begin),
    ]
    sdist = [dataclasses.replace(member, owner=owner) for member in sdist]
    contents = {
        "example/module.py": module,
        "example/py.typed": b"",
        f"{info}/METADATA": metadata,
        f"{info}/WHEEL":
            b"Wheel-Version: 1.0\nGenerator: setuptools (80.9.0)\nRoot-Is-Purelib: true\nTag: py3-none-any\n\n",
        f"{info}/top_level.txt": b"example\n",
    }
    lines = [RIGHT % _values(name, content) for name, content in contents.items()]
    contents[f"{info}/RECORD"] = b"\n".join([*lines, f"{info}/RECORD,,".encode(), b""])
    wheel = [Member(name, content, stat.S_IFREG | (0o664 if name.endswith("/RECORD") else 0o644),
                    time.gmtime(begin + 34)[:6]) for name, content in contents.items()]
    return Build(Archive(f"{top}-py3-none-any.whl", _write_wheel(wheel), wheel),
                 Archive(f"{top}.tar.gz", _write_sdist(sdist), sdist))


def _given(directory: Path) -> Build:
    """The build whose files lie in a directory."""
    archives = []
    for suffix, read in (".whl", _read_wheel), (".tar.gz", _read_sdist):
        paths = sorted(directory.glob(f"*{suffix}"))
        if len(paths) != 1:
            raise Trouble(f"{directory} has {len(paths)} files *{suffix}, not one")
        try:
            data = paths[0].read_bytes()
            archives.append(Archive(paths[0].name, data, read(data)))
        except Exception as error:  # whatever is wrong with the file
            raise Trouble(f"{paths[0]} cannot be read: {type(error).__name__}: {error}") from None
    return Build(*archives)


# The edits: what a case changes in the members of a file.


def _member(members: list[Member], name: str) -> Member:
    found = [member for member in members if member.name == name]
    if len(found) != 1:
        raise Trouble(f"the cases need the member {name} once in each build, and in one it is there {len(found)} times")
    return found[0]


def _edit(name: str, **values: Any) -> Edit:
    """The member of that name gets other values; a function gives the new value for the old one."""

    def edit(members: list[Member]) -> list[Member]:
        old = _member(members, name)
        new = dataclasses.replace(old, **{
            field: value(getattr(old, field)) if callable(value) else value for field, value in values.items()
        })
        if new == old:
            raise Trouble(f"a case changes nothing in {name}")
        return [new if member is old else member for member in members]

    return edit


def _every(**values: Any) -> Edit:
    return lambda members: [dataclasses.replace(member, **values) for member in members]


def _all_of(*edits: Edit) -> Edit:
    """One edit after the other."""

    def edit(members: list[Member]) -> list[Member]:
        for one in edits:
            members = one(members)
        return members

    return edit


def _more(name: str, content: bytes, like: str) -> Edit:
    """A member more, like another one but for its name and its content."""
    return lambda members: [*members, dataclasses.replace(_member(members, like), name=name, content=content)]


def _less(name: str) -> Edit:
    return lambda members: [member for member in members if member is not _member(members, name)]


def _twice(name: str) -> Edit:
    return lambda members: [*members, _member(members, name)]


def _damaged(data: bytes, place: int, bits: int = 1) -> bytes:
    """The data with one byte changed."""
    return data[:place] + bytes([data[place] ^ bits]) + data[place + 1:]


def _amid(data: bytes) -> bytes:
    return _damaged(data, len(data) // 2)


# The cases.


class Case(NamedTuple):
    """What lies in the directories kept and built, and what the script has to make of it."""

    code: int
    kept: Files
    built: Files
    #: What each reason that it gives begins with, in their order.
    reasons: tuple[str, ...]
    #: What it says besides, and what it may not say.
    says: tuple[str, ...]
    never: tuple[str, ...]
    arguments: tuple[str, ...]
    #: Options of Python.
    options: tuple[str, ...]


def _nature(kept: list[Member], built: list[Member]) -> tuple[str, ...]:
    """What the script says of two lists of the same members of which only times, owners and modes differ."""
    pairs = [(old, _member(built, old.name)) for old in kept]
    modes = collections.Counter((old.mode & 0o777, new.mode & 0o777) for old, new in pairs)
    differ = {
        "the time": sum(old.time != new.time for old, new in pairs),
        "the owner": sum(old.owner != new.owner for old, new in pairs),
        **{f"who may read and write, {old:o} and {new:o}": n for (old, new), n in modes.items() if old != new},
    }
    files = sum(new.type == tarfile.REGTYPE for _, new in pairs)
    return (f"  compared {len(pairs)} members, {files} of them files; what differs by nature:\n",
            *(f"    {what} ({n} {'member' if n == 1 else 'members'})\n" for what, n in differ.items() if n))


def _shown(line: bytes, place: int) -> str:
    """The part of a line around its first byte that differs, as the script shows it."""
    return repr(line[max(place - 40, 0):place + 60])


def _cases(kept: Build, built: Build) -> dict[str, Case]:
    cases: dict[str, Case] = {}

    def case(name: str, code: int, of_kept: Files, of_built: Files, *reasons: str, says: tuple[str, ...] = (),
             never: tuple[str, ...] = (), arguments: tuple[str, ...] = ("kept", "built"),
             options: tuple[str, ...] = ()) -> None:
        if name in cases:
            raise Trouble(f"two cases have the name {name!r}")
        cases[name] = Case(code, of_kept, of_built, reasons, says, never, arguments, options)

    # The names of the files and of the members that the cases change, and what the script says of a member.

    wheel, sdist = kept.wheel.name, kept.sdist.name
    if (wheel, sdist) != (built.wheel.name, built.sdist.name):
        raise Trouble(f"the files of the two builds have other names: {built.wheel.name}, {built.sdist.name}")
    of_wheel, of_sdist = (sorted(member.name for member in archive.members) for archive in kept)
    WHEEL = next((name for name in of_wheel if re.fullmatch(r"[^/]+\.dist-info/WHEEL", name)), "*.dist-info/WHEEL")
    RECORD = WHEEL.removesuffix("WHEEL") + "RECORD"
    module = max((name for name in of_wheel if name.endswith(".py")), default="*.py",
                 key=lambda name: len(_member(kept.wheel.members, name).content))
    top = sdist.removesuffix(".tar.gz")
    readme, tests, conftest = f"{top}/README.md", f"{top}/tests", f"{top}/tests/conftest.py"

    def in_wheel(name: str, what: str) -> str:
        return f"{wheel}: {name!r} {what}"

    def in_sdist(name: str, what: str) -> str:
        return f"{sdist}: {name!r} {what}"

    other = "has other contents, first in line "
    wrong_record = {side: in_wheel(RECORD, f"does not give the hash and the size of {WHEEL!r} in the {side} file")
                    for side in ("kept", "built")}

    # The version of setuptools in WHEEL, and the line of WHEEL in RECORD.

    def version_of(build: Build) -> bytes:
        content = _member(build.wheel.members, WHEEL).content
        found = re.findall(rb"^Generator: setuptools \(([^\s()]+)\)$", content, re.MULTILINE)
        if len(found) != 1:
            raise Trouble(f"{WHEEL} does not name one version of setuptools")
        return found[0]

    def builder(new: bytes) -> Edit:
        """Another builder in the place of setuptools and its version."""
        return _edit(WHEEL, content=lambda text: re.sub(rb"setuptools \([^\s()]+\)", lambda _: new, text))

    def record(form: bytes) -> Edit:
        """The line of WHEEL in RECORD, in a form (RIGHT), for the WHEEL beside it."""

        def edit(members: list[Member]) -> list[Member]:
            content = _member(members, WHEEL).content
            line = form % (_values(WHEEL, content) | {b"wrong": _values(WHEEL, content + b"x")[b"sha256"]})
            return _edit(RECORD, content=lambda text: re.sub(
                rb"^%b,.*" % re.escape(WHEEL.encode()), lambda _: line, text, flags=re.MULTILINE))(members)

        return edit

    def of_record(old: bytes, new: bytes) -> Edit:
        return _edit(RECORD, content=lambda text: text.replace(old, new))

    no_line = _all_of(record(b"no line"), of_record(b"no line\n", b""))
    other_line = of_record(b"%b,sha256=" % module.encode(), b"%b,sha256=X" % module.encode())
    version = version_of(kept)
    other_version = builder(b"setuptools (99.0)")
    follows = _all_of(other_version, record(RIGHT))
    of_version = (f"    the line Generator of WHEEL, Generator: setuptools ({version.decode()}) and "
                  "Generator: setuptools (99.0) (1 member)\n", "    the line of WHEEL in RECORD (1 member)\n")

    # What differs by nature.

    as_kept, as_built = kept.files() | {"SHA256SUMS": b"of the two files\n"}, built.files()
    case("the two builds as they are", 0, as_kept, as_built, says=(
        *_nature(kept.wheel.members, built.wheel.members), *_nature(kept.sdist.members, built.sdist.members),
        *(f"{side}: {Path(side, name)}, {len(data)} bytes, SHA-256 {hashlib.sha256(data).hexdigest()}\n"
          for side, build in (("kept", kept), ("built", built)) for name, data, _ in build)),
         never=("    nothing", "(0 members)"))
    if version_of(built) != version:  # each other case has a change of its own, and no other version besides
        members = _all_of(builder(b"setuptools (%b)" % version), record(RIGHT))(built.wheel.members)
        built = built._replace(wheel=Archive(wheel, _write_wheel(members), members))
        as_built = built.files()
    case("one version of setuptools", 0, as_kept, as_built, never=("the line Generator", "the line of WHEEL"))
    case("no SHA256SUMS beside the kept files", 0, kept.files(), as_built)
    packed = {wheel: _write_wheel(kept.wheel.members, zipfile.ZIP_STORED),
              sdist: gzip.compress(gzip.decompress(kept.sdist.data))}
    case("the members of the kept files, packed in another way", 0, as_kept, packed,
         says=tuple(f"{_nature(archive.members, archive.members)[0]}    nothing\n" for archive in kept))
    case("the files written anew without a change", 0, as_kept, built.files(list, list))
    case("the members in another order", 0, as_kept, built.files(lambda m: m[::-1], lambda m: m[:1] + m[:0:-1]))
    case("a wheel that is not compressed", 0, as_kept,
         as_built | {wheel: _write_wheel(built.wheel.members, zipfile.ZIP_STORED)})
    of_module, of_readme, of_tests = (_member(members, name).mode & 0o777 for members, name in (
        (kept.wheel.members, module), (kept.sdist.members, readme), (kept.sdist.members, tests)))
    case("another time and another owner of every member, and another mode of a file", 0, as_kept, built.files(
        _all_of(_every(time=(2000, 1, 1, 0, 0, 0)), _edit(module, mode=stat.S_IFREG | 0o400)),
        _all_of(_every(time=1, owner=(9, 9, "x", "x")), _edit(readme, mode=0o400))), says=(
        f"    the time ({len(of_wheel)} members)\n", f"    who may read and write, {of_module:o} and 400 (1 member)\n",
        f"    the time ({len(of_sdist)} members)\n", f"    the owner ({len(of_sdist)} members)\n",
        f"    who may read and write, {of_readme:o} and 400 (1 member)\n"))
    owners = [_edit(name, owner=lambda owner, n=n: (*owner[:n], owner[n] + type(owner[n])(1), *owner[n + 1:]))
              for n, name in enumerate((top, readme, tests, conftest))]
    case("another user id, group id, user name and group name, each in a member of its own", 0, as_kept,
         as_built | {sdist: _write_sdist(_all_of(*owners)(kept.sdist.members))}, says=("    the owner (4 members)\n",))
    case("the setuid bit of a file", 0, as_kept, built.files(
        _edit(module, mode=lambda mode: mode | stat.S_ISUID), _edit(readme, mode=lambda mode: mode | stat.S_ISUID)),
         never=(f" and {_member(built.sdist.members, readme).mode | stat.S_ISUID:o} (",))
    case("a file that everybody may execute in one build, and its owner alone in the other", 0,
         kept.files(_edit(module, mode=stat.S_IFREG | 0o755)), built.files(_edit(module, mode=stat.S_IFREG | 0o744)),
         says=("    who may read and write, 755 and 744 (1 member)\n",))
    case("a directory that nobody may enter", 0, as_kept, built.files(sdist=_edit(tests, mode=0o600)),
         says=(f"    who may read and write, {of_tests:o} and 600 (1 member)\n",))
    case("another version of setuptools, which RECORD follows", 0, as_kept, built.files(follows), says=of_version)
    case("a version of setuptools that is no text", 0, as_kept,
         built.files(_all_of(builder(b"setuptools (\xff)"), record(RIGHT))),
         says=(" and Generator: setuptools (", of_version[1]))
    for algorithm in b"sha384", b"sha512":
        line = record(RIGHT.replace(b"sha256", algorithm))
        case(f"another version, and {algorithm.decode()} in RECORD on both sides", 0, kept.files(line),
             built.files(_all_of(other_version, line)), says=of_version)
        case(f"another version, and {algorithm.decode()} in RECORD on one side", 0, as_kept,
             built.files(_all_of(other_version, line)), says=of_version)

    # Another member, content, kind, target or executable bit.

    in_the_module, in_the_readme = _edit(module, content=_amid), _edit(readme, content=_amid)
    case("a changed byte in the wheel", 1, as_kept, built.files(in_the_module), in_wheel(module, other))
    case("a changed byte in the sdist", 1, as_kept, built.files(sdist=in_the_readme), in_sdist(readme, other))
    case("a changed byte in each of the two files", 1, as_kept, built.files(in_the_module, in_the_readme),
         in_wheel(module, other), in_sdist(readme, other))
    case("a member more in the wheel", 1, as_kept, built.files(_more("more.py", b"x = 1\n", module)),
         in_wheel("more.py", "is only in the built file"), says=_nature(kept.wheel.members, built.wheel.members)[:1])
    case("a member less in the wheel", 1, as_kept, built.files(_less(module)),
         in_wheel(module, "is only in the kept file"),
         says=_nature(_less(module)(kept.wheel.members), built.wheel.members)[:1])
    case("a member more in the sdist", 1, as_kept, built.files(sdist=_more(f"{tests}/more.py", b"x = 1\n", readme)),
         in_sdist(f"{tests}/more.py", "is only in the built file"))
    case("a member less in the sdist", 1, as_kept, built.files(sdist=_less(readme)),
         in_sdist(readme, "is only in the kept file"))
    case("a wheel without members", 1, as_kept, built.files(lambda _: []),
         *(in_wheel(name, "is only in the kept file") for name in of_wheel))
    case("an sdist without members", 1, as_kept, built.files(sdist=lambda _: []),
         *(in_sdist(name, "is only in the kept file") for name in of_sdist))
    case("a wheel without WHEEL", 1, as_kept, built.files(_less(WHEEL)), in_wheel(WHEEL, "is only in the kept file"))
    case("a kept wheel without WHEEL", 1, kept.files(_less(WHEEL)), as_built,
         in_wheel(WHEEL, "is only in the built file"))
    case("a name that the output cannot show", 1, as_kept, built.files(_more("\N{WATER WAVE}.py", b"x = 1\n", module)),
         in_wheel("?.py", "is only in the built file"), options=("-X", "utf8=0"))
    case("a name twice in the wheel", 1, as_kept, built.files(_twice(module)),
         in_wheel(module, "comes 2 times in the built file"))
    case("a name twice in the kept wheel", 1, kept.files(_twice(module)), as_built,
         in_wheel(module, "comes 2 times in the kept file"))
    case("a name twice in the sdist", 1, as_kept, built.files(sdist=_twice(readme)),
         in_sdist(readme, "comes 2 times in the built file"))
    for what, kind, type_ in (
        ("a link", "symbolic link", stat.S_IFLNK), ("a directory", "directory", stat.S_IFDIR),
        ("a pipe", "member of the type 10000", stat.S_IFIFO),
    ):
        case(f"{what} in the place of a file, wheel", 1, as_kept, built.files(_edit(module, mode=type_ | 0o644)),
             in_wheel(module, f"is a file in the kept file and a {kind} in the built one"))
    for what, kind, type_ in (
        ("a link", "symbolic link", tarfile.SYMTYPE), ("a hard link", "hard link", tarfile.LNKTYPE),
        ("a directory", "directory", tarfile.DIRTYPE), ("a pipe", "member of the type b'6'", tarfile.FIFOTYPE),
    ):
        case(f"{what} in the place of a file, sdist", 1, as_kept,
             built.files(sdist=_edit(readme, type=type_, content=b"")),
             in_sdist(readme, f"is a file in the kept file and a {kind} in the built one"), in_sdist(readme, other))
    of_links = []
    for member in sorted(kept.sdist.members, key=lambda member: member.name):
        kind = "directory" if member.type == tarfile.DIRTYPE else "file"
        of_links.append(in_sdist(member.name, f"is a {kind} in the kept file and a symbolic link in the built one"))
        of_links += [in_sdist(member.name, other)] * bool(member.content)
    case("a link in the place of each member, sdist", 1, as_kept,
         built.files(sdist=_every(type=tarfile.SYMTYPE, content=b"")), *of_links)
    case("a directory in both wheels, in one by its name alone", 0, kept.files(
        _all_of(_more("more/", b"", module), _edit("more/", mode=stat.S_IFDIR | 0o755))),
         built.files(_more("more/", b"", module)))
    link_to_a, link_to_b = (_edit(module, mode=stat.S_IFLNK | 0o644, content=target) for target in (b"a", b"b"))
    case("another target of a link, wheel", 1, kept.files(link_to_a), built.files(link_to_b), in_wheel(module, other))
    link_to_a, link_to_b = (_edit(readme, type=tarfile.SYMTYPE, content=b"", target=target) for target in ("a", "b"))
    case("the same link on both sides, sdist", 0, kept.files(sdist=link_to_a), built.files(sdist=link_to_a))
    case("another target of a link, sdist", 1, kept.files(sdist=link_to_a), built.files(sdist=link_to_b),
         in_sdist(readme, "links to 'a' in the kept file and to 'b' in the built one"))
    without_type, executable = _edit(module, mode=0o755), _edit(module, mode=stat.S_IFREG | 0o755)
    case("a member without a type in the wheel, executable by its mode", 1,
         kept.files(executable), built.files(without_type),
         in_wheel(module, "is a file in the kept file and a member of the type 0 in the built one"))
    case("a member without a type in the kept wheel, executable by its mode", 1,
         kept.files(without_type), built.files(executable),
         in_wheel(module, "is a member of the type 0 in the kept file and a file in the built one"))
    case("an executable bit in the wheel", 1, as_kept, built.files(_edit(module, mode=stat.S_IFREG | 0o744)),
         in_wheel(module, "is executable in the built file alone"))
    case("an executable bit in the kept wheel", 1, kept.files(executable), as_built,
         in_wheel(module, "is executable in the kept file alone"))
    case("an executable bit in the sdist", 1, as_kept, built.files(sdist=_edit(readme, mode=0o755)),
         in_sdist(readme, "is executable in the built file alone"))
    case("an executable bit of the others alone, sdist", 1, as_kept, built.files(sdist=_edit(readme, mode=0o645)),
         in_sdist(readme, "is executable in the built file alone"))

    # WHEEL and RECORD.

    for text in (b"flit 3.12.0", b"bdist_wheel (%b)" % version, b"setuptools-fork (%b)" % version,
                 b"setuptools %b" % version, b"setuptools (%b) x" % version, b" setuptools (%b)" % version):
        case(f"another builder, {text.decode()!r}, which RECORD follows", 1, as_kept,
             built.files(_all_of(builder(text), record(RIGHT))), in_wheel(WHEEL, other))
    case("another builder in the kept wheel, which RECORD follows", 1,
         kept.files(_all_of(builder(b"flit 3.12.0"), record(RIGHT))), as_built, in_wheel(WHEEL, other))
    for what, change in {
        "another line in WHEEL": lambda text: text.replace(b"Purelib: true", b"Purelib: false"),
        "a second line Generator in WHEEL": lambda text: re.sub(b"(Generator: .*\n)", rb"\1\1", text),
        "an empty line in the place of Generator in WHEEL": lambda text: re.sub(b"Generator: .*", b"", text),
        "another version and a line more in WHEEL": lambda text: text.replace(version, b"99.0") + b"\n",
    }.items():
        case(f"{what}, which RECORD follows", 1, as_kept,
             built.files(_all_of(_edit(WHEEL, content=change), record(RIGHT))), in_wheel(WHEEL, other))
    inner = "a/b.dist-info/WHEEL"
    case("another version in the WHEEL of a package inside of the wheel", 1,
         kept.files(_more(inner, b"Generator: setuptools (1)\n", module)),
         built.files(_more(inner, b"Generator: setuptools (2)\n", module)), in_wheel(inner, other))
    case("another version, which RECORD does not follow", 1, as_kept, built.files(other_version), wrong_record["built"])
    case("the line of WHEEL in RECORD alone", 1, as_kept, built.files(record(RIGHT.replace(b"=", b"=X"))),
         wrong_record["built"], in_wheel(RECORD, other))
    case("the line of another member in RECORD", 1, as_kept, built.files(other_line), in_wheel(RECORD, other))
    case("another version, which RECORD follows, and in it the line of another member", 1, as_kept,
         built.files(_all_of(follows, other_line)), in_wheel(RECORD, other))
    case("another version, which RECORD follows, and a line more in it", 1, as_kept,
         built.files(_all_of(follows, _edit(RECORD, content=lambda text: text + b"x,,\n"))), in_wheel(RECORD, other))
    case("another version, and an empty line for WHEEL in RECORD", 1, as_kept,
         built.files(_all_of(other_version, record(b""))), wrong_record["built"], in_wheel(RECORD, other))
    case("another version, and no line for WHEEL in RECORD on both sides", 1, kept.files(no_line),
         built.files(_all_of(other_version, no_line)), *wrong_record.values())
    case("another version, and no RECORD on both sides", 1, kept.files(_less(RECORD)),
         built.files(_all_of(other_version, _less(RECORD))), *wrong_record.values())
    for what, form in {
        "a wrong hash": b"%(name)b,sha256=%(wrong)b,%(size)b",
        "a wrong size": b"%(name)b,sha256=%(sha256)b,1%(size)b",
        "no hash and no size": b"%(name)b,,",
        "no size": b"%(name)b,sha256=%(sha256)b,",
        "a hash that no wheel gives": b"%(name)b,md5=%(md5)b,%(size)b",
        "a hash with its padding": b"%(name)b,sha256=%(sha256)b=,%(size)b",
        "a field more before the hash": b"%(name)b,x,sha256=%(sha256)b,%(size)b",
        "a field more behind the size": b"%(name)b,sha256=%(sha256)b,%(size)b,x",
        "zeros before the size": b"%(name)b,sha256=%(sha256)b,000%(size)b",
        "a size of 5000 digits": b"%(name)b,sha256=%(sha256)b," + b"9" * 5000,
        "its line twice": RIGHT + b"\n" + RIGHT,
    }.items():
        line, more = record(form), [in_wheel(RECORD, other)] * (what == "its line twice")
        case(f"another version, and {what} for WHEEL in RECORD", 1, as_kept,
             built.files(_all_of(other_version, line)), wrong_record["built"], *more)
        case(f"another version, and {what} for WHEEL in the kept RECORD", 1,
             kept.files(_all_of(other_version, line)), as_built, wrong_record["kept"], *more)
        case(f"{what} for WHEEL in RECORD on both sides", 1, kept.files(line), built.files(line),
             *wrong_record.values())

    # The place of a difference, which the script shows.

    text = _member(built.sdist.members, readme).content
    lines = text.split(b"\n")
    number, long = max(enumerate(lines), key=lambda item: len(item[1]))
    if len(long) < 300 or not lines[0] or lines[-1]:
        raise Trouble(f"{readme} has no line of 300 bytes, an empty first line, or no end of its last line")

    def place(name: str, new: bytes, line: int, byte: int, was: str, is_: str) -> None:
        case(name, 1, as_kept, built.files(sdist=_edit(readme, content=new)), in_sdist(
            readme, f"{other}{line + 1} at byte {byte + 1}, {was} in the kept file and {is_} in the built one"))

    for name, byte, new in (
        ("a changed byte far into a long line", len(long) // 2, _amid(long)),
        ("a changed byte near the beginning of a long line", 5, _damaged(long, 5)),
        ("a long line that goes on", len(long), long + b" more"),
        ("a long line that is cut off", len(long) // 2, long[:len(long) // 2]),
    ):
        place(name, b"\n".join([*lines[:number], new, *lines[number + 1:]]), number, byte,
              _shown(long, byte), _shown(new, byte))
    place("a changed first byte", _damaged(text, 0), 0, 0, _shown(lines[0], 0), _shown(_damaged(lines[0], 0), 0))
    place("a line more at the end", text + b"one more\n", len(lines) - 1, 0, "b''", "b'one more'")
    place("a line less at the end", text[:-1], len(lines) - 1, 0, "b''", "no such line")

    # The names of the two files, and what lies beside them.

    earlier, later, latest = ([name.replace(f"-{wheel.split('-')[1]}", f"-{other}") for name in (wheel, sdist)]
                              for other in ("0.0.1", "99.0", "99.1"))
    if not (earlier[0] < wheel < later[0] and earlier[1] < sdist < later[1]):
        raise Trouble(f"the version of {wheel} does not come between 0.0.1 and 99.0")
    case("another version in the name of the wheel", 1, as_kept, {later[0]: built.wheel.data, sdist: built.sdist.data},
         f"the kept file is {wheel}, the built one {later[0]}")
    case("another version in the name of the sdist", 1, as_kept, {wheel: built.wheel.data, later[1]: built.sdist.data},
         f"the kept file is {sdist}, the built one {later[1]}")
    # Written in this order, the first by its name comes first neither where a directory lists the oldest file first
    # nor where it lists the newest first.
    three = {name: built.wheel.data for name in (later[0], earlier[0], latest[0])}
    case("three wheels of other versions in the place of that of the workflow", 1, as_kept,
         three | {sdist: built.sdist.data}, f"the kept file is {wheel}, the built one {earlier[0]}",
         *(f"built has {name!r} beside its two files" for name in (later[0], latest[0])))
    for what, name, data in (
        ("the wheel of an earlier version", earlier[0], built.wheel.data),
        ("the wheel of a later version", later[0], built.wheel.data),
        ("the sdist of an earlier version", earlier[1], built.sdist.data),
        ("the sdist of a later version", later[1], built.sdist.data),
        ("a zip file", f"{top}.zip", b"x"), ("a file of another kind", "notes.txt", b"x"),
        ("a directory", "more", None),
    ):
        case(f"{what} beside the files of the workflow", 1, as_kept, as_built | {name: data},
             f"built has {name!r} beside its two files")
        case(f"{what} beside the kept files", 2, as_kept | {name: data}, as_built,
             f"kept has {name!r} beside its two files")
    case("SHA256SUMS beside the files of the workflow", 1, as_kept, as_built | {"SHA256SUMS": b"x"},
         "built has 'SHA256SUMS' beside its two files")

    # What the script cannot compare, and an sdist of more than one gzip part.

    def on_each_side(what: str, code: int, name: str, change: Callable[[bytes], bytes], *reasons: str,
                     says: tuple[str, ...] = ()) -> None:
        """Two cases, in which the file of that name is changed in the kept build and in that of the workflow."""
        for side in "kept", "built":
            of_kept = as_kept | {name: change(as_kept[name])} if side == "kept" else as_kept
            of_built = as_built | {name: change(as_built[name])} if side == "built" else as_built
            case(f"{what}, {side}", code, of_kept, of_built, *(
                reason.replace("PATH", str(Path(side, name))).replace("SIDE", side) for reason in reasons), says=says)

    def inside(data: bytes) -> bytes:
        """A damaged byte amid what is compressed: in a wheel, amid its largest member."""
        if not zipfile.is_zipfile(io.BytesIO(data)):
            return _damaged(data, len(data) // 2, 0xFF)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            largest = max(archive.infolist(), key=lambda info: info.compress_size)
        name = largest.filename.encode()
        return _damaged(data, data.index(name, largest.header_offset) + len(name) + largest.compress_size // 2, 0xFF)

    for a_file, name, cut_off, lacks in (
        ("a wheel", wheel, "PATH cannot be read: BadZipFile: ", "has no file *.tar.gz"),
        ("an sdist", sdist, "PATH cannot be read: EOFError: the file is cut off", "has no file *.whl"),
    ):
        case(f"{a_file} alone on the side of the workflow", 2, as_kept, {name: as_built[name]}, f"built {lacks}")
        case(f"{a_file} alone on the side of the kept files", 2, {name: as_kept[name]}, as_built, f"kept {lacks}")
        on_each_side(f"{a_file} that is no archive", 2, name, lambda _: b"hello\n" * 100, "PATH cannot be read: ")
        on_each_side(f"{a_file} that is empty", 2, name, lambda _: b"", "PATH cannot be read: ")
        on_each_side(f"{a_file} with a damaged byte inside", 2, name, inside, "PATH cannot be read: ")
        on_each_side(f"{a_file} cut in half", 2, name, lambda data: data[:len(data) // 2], cut_off)
        on_each_side(f"{a_file} without its last four bytes", 2, name, lambda data: data[:-4], cut_off)
        case(f"{a_file} that is the same on both sides", 2, as_kept, as_built | {name: as_kept[name]},
             f"{name} is the same on both sides, byte for byte")
    on_each_side("an sdist that is packed twice", 2, sdist, gzip.compress, "PATH cannot be read: ReadError: ")
    on_each_side("an sdist that zlib has packed, not gzip", 2, sdist, lambda data: zlib.compress(gzip.decompress(data)),
                 "PATH cannot be read: error: ")

    def in_two_parts(data: bytes) -> bytes:
        archive = gzip.decompress(data)
        return b"".join(gzip.compress(half) for half in (archive[:len(archive) // 2], archive[len(archive) // 2:]))

    def another_conftest(data: bytes, between: bytes = b"") -> bytes:
        """The sdist without its end mark, and behind it a gzip part with another conftest.py."""
        archive = gzip.decompress(data).rstrip(b"\0")
        archive += b"\0" * (-len(archive) % tarfile.BLOCKSIZE)
        member = _member(_read_sdist(data), conftest)
        more = _write_sdist([dataclasses.replace(member, content=member.content + b"x = 1\n")])
        return gzip.compress(archive) + between + more

    on_each_side("an sdist in two gzip parts", 0, sdist, in_two_parts, says=(f"  compared {len(of_sdist)} members, ",))
    on_each_side("a further gzip part with another conftest.py", 1, sdist, another_conftest,
                 in_sdist(conftest, "comes 2 times in the SIDE file"), in_sdist(conftest, other))
    for what, change in {
        "zero bytes and a further gzip part": lambda data: another_conftest(data, b"\0" * 512),
        "zero bytes": lambda data: data + b"\0" * 512, "other bytes": lambda data: data + b"more",
        "the beginning of a gzip part": lambda data: data + data[:len(data) // 2],
    }.items():
        on_each_side(f"{what} behind the end of the sdist", 2, sdist, change, "PATH cannot be read: ")

    the_same = [f"{name} is the same on both sides, byte for byte" for name in (wheel, sdist)]
    case("a changed byte in a copy of the kept wheel, beside the kept sdist", 2, as_kept, kept.files(in_the_module),
         in_wheel(module, other), the_same[1])
    case("a directory by the name of the wheel", 2, as_kept, as_built | {wheel: None},
         f"{Path('built', wheel)} cannot be read: ")
    case("an empty directory", 2, as_kept, {}, "built has no file *.whl", "built has no file *.tar.gz")
    case("the kept directory twice", 2, kept.files(), as_built, *the_same, arguments=("kept", "kept"))
    case("the directory of the workflow twice", 2, as_kept, as_built, *the_same, arguments=("built", "built"))
    for what, path in ("a path that is not there", "nothing"), ("a file in the place of a directory", f"built/{wheel}"):
        path = str(Path(path))
        case(what, 2, as_kept, as_built, f"{path} cannot be read: [", f"{path} has no file *.whl",
             f"{path} has no file *.tar.gz", arguments=("kept", path))
    for what, arguments in ("no directory is given", ()), ("one directory is given", ("kept",)):
        case(what, 2, as_kept, as_built, arguments=arguments, says=("\nUsage\n", "\nExit codes\n"))
    return cases


_CHECK = "if len(found) != 1 or found[0] not in right_lines(wheel, content):"
#: The changes of the script, each of which breaks one rule of it: what stands in the place of a text that is in it
#: once, by the name of the change.
CHANGES: dict[str, dict[str, str]] = {
    # The members of the two archives.
    'self.kind == "file" and bool(self.mode & 0o111)': {
        "only its owner's bit makes a file executable": 'self.kind == "file" and bool(self.mode & 0o100)',
        "a directory can be executable": "bool(self.mode & 0o111)",
    },
    "kinds = {stat.S_IFREG:": {"a member of the wheel without a type is a file": 'kinds = {0: "file", stat.S_IFREG:'},
    'stat.S_IFLNK: "symbolic link"': {"a link in the wheel is a file": 'stat.S_IFLNK: "file"'},
    'stat.S_IFDIR: "directory", ': {"a directory in the wheel is told by its name alone": ""},
    '"directory" if info.is_dir() else kinds.get(': {
        "a directory in the wheel is told by its mode alone": "kinds.get(",
    },
    'f"member of the type {type_:o}")': {"every other type in the wheel is the same": '"member of another type")'},
    "mode & 0o777, archive.read(info),": {
        "the setuid bit is compared, wheel": "mode & 0o777, archive.read(info) + bytes([mode >> 9 & 7]),",
    },
    "while data:": {
        "what is behind the end of the sdist and is no gzip part is passed over":
            'while data.startswith(b"\\x1f\\x8b"):',
    },
    "if not stream.eof:": {"an sdist that is cut off at its end is whole": "if False:"},
    "data = stream.unused_data": {
        "only the first gzip part is read": 'data = b""',
        "zero bytes behind a gzip part are passed over": 'data = stream.unused_data.lstrip(b"\\0")',
    },
    ', mode="r:") as archive:': {"an sdist that is packed twice can be read": ") as archive:"},
    '"hard link" if info.islnk()': {
        "a hard link is a symbolic one": '"symbolic link" if info.islnk()',
        "every other type in the sdist is a hard link": '"hard link" if True',
    },
    "Member(kind, info.linkname, info.mode & 0o777, content,": {
        "the target of a link in the sdist is not read": 'Member(kind, "", info.mode & 0o777, content,',
        "the setuid bit is compared, sdist":
            "Member(kind, info.linkname, info.mode & 0o777, content + bytes([info.mode >> 9 & 7]),",
        "the setuid bit is named, sdist": "Member(kind, info.linkname, info.mode, content,",
    },
    'READERS = {".whl": read_wheel, ".tar.gz": read_sdist}': {
        "only the wheel is compared": 'READERS = {".whl": read_wheel}',
        "only the sdist is compared": 'READERS = {".tar.gz": read_sdist}',
    },
    "owner = (info.uid, info.gid, info.uname, info.gname)": {
        "the owner is the user alone": "owner = (info.uid, info.uname)",
        "the owner is the two numbers alone": "owner = (info.uid, info.gid)",
        "the owner is the two names alone": "owner = (info.uname, info.gname)",
    },
    # The place that it shows of a line.
    "byte = 0 if None in pair else sum(": {"a line that is missing is not looked at": "byte = sum("},
    "lambda two: two[0] == two[1]": {"the end of the shorter line for the place that differs": "lambda two: True"},
    "line[max(byte - 40, 0):byte + 60]": {
        "a line is shown from its beginning": "line[:byte + 60]",
        "the first hundred bytes of a line are shown": "line[:100]",
        "nothing is shown before the first byte that differs": "line[byte:byte + 60]",
        "a place before the beginning of the line is counted from its end": "line[byte - 40:byte + 60]",
    },
    "at byte {byte + 1},": {"the place in the line is counted from 0": "at byte {byte},"},
    # Which lines may differ, and the line of WHEEL in RECORD.
    'r"[^/]+\\.dist-info/WHEEL"': {"WHEEL of any place": 'r".+\\.dist-info/WHEEL"'},
    'rb"Generator: setuptools \\([^\\s()]+\\)"': {
        "any builder": 'rb"Generator: .*"',
        "any line of WHEEL": 'rb".*"',
        "a builder whose name begins with setuptools": 'rb"Generator: setuptools.*"',
        "a line that begins as Generator does": 'rb"Generator: setuptools \\([^\\s()]+\\).*"',
    },
    'for algorithm in "sha256", "sha384", "sha512":': {
        "sha256 alone is a hash": 'for algorithm in ("sha256",):',
        "any hash is one": 'for algorithm in "md5", "sha1", "sha256", "sha384", "sha512":',
    },
    '.digest()).rstrip(b"=")': {"a right hash has its padding": ".digest())"},
    "return len(a) == len(b) and all(": {"the number of the lines is not compared": "return all("},
    "pattern.fullmatch(x) and pattern.fullmatch(y)": {
        "the pattern on one side is enough": "pattern.fullmatch(x) or pattern.fullmatch(y)",
        "the pattern on the kept side is enough": "pattern.fullmatch(x)",
        "the pattern on the built side is enough": "pattern.fullmatch(y)",
    },
    "filter(WHEEL.fullmatch, old.keys() & new.keys())": {
        "WHEEL is in both files": "filter(WHEEL.fullmatch, old.keys() | new.keys())",
    },
    'line.decode(errors="replace")': {"the version of setuptools is text": "line.decode()"},
    "if a != b and differ_only_in(GENERATOR, a, b):": {
        "no line Generator may differ": "if False:",
        "the line Generator is named where WHEEL is the same": "if differ_only_in(GENERATOR, a, b):",
    },
    'for side, text, content in ("kept", records[0], a), ("built", records[1], b):': {
        "RECORD is checked on the kept side alone": 'for side, text, content in [("kept", records[0], a)]:',
        "RECORD is checked on the built side alone": 'for side, text, content in [("built", records[1], b)]:',
        "RECORD is checked against the WHEEL of the other side":
            'for side, text, content in ("kept", records[0], b), ("built", records[1], a):',
    },
    _CHECK: {
        "RECORD is not checked": "if False:",
        "the line of WHEEL may be missing or come twice":
            "if any(line not in right_lines(wheel, content) for line in found):",
        "the line of WHEEL may be missing":
            "if len(found) > 1 or any(line not in right_lines(wheel, content) for line in found):",
        "the line of WHEEL may come twice":
            "if not found or any(line not in right_lines(wheel, content) for line in found):",
        "one right line of WHEEL is enough": "if not any(line in right_lines(wheel, content) for line in found):",
        "the size is not compared":
            'if len(found) != 1 or found[0].rpartition(b",")[0] not in '
            '[line.rpartition(b",")[0] for line in right_lines(wheel, content)]:',
        "the hash is not compared":
            'if len(found) != 1 or re.sub(rb"=[^,]*", b"", found[0]) not in '
            '[re.sub(rb"=[^,]*", b"", line) for line in right_lines(wheel, content)]:',
        "a field more before the hash is passed over":
            'if len(found) != 1 or found[0].rpartition(b",sha")[2] not in '
            '[line.rpartition(b",sha")[2] for line in right_lines(wheel, content)]:',
        "what stands behind the size is passed over":
            "if len(found) != 1 or not any(found[0].startswith(line) for line in right_lines(wheel, content)):",
        "zeros before the size are passed over":
            'if len(found) != 1 or re.sub(rb",0+", b",", found[0]) not in right_lines(wheel, content):',
        "a hash with its padding is right":
            'if len(found) != 1 or found[0].replace(b"=,", b",") not in right_lines(wheel, content):',
    },
    "if a != b and differ_only_in(of_wheel, *records):": {
        "any line of RECORD may differ where WHEEL does": "if a != b:",
        "the line of WHEEL in RECORD may not differ": "if False:",
        "the line of WHEEL in RECORD is named where WHEEL is the same": "if differ_only_in(of_wheel, *records):",
    },
    # What is compared of the members.
    'for side, members in ("kept", kept), ("built", built):': {
        "a name twice is looked for in the kept file alone": 'for side, members in [("kept", kept)]:',
        "a name twice is looked for in the built file alone": 'for side, members in [("built", built)]:',
    },
    "if times > 1:": {"a name may come twice": "if times > 2:"},
    "for name in sorted(old.keys() ^ new.keys()):": {
        "the members of one file alone come in another order":
            "for name in sorted(old.keys() ^ new.keys(), reverse=True):",
        "a member may be in one file alone": "for name in ():",
        "a member may be in the kept file alone": "for name in sorted(new.keys() - old.keys()):",
        "a member may be in the built file alone": "for name in sorted(old.keys() - new.keys()):",
    },
    "for name in sorted(old.keys() & new.keys()):": {
        "the members come in another order": "for name in sorted(old.keys() & new.keys(), reverse=True):",
    },
    "if a.kind != b.kind:": {"the kind is not compared": "if False:"},
    "elif a.target != b.target:": {"the target of a link is not compared": "elif False:"},
    "elif a.executable != b.executable:": {"the executable bit is not compared": "elif False:"},
    'natural[f"who may read and write, {a.mode:o} and {b.mode:o}"] += 1': {
        "who may read and write may not differ": 'wrong.append("who may read and write")',
    },
    "elif a.mode != b.mode:": {"who may read and write is named where it is the same": "else:"},
    "elif a.content != b.content:": {"the contents are not compared": "elif False:"},
    'natural["the time"] += a.time != b.time': {
        "the times may not differ": 'wrong += ["the time"] * (a.time != b.time)',
        "the times are not named": "pass",
    },
    'natural["the owner"] += a.owner != b.owner': {
        "the owner may not differ": 'wrong += ["the owner"] * (a.owner != b.owner)',
        "the owner is not named": "pass",
    },
    "return wrong, +natural": {"what differs in no member is named": "return wrong, natural"},
    # The files in the two directories, and what it says.
    'sys.stdout.reconfigure(errors="replace")': {"a character that the output lacks ends the script": "pass"},
    'unable.append(f"{directory} cannot be read: {error}")': {"a directory that cannot be read is passed over": "pass"},
    'names["kept"] = [name for name in names["kept"] if name != "SHA256SUMS"]': {
        "SHA256SUMS may not lie beside the kept files": "pass",
        "SHA256SUMS may lie beside the files of the workflow":
            'names = {side: [name for name in names[side] if name != "SHA256SUMS"] for side in names}',
    },
    'unable.append(f"{directory} has no file *{suffix}")': {
        "a missing file is a difference": 'wrong.append(f"{directory} has no file *{suffix}")',
        "a missing file is passed over": "pass",
    },
    "(on_both_sides or candidates[side])[0]": {
        "the first of several wheels is taken": "candidates[side][0]",
        "the last of several wheels is taken": "candidates[side][-1]",
    },
    'print(f"{side}: {path}, ': {"the side of a file is not named": 'print(f"{path}, '},
    ", SHA-256 {hashlib.sha256(data[side]).hexdigest()}": {"the hash of a file is not named": ""},
    ", {len(data[side])} bytes": {"the size of a file is not named": ""},
    'unable.append(f"{path} cannot be read: {type(error).__name__}: {error}")': {
        "a file that cannot be read is a difference":
            'wrong.append(f"{path} cannot be read: {type(error).__name__}: {error}")',
        "a file that cannot be read is passed over": "pass",
    },
    'if len(files) == 2 and files["kept"] != files["built"]:': {"the names of the files are not compared": "if False:"},
    'if len(data) == 2 and data["kept"] == data["built"]:': {"the same file on both sides is passed over": "if False:"},
    """unable.append(f"{files['built']} is the same""": {
        "the same file on both sides is a difference": """wrong.append(f"{files['built']} is the same""",
    },
    """wrong += [f"{files['built']}: {what}" for what in otherwise]""": {
        "what differs otherwise is passed over": "pass",
    },
    'name in both and member.kind == "file"': {
        "a file that is in the built file alone counts as compared": 'member.kind == "file"',
        "a directory counts as a file": "name in both",
    },
    'print(f"  compared {len(both)} members': {"the number of the members is not named": 'print(f"  members'},
    """unable += [f"{directories['kept']} has""": {
        "anything may lie beside the kept files": """_ = [f"{directories['kept']} has""",
        "what lies beside the kept files is a difference": """wrong += [f"{directories['kept']} has""",
    },
    """wrong += [f"{directories['built']} has""": {
        "anything may lie beside the files of the workflow": """_ = [f"{directories['built']} has""",
        "what lies beside the files of the workflow stops the comparison":
            """unable += [f"{directories['built']} has""",
    },
    'print("    nothing")': {"it is not said that nothing differs by nature": "pass"},
    "        if reasons:\n": {"there is a title without a reason": "        if True:\n"},
    "code = 2 if unable else 1 if wrong else 0": {"1 goes before 2": "code = 1 if wrong else 2 if unable else 0"},
    "    return code\n": {"the exit code is always 0": "    return 0\n"},
}


def _run(script: Path, case: Case) -> list[str]:
    """What is not as it has to be when the script runs on a case."""
    with tempfile.TemporaryDirectory(prefix="builds-trials-") as temporary:
        for side, files in ("kept", case.kept), ("built", case.built):
            directory = Path(temporary, side)
            directory.mkdir()
            for name, data in files.items():
                (directory / name).mkdir() if data is None else (directory / name).write_bytes(data)
        try:
            done = subprocess.run(
                [sys.executable, "-I", *case.options, str(script), *case.arguments], cwd=temporary, timeout=LIMIT,
                env={**os.environ, "LC_ALL": "C"}, encoding="utf-8", errors="replace", stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT)
        except subprocess.TimeoutExpired:
            return [f"it does not end within {LIMIT} seconds"]
    said, wrong = done.stdout, []
    if done.returncode != case.code:
        wrong.append(f"exit code {done.returncode} instead of {case.code}")
    if len(case.arguments) == 2 and not said.endswith(f"\n{LAST[case.code]}\n"):
        wrong.append(f"it does not end with {LAST[case.code]!r}")
    # The reasons stand below one of two titles, those for which it cannot compare last.
    _, *found = re.split(r"^(DIFFERS OTHERWISE|CANNOT COMPARE):\n", said, flags=re.MULTILINE)
    titles, sections = found[::2], [re.findall(r"^  (.*)", section, re.MULTILINE) for section in found[1::2]]
    if case.reasons and titles[-1:] != [TITLES[case.code]] or not all(sections):
        wrong.append(f"it has the titles {titles}, with {[len(section) for section in sections]} reasons")
    reasons = [reason for section in sections for reason in section]
    if len(reasons) != len(case.reasons) or not all(map(str.startswith, reasons, case.reasons)):
        wrong.append("it gives the reasons " + "; ".join(reason[:300] for reason in reasons or ["none"]))
        wrong.append("and not " + "; ".join(case.reasons or ["none"]))
    wrong += [f"it does not say {text!r}" for text in case.says if text not in said]
    never = (*case.never, "Traceback (most recent call last)", "Warning: ")
    return wrong + [f"it says {text!r}" for text in never if text in said]


def _broken(directory: Path) -> dict[str, Path]:
    """Copies of the script with one change each."""
    source, copies = SCRIPT.read_text(encoding="utf-8"), {}
    for old, changes in CHANGES.items():
        if source.count(old) != 1:
            raise Trouble(f"the text of a change stands {source.count(old)} times in {SCRIPT.name}: {old}")
        for name, new in changes.items():
            if name in copies:
                raise Trouble(f"two changes have the name {name!r}")
            copies[name] = directory / f"change-{len(copies) + 1}.py"
            changed = source.replace(old, new)
            try:
                compile(changed, name, "exec")
            except SyntaxError as error:
                raise Trouble(f"the change {name!r} does not compile: {error}") from None
            copies[name].write_text(changed, encoding="utf-8")
    return copies


def main(argv: list[str]) -> int:
    changes = argv[1:2] == ["changes"]
    directories = [Path(argument) for argument in argv[2 if changes else 1:]]
    if len(directories) not in (0, 2):
        print(__doc__.split("\n\n")[1])
        return 2
    missed = 0
    with tempfile.TemporaryDirectory(prefix="builds-trials-") as temporary, warnings.catch_warnings():
        warnings.simplefilter("ignore")  # zipfile warns of a name that a case writes twice
        try:
            builds = [_given(directory) for directory in directories] or [
                _made(1767225600, (0, 0, "root", "root"), 0o664),
                _made(1767229200, (1001, 1001, "runner", "runner"), 0o644)]
            cases = _cases(*builds)
            copies = _broken(Path(temporary)) if changes else {}
        except Trouble as trouble:
            print(trouble)
            return 2
        with ThreadPoolExecutor(min(16, os.cpu_count() or 1)) as pool:
            failed = 0
            for (name, case), wrong in zip(cases.items(), pool.map(lambda case: _run(SCRIPT, case), cases.values())):
                failed += bool(wrong)
                print(f"{'NOT' if wrong else 'ok '} {case.code} {name}", *wrong, sep="\n      ")
            print(f"{len(cases)} cases, {failed} not as they have to be")
            if failed and changes:
                print("no change is tried, since such a case would seem to notice every one")
            if failed or not changes:
                return 1 if failed else 0

            def notices(copy: Path) -> str | None:
                return next((name for name, case in cases.items() if _run(copy, case)), None)

            for change, name in zip(copies, pool.map(notices, copies.values())):
                missed += name is None
                print(f"MISSED {change}" if name is None else f"noticed {change}: {name}")
    print(f"{len(copies)} changes, {missed} that no case notices")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
