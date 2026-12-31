#!/usr/bin/env python3
"""Compare the two files that the release workflow has built with those kept from the packaging checks.

Usage
    python -I docs/design/compare_builds.py KEPT BUILT

KEPT is the directory with the wheel and the sdist that the packaging checks
have built, BUILT the directory with those of the release workflow (section 6
of pytest-waves-architecture-plan.md, open item 15).  Two builds of one commit
never have the same hashes, so the script compares what is in the archives.
It reads them in memory and unpacks nothing.  It prints the SHA-256 of the
four files, how many members it compared, each thing that differs by nature
and each that differs otherwise.

What differs by nature
    - the times
    - in the sdist, the owner
    - in both files, who may read and write a member, which follows the umask
      of the build and, for the files that the sdist takes from the tree, the
      modes that they have there
    - in the wheel, the line Generator of WHEEL, where both name setuptools,
      and with it the line of WHEEL in RECORD, which gives the hash and the
      size of WHEEL

What it compares
    The names of the two files and, in each of them, the list of the members,
    a name that comes twice, the contents, the kind of a member, the target of
    a link and the executable bit of a file.  A file has that bit if anybody
    may execute it, since the umask can take it from the group and the others.
    In each of the two wheels, whether the line of WHEEL in RECORD gives the
    hash and the size of WHEEL: that line may differ, so nothing else would
    show a wrong one.

What it does not look at
    The order of the members, how they are packed (compression, comments,
    extra fields and other headers), the setuid, setgid and sticky bits, and
    what stands in an archive outside of its members, but for what stands
    behind the end of the sdist (exit code 2).

Exit codes
    0   Only that differs which differs by nature.
    1   Anything else that it compares differs, or anything stands beside the
        two files in BUILT, since the workflow uploads all that its artifact
        holds.
    2   It cannot compare: it was not given two directories, a file is missing
        or cannot be read (an sdist also where anything stands behind its end
        that is no further gzip part), anything but SHA256SUMS stands beside
        the two files in KEPT, or a file is the same on both sides, byte for
        byte.  The times of two builds differ, so the same file was given
        twice then.  2 goes before 1.
"""
from __future__ import annotations

import base64
import collections
import hashlib
import io
import itertools
import re
import stat
import sys
import tarfile
import zipfile
import zlib
from pathlib import Path
from typing import NamedTuple

WHEEL = re.compile(r"[^/]+\.dist-info/WHEEL")
GENERATOR = re.compile(rb"Generator: setuptools \([^\s()]+\)")


class Member(NamedTuple):
    """What the script reads of a member of an archive."""

    kind: str
    target: str
    mode: int
    content: bytes
    time: object
    owner: object

    @property
    def executable(self) -> bool:
        return self.kind == "file" and bool(self.mode & 0o111)


def read_wheel(data: bytes) -> list[tuple[str, Member]]:
    # A member without a type (0) is no "file" here: pip never makes it executable, whatever its mode says.
    kinds = {stat.S_IFREG: "file", stat.S_IFDIR: "directory", stat.S_IFLNK: "symbolic link"}
    members = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            mode = info.external_attr >> 16
            type_ = stat.S_IFMT(mode)
            kind = "directory" if info.is_dir() else kinds.get(type_, f"member of the type {type_:o}")
            # The target of a link is its content in a zip file.
            members.append((info.filename, Member(kind, "", mode & 0o777, archive.read(info), info.date_time, None)))
    return members


def read_sdist(data: bytes) -> list[tuple[str, Member]]:
    # tarfile takes a file that is cut off behind the end mark of the archive for a whole one.
    # What stands behind the end of its gzip part has to be a further part: pip reads one behind zero bytes as well.
    unpacked = b""
    while data:
        stream = zlib.decompressobj(wbits=31)
        unpacked += stream.decompress(data)
        if not stream.eof:
            raise EOFError("the file is cut off")
        data = stream.unused_data
    members = []
    with tarfile.open(fileobj=io.BytesIO(unpacked), mode="r:") as archive:
        for info in archive.getmembers():
            kind = (
                "file" if info.isreg() else "directory" if info.isdir() else "symbolic link" if info.issym()
                else "hard link" if info.islnk() else f"member of the type {info.type!r}"
            )
            content = archive.extractfile(info).read() if info.isreg() else b""
            owner = (info.uid, info.gid, info.uname, info.gname)
            members.append((info.name, Member(kind, info.linkname, info.mode & 0o777, content, info.mtime, owner)))
    return members


READERS = {".whl": read_wheel, ".tar.gz": read_sdist}


def first_difference(old: bytes, new: bytes) -> str:
    pairs = itertools.zip_longest(old.split(b"\n"), new.split(b"\n"))
    number, pair = next((number, pair) for number, pair in enumerate(pairs, 1) if pair[0] != pair[1])
    # A line can be long, so the part around the first byte that differs is shown.
    byte = 0 if None in pair else sum(1 for _ in itertools.takewhile(lambda two: two[0] == two[1], zip(*pair)))
    kept, built = ("no such line" if line is None else repr(line[max(byte - 40, 0):byte + 60]) for line in pair)
    return f"first in line {number} at byte {byte + 1}, {kept} in the kept file and {built} in the built one"


def lines_of(pattern: re.Pattern[bytes], text: bytes) -> list[bytes]:
    return [line for line in text.split(b"\n") if pattern.fullmatch(line)]


def right_lines(name: str, content: bytes) -> list[bytes]:
    """The lines of RECORD that are right for a name and its content, one for each hash that a wheel can give."""
    lines = []
    for algorithm in "sha256", "sha384", "sha512":
        digest = base64.urlsafe_b64encode(hashlib.new(algorithm, content).digest()).rstrip(b"=")
        lines.append(b"%s,%s=%s,%d" % (name.encode(), algorithm.encode(), digest, len(content)))
    return lines


def differ_only_in(pattern: re.Pattern[bytes], old: bytes, new: bytes) -> bool:
    """Whether two texts differ only in lines that the pattern matches on both sides."""
    a, b = old.split(b"\n"), new.split(b"\n")
    return len(a) == len(b) and all(x == y or pattern.fullmatch(x) and pattern.fullmatch(y) for x, y in zip(a, b))


def natural_contents(old: dict[str, Member], new: dict[str, Member], wrong: list[str]) -> dict[str, str]:
    """The members of the wheel whose contents differ by nature, with what differs in them."""
    natural = {}
    for wheel in filter(WHEEL.fullmatch, old.keys() & new.keys()):
        a, b = old[wheel].content, new[wheel].content
        if a != b and differ_only_in(GENERATOR, a, b):
            lines = " and ".join(line.decode(errors="replace") for text in (a, b) for line in lines_of(GENERATOR, text))
            natural[wheel] = f"the line Generator of WHEEL, {lines}"
        record = wheel.removesuffix("WHEEL") + "RECORD"
        of_wheel = re.compile(re.escape(wheel.encode()) + rb",.*")
        records = [members[record].content if record in members else b"" for members in (old, new)]
        for side, text, content in ("kept", records[0], a), ("built", records[1], b):
            found = lines_of(of_wheel, text)
            if len(found) != 1 or found[0] not in right_lines(wheel, content):
                wrong.append(f"{record!r} does not give the hash and the size of {wheel!r} in the {side} file")
        if a != b and differ_only_in(of_wheel, *records):
            natural[record] = "the line of WHEEL in RECORD"
    return natural


def compare(kept: list[tuple[str, Member]], built: list[tuple[str, Member]]) -> tuple[list[str], collections.Counter]:
    """What differs otherwise between the members of two archives, and what differs by nature."""
    wrong: list[str] = []
    natural: collections.Counter = collections.Counter()
    for side, members in ("kept", kept), ("built", built):
        for name, times in collections.Counter(name for name, _ in members).items():
            if times > 1:
                wrong.append(f"{name!r} comes {times} times in the {side} file")
    old, new = dict(kept), dict(built)
    for name in sorted(old.keys() ^ new.keys()):
        wrong.append(f"{name!r} is only in the {'kept' if name in old else 'built'} file")
    contents = natural_contents(old, new, wrong)
    for name in sorted(old.keys() & new.keys()):
        a, b = old[name], new[name]
        if a.kind != b.kind:
            wrong.append(f"{name!r} is a {a.kind} in the kept file and a {b.kind} in the built one")
        elif a.target != b.target:
            wrong.append(f"{name!r} links to {a.target!r} in the kept file and to {b.target!r} in the built one")
        elif a.executable != b.executable:
            wrong.append(f"{name!r} is executable in the {'kept' if a.executable else 'built'} file alone")
        elif a.mode != b.mode:
            natural[f"who may read and write, {a.mode:o} and {b.mode:o}"] += 1
        if name in contents:
            natural[contents[name]] += 1
        elif a.content != b.content:
            wrong.append(f"{name!r} has other contents, {first_difference(a.content, b.content)}")
        natural["the time"] += a.time != b.time
        natural["the owner"] += a.owner != b.owner
    return wrong, +natural


def main(argv: list[str]) -> int:
    # Keep printing even if the output has characters that the console encoding lacks (Windows).
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if len(argv) != 3:
        print(__doc__)
        return 2
    directories = {"kept": Path(argv[1]), "built": Path(argv[2])}
    unable: list[str] = []
    wrong: list[str] = []
    names: dict[str, list[str]] = {}
    for side, directory in directories.items():
        try:
            names[side] = sorted(path.name for path in directory.iterdir())
        except OSError as error:
            names[side] = []
            unable.append(f"{directory} cannot be read: {error}")
    names["kept"] = [name for name in names["kept"] if name != "SHA256SUMS"]

    for suffix, read in READERS.items():
        files: dict[str, str] = {}
        data: dict[str, bytes] = {}
        members: dict[str, list[tuple[str, Member]]] = {}
        candidates = {side: [name for name in names[side] if name.endswith(suffix)] for side in directories}
        on_both_sides = [name for name in candidates["kept"] if name in candidates["built"]]
        for side, directory in directories.items():
            if not candidates[side]:
                unable.append(f"{directory} has no file *{suffix}")
                continue
            files[side] = (on_both_sides or candidates[side])[0]
            names[side].remove(files[side])
            path = directory / files[side]
            try:
                data[side] = path.read_bytes()
                print(f"{side}: {path}, {len(data[side])} bytes, SHA-256 {hashlib.sha256(data[side]).hexdigest()}")
                members[side] = read(data[side])
            except Exception as error:  # whatever is wrong with the file, it cannot be compared
                unable.append(f"{path} cannot be read: {type(error).__name__}: {error}")
        if len(files) == 2 and files["kept"] != files["built"]:
            wrong.append(f"the kept file is {files['kept']}, the built one {files['built']}")
        if len(data) == 2 and data["kept"] == data["built"]:
            unable.append(f"{files['built']} is the same on both sides, byte for byte: the same file was given twice")
        if len(members) == 2:
            otherwise, natural = compare(members["kept"], members["built"])
            wrong += [f"{files['built']}: {what}" for what in otherwise]
            both = dict(members["kept"]).keys() & dict(members["built"]).keys()
            of_files = sum(name in both and member.kind == "file" for name, member in members["built"])
            print(f"  compared {len(both)} members, {of_files} of them files; what differs by nature:")
            for what, times in natural.items():
                print(f"    {what} ({times} {'member' if times == 1 else 'members'})")
            if not natural:
                print("    nothing")
    unable += [f"{directories['kept']} has {name!r} beside its two files" for name in names["kept"]]
    wrong += [f"{directories['built']} has {name!r} beside its two files" for name in names["built"]]

    for title, reasons in ("DIFFERS OTHERWISE", wrong), ("CANNOT COMPARE", unable):
        if reasons:
            print(f"{title}:", *reasons, sep="\n  ")
    code = 2 if unable else 1 if wrong else 0
    meaning = ("only what differs by nature differs", "something else differs", "the script could not compare")[code]
    print(f"exit code {code}: {meaning}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
