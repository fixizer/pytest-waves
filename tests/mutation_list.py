#!/usr/bin/env python3
"""Check the list of the mutation check, and compare the code with that of a commit.

Usage
    python -B tests/mutation_list.py [COMMIT]

It reads the list MUTATIONS of tests/mutation_check.py and changes nothing.
Without a commit it says, for the working tree:

  * how many entries the list has
  * whether each entry applies exactly once: whether its text stands exactly
    once in its module of src/pytest_waves, counted as the check counts it
  * whether its module still compiles then: an entry with which it does not
    breaks the import and not its rule, and the check calls it BROKEN
  * whether the names of the entries are distinct
  * which names are part of another name: the check selects every entry whose
    name holds a word that it is given, so such an entry runs alone only with
    --part and its name (plan section 6).

With a commit it also compares the working tree with that commit, as section 6
of docs/design/pytest-waves-architecture-plan.md asks when a verdict "killed"
that an entry got on the commit is to hold on the working tree:

  * whether src/ has the same files, and each the same syntax tree when the
    docstrings of modules, classes and functions are left out (comments are
    not in the tree; a file that is no Python file is compared as it is).  The
    files are those that the check copies: all but those in *.egg-info and
    __pycache__.  Where only other files or other trees differ, every part
    of a full check runs again (plan section 6)
  * which entries are new, gone or changed, told by their names: new and gone
    are names that only one of the two lists has, and changed is a name with
    another file or another text.  An entry that is new with the file and the
    texts of one that is gone is named as renamed: the line under its old
    name does not carry over
  * which files of tests/ differ, among those that git does not ignore.

The list of the commit is read with git show: nothing is checked out.  git runs
without the variables of git of the environment (GIT_DIR, GIT_WORK_TREE and
the others), which would point it at another repository.  A commit that is not
an ancestor of HEAD is named as such.  The script does not judge whether a test
that failed under an entry was changed or removed, nor what such a test uses
from tests/conftest.py or from its own module: that is judged by hand, from the
files of tests/ that it names.

The exit code is 0 when every entry applies exactly once and compiles, the
names are distinct and, with a commit, src/ has the same files with the same
syntax trees; 1 when not, and the output says which of these failed; 2 when the
script cannot do its work, as with a name that git does not know, or with a
list of the working tree that holds no entry, with or without a commit.  New,
gone and changed entries and the files of tests/ do not change it.

Start it with ``python -B``, which writes no bytecode beside the code.  CI runs
it without a commit at every push.
"""
from __future__ import annotations

import ast
import fnmatch
import importlib.util
import os
import subprocess
import sys
import types
import warnings
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = Path(__file__).resolve().with_name("mutation_check.py")
#: What the check leaves out when it copies src/ (shutil.ignore_patterns in tests/mutation_check.py).
IGNORED = ("*.egg-info", "__pycache__")


class Unusable(Exception):
    """The script cannot do its work."""


def main(argv: list[str]) -> int:
    if len(argv) > 2 or argv[1:2] and argv[1].startswith("-"):
        print(__doc__.split("\n\n")[1])
        return 2
    try:
        return _check(argv[1] if len(argv) == 2 else None)
    except Unusable as error:
        print(f"cannot check: {error}")
        return 2


def _check(commit: str | None) -> int:
    if commit is not None:
        _git("rev-parse", "--git-dir")  # git's own message when there is no repository
        if _git("rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}", check=False).returncode:
            raise Unusable(f"git knows no commit {commit!r}")
    entries = _list_of_tree()
    if not entries:
        raise Unusable("tests/mutation_check.py: its list MUTATIONS holds no entry")
    failed = []
    print(f"tests/mutation_check.py: {len(entries)} entries")

    wrong = [(number, entry, _count(entry)) for number, entry in enumerate(entries, 1) if _count(entry) != 1]
    if wrong:
        failed.append("not every entry applies exactly once")
        print("entries that do not apply exactly once:")
        for number, entry, count in wrong:
            print(f"    {number} {entry.name!r}: its text stands {count} times in {entry.file}")
    else:
        print("every entry applies exactly once")

    unread = [(number, entry, error) for number, entry in enumerate(entries, 1) if (error := _error(entry))]
    if unread:
        failed.append("not every entry compiles")
        print("entries with which their module does not compile:")
        for number, entry, error in unread:
            print(f"    {number} {entry.name!r}: {error} of {entry.file}")
    else:
        print("every module compiles with each of its entries")

    twice = [name for name, count in Counter(entry.name for entry in entries).items() if count > 1]
    if twice:
        failed.append("the names are not distinct")
        print("names that more than one entry has: " + "; ".join(repr(name) for name in twice))
    else:
        print("the names are distinct")

    parts = [
        (number, entry.name, other_number, other.name)
        for number, entry in enumerate(entries, 1)
        for other_number, other in enumerate(entries, 1)
        if number != other_number and entry.name in other.name
    ]
    if parts:
        print("names that are part of another name (such an entry runs alone only with --part and its name):")
        for number, name, other_number, other in parts:
            print(f"    {number} {name!r} is part of {other_number} {other!r}")
    else:
        print("no name is part of another name")

    if commit is not None:
        failed += _compare(commit, entries)

    print("exit code " + ("0" if not failed else "1: " + "; ".join(failed)))
    return 0 if not failed else 1


def _compare(commit: str, entries: list) -> list[str]:
    """Compare the working tree with the commit; return what failed."""
    full = _git("rev-parse", f"{commit}^{{commit}}").stdout.strip()
    ancestor = _git("merge-base", "--is-ancestor", full, "HEAD", check=False).returncode == 0
    print()
    print(f"against {commit} ({full}), " + ("an ancestor of HEAD" if ancestor else "WHICH IS NOT AN ANCESTOR OF HEAD"))
    failed = []

    here = {path.relative_to(REPO).as_posix() for path in (REPO / "src").rglob("*") if path.is_file()}
    # -z: git quotes a name with other bytes than ASCII letters, digits and punctuation, unless it is told not to.
    there = set(_git("ls-tree", "-r", "-z", "--name-only", full, "--", "src/").stdout.split("\0")) - {""}
    here, there = {path for path in here if _copied(path)}, {path for path in there if _copied(path)}
    differing, texts = [], []
    for path in sorted(here & there):
        new, old = (REPO / path).read_bytes(), _git_bytes("show", f"{full}:{path}")
        if new == old:
            continue
        if path.endswith(".py"):
            try:
                same = _tree(new, path) == _tree(old, path)
            except SyntaxError as error:
                same = False
                print(f"    {path} cannot be parsed: {error}")
            (texts if same else differing).append(path)
        else:
            differing.append(path)
    if here != there or differing:
        failed.append("src/ differs from the commit")
        print("src/: DIFFERS: every part of a full check runs again (plan section 6)")
        for path in sorted(here - there):
            print(f"    only in the working tree: {path}")
        for path in sorted(there - here):
            print(f"    only in the commit: {path}")
        for path in differing:
            print(f"    another syntax tree: {path}")
    else:
        print("src/: the same files, with the same syntax trees when docstrings are left out")
    if texts:
        print("    files whose text differs, with the same syntax tree (docstrings, comments or layout): " + ", ".join(texts))

    before = {entry.name: (number, entry) for number, entry in enumerate(_list_of_commit(full), 1)}
    after = {entry.name: (number, entry) for number, entry in enumerate(entries, 1)}
    new = [after[name] for name in after if name not in before]
    gone = [before[name] for name in before if name not in after]
    changed = [
        (after[name][0], before[name][0], name)
        for name in after
        if name in before and tuple(after[name][1])[1:] != tuple(before[name][1])[1:]
    ]
    renamed = [
        (number, entry.name, old_number, old.name)
        for number, entry in new
        for old_number, old in gone
        if tuple(entry)[1:] == tuple(old)[1:]
    ]
    print(f"entries: {len(after)} here, {len(before)} in the commit")
    print("    new: " + ("; ".join(f"{number} {entry.name!r}" for number, entry in new) or "none"))
    print("    gone: " + ("; ".join(f"{number} {entry.name!r}" for number, entry in gone) or "none"))
    print(
        "    changed (another file or another text): "
        + ("; ".join(f"{number} {name!r} (number {old} in the commit)" for number, old, name in changed) or "none")
    )
    print(
        "    renamed (the line under the old name does not carry over): "
        + ("; ".join(f"{number} {name!r}, was {old} {old_name!r}" for number, name, old, old_name in renamed) or "none")
    )

    tests_here = {
        path
        for path in _git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "tests/").stdout.split("\0")
        if (REPO / path).is_file()
    }
    tests_there = set(_git("ls-tree", "-r", "-z", "--name-only", full, "--", "tests/").stdout.split("\0")) - {""}
    tests_changed = [
        path
        for path in sorted(tests_here & tests_there)
        if (REPO / path).read_bytes() != _git_bytes("show", f"{full}:{path}")
    ]
    print("files of tests/ that differ (those that git does not ignore):")
    for path in sorted(tests_here - tests_there):
        print(f"    added: {path}")
    for path in sorted(tests_there - tests_here):
        print(f"    removed: {path}")
    for path in tests_changed:
        print(f"    changed: {path}")
    if not (tests_here ^ tests_there) and not tests_changed:
        print("    none")
    print(
        "not judged here: whether a test that failed under an entry was changed or removed, or what it uses from "
        "tests/conftest.py or from its own module (plan section 6); judge it by hand from the files of tests/ above"
    )
    return failed


def _list_of_tree() -> list:
    spec = importlib.util.spec_from_file_location("mutation_check_of_the_tree", CHECK)
    if spec is None or spec.loader is None:
        raise Unusable(f"cannot read {CHECK}")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        return list(module.MUTATIONS)
    except Exception as error:  # the list of the working tree cannot be read
        raise Unusable(f"cannot read the list of {CHECK}: {error!r}") from error


def _list_of_commit(commit: str) -> list:
    source = _git("show", f"{commit}:tests/mutation_check.py").stdout
    module = types.ModuleType("mutation_check_of_the_commit")
    module.__file__ = str(CHECK)
    sys.modules[module.__name__] = module  # for the NamedTuple of the list
    try:
        exec(compile(source, f"{commit}:tests/mutation_check.py", "exec"), module.__dict__)
        return list(module.MUTATIONS)
    except Exception as error:
        raise Unusable(f"cannot read the list of {commit}: {error!r}") from error
    finally:
        del sys.modules[module.__name__]


def _count(entry) -> int:
    """How often the text of the entry stands in its module: the check changes the module only when it is once."""
    module = REPO / "src" / "pytest_waves" / entry.file
    if not module.is_file():
        return 0
    return module.read_text(encoding="utf-8").count(entry.old)


def _error(entry) -> str:
    """Why the module of the entry does not compile with it, or nothing."""
    module = REPO / "src" / "pytest_waves" / entry.file
    if not module.is_file():  # which _count tells
        return ""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            compile(module.read_text(encoding="utf-8").replace(entry.old, entry.new), entry.file, "exec", dont_inherit=True)
        except SyntaxError as error:
            return f"{error.msg}, line {error.lineno}"
    return ""


def _copied(path: str) -> bool:
    """Whether the check copies the file: no part of its path matches a pattern that it leaves out."""
    return not any(fnmatch.fnmatch(part, pattern) for part in path.split("/") for pattern in IGNORED)


def _tree(source: bytes, path: str) -> str:
    """The syntax tree of a module without the docstrings of the module, its classes and its functions."""
    tree = ast.parse(source, filename=path)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                if isinstance(body[0].value.value, str):
                    node.body = body[1:]
    return ast.dump(tree)


def _environment() -> dict[str, str]:
    """The environment without the variables of git, which would point git at another repository or index."""
    return {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}


def _git(*arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        done = subprocess.run(["git", *arguments], cwd=REPO, capture_output=True, text=True, env=_environment())
    except OSError as error:
        raise Unusable(f"git cannot be run: {error}") from error
    if check and done.returncode != 0:
        raise Unusable(f"git {' '.join(arguments)}: {done.stderr.strip()}")
    return done


def _git_bytes(*arguments: str) -> bytes:
    done = subprocess.run(["git", *arguments], cwd=REPO, capture_output=True, env=_environment())
    if done.returncode != 0:
        raise Unusable(f"git {' '.join(arguments)}: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


if __name__ == "__main__":
    sys.exit(main(sys.argv))
