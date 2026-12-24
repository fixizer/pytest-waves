"""Classification: the wave and the group of every selected test, and which groups stop at their first failure.

It also finds the configuration errors, among them two files with one node
id and a partial selection of a group that allows none, and identifies the
runs that pytest-waves leaves alone (section 2 of
docs/design/pytest-waves-architecture.md).
"""
from __future__ import annotations

import os
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import NamedTuple, Protocol

import pytest

#: The keyword of wave_group by which a group allows no partial selection (open item 21).
_KEYWORD = "no_partial_selection"


class Group(NamedTuple):
    """A group: its wave, its kind and its key.  The same key in another wave, or of another kind, is another group."""

    wave: str
    #: What the key is: "module", "class", "function", "name" or "file".  A group given a name that
    #: equals the node id of a module is not the group of that module, and the group of a file is
    #: not that of the module with the same path (open item 23).
    kind: str
    #: The node id of the module, class or function, the name of the group, or for a file group the node id
    #: of the file or, for a test that a hook adds without a file, that of the directory it is added under or
    #: "" directly under the session (see _file_key).
    key: str


def title(group: Group) -> str:
    """What the plan, the skip reason of a stop and the error for the tests of a group that disagree call the group.

    A named group and a file group say their kind, so that they are told from
    the module group with the same key (open item 23); module, class and
    function groups read as before.
    """
    return _TITLES.get(group.kind, "group")


_TITLES = {"name": "named group", "file": "file group"}


class Classification(NamedTuple):
    #: The declared waves in run order.
    waves: tuple[str, ...]
    #: The waves whose failure does not block the next wave.
    continue_on_failure: frozenset[str]
    #: The group of every selected test, by node id.
    groups: dict[str, Group]
    #: The groups that stop at their first failure.  The flag is kept beside the groups, not in
    #: them: a group is its wave, its kind and its key, and tests that disagree on it are an error.
    stops: frozenset[Group]
    #: The groups that allow no partial selection, kept beside the groups as the stops are, for the
    #: plan.  The channel does not carry them: the plan comes from a sequential run, and each worker
    #: checks the selection of its own collection.
    wholes: frozenset[Group] = frozenset()


class Collection(Protocol):
    """The collection as the check of whole-group selection reads it; plugin.py keeps it (open item 21)."""

    def modules(self, nodeid: str) -> list[pytest.Module]:
        """The module collectors of the file whose node id this is, as they reported."""

    def children(self, collector: pytest.Collector) -> list[pytest.Item | pytest.Collector]:
        """The children of a collector as its report listed them, collected first if its node id has no report."""


def classify(
    config: pytest.Config,
    items: Sequence[pytest.Item],
    collection: Collection | None = None,
    files: Iterable[pytest.File] = (),
) -> Classification | None:
    """Determine the wave and the group of every selected test.

    Returns None for a run that pytest-waves leaves alone: no setting is used
    and no selected test has a marker.  Raises ``pytest.UsageError`` for a
    configuration error.

    ``collection`` is given on a whole collection only (open item 21,
    decision 15).  Then the tests that are not selected are classified where
    a group of a selected test's kind asks for no partial selection, and a
    group that allows none must be selected whole.

    ``files`` are the file collectors that reported, on every collection.
    Tests and groups are told apart by their node ids, so two files with one
    node id are a configuration error (open item 25).
    """
    waves = tuple(config.getini("waves"))
    default = config.getini("waves_default")
    continue_on_failure = config.getini("waves_continue_on_failure")
    if not (waves or default or continue_on_failure or any(_has_marker(item) for item in items)):
        return None

    # The declared order is the run order, so a name can appear in only one place.
    for name in waves:
        if waves.count(name) > 1:
            raise pytest.UsageError(f"waves: wave {name!r} is declared more than once")
    settings = {"waves_default": [default] if default else [], "waves_continue_on_failure": continue_on_failure}
    for setting, names in settings.items():
        for name in names:
            if name not in waves:
                raise pytest.UsageError(f"{setting}: wave {name!r} is not declared in the waves setting")
    # Before any marker is classified: the markers of two files with one node id would be read as those of one.
    paths: dict[str, Path] = {}
    for file in files:
        if paths.setdefault(file.nodeid, file.path) != file.path:
            raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], file.path))

    groups = {}
    # For each group, the first selected test with each value of stop_on_failure, and the first
    # classified test with each value of no_partial_selection, the selected tests first.
    stop_values: dict[Group, dict[bool, str]] = {}
    whole_values: dict[Group, dict[bool, str]] = {}
    for item in items:
        wave = _wave(item, waves, default)
        group = groups[item.nodeid] = Group(wave, *_group(item))
        stop_values.setdefault(group, {}).setdefault(_stops(item), item.nodeid)
        whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)
    # Picking one of two values would be a silent guess, as with a wave declared twice.
    for group, tests in stop_values.items():
        if len(tests) > 1:
            raise _disagree(group, tests, "stop_on_failure")
    # The tests that are not selected, where they are classified: every error of their own markers
    # counts, and their agreement on no_partial_selection, but not on stop_on_failure (decision 18).
    left_out: dict[Group, list[pytest.Item]] = {}
    if collection is not None:
        for item in _not_selected(items, groups, collection):
            group = Group(_wave(item, waves, default), *_group(item))
            _stops(item)
            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)
            left_out.setdefault(group, []).append(item)
    for group, tests in whole_values.items():
        if len(tests) > 1:
            raise _disagree(group, tests, _KEYWORD)
    wholes = frozenset(group for group in groups.values() if True in whole_values[group])
    for group, tests in left_out.items():
        if group in wholes:
            raise pytest.UsageError(_partial(config, group, tests))
    stops = frozenset(group for group, tests in stop_values.items() if True in tests)
    return Classification(waves, frozenset(continue_on_failure), groups, stops, wholes)


def _disagree(group: Group, tests: dict[bool, str], keyword: str) -> pytest.UsageError:
    return pytest.UsageError(
        f"{tests[True]} and {tests[False]} are in one {title(group)}, {group.key!r} of wave {group.wave!r}, "
        f"but only the first has {keyword}=True: the tests of a group must agree on it"
    )


def _has_marker(item: pytest.Item) -> bool:
    return item.get_closest_marker("wave") is not None or item.get_closest_marker("wave_group") is not None


def _wave(item: pytest.Item, waves: Sequence[str], default: str) -> str:
    """The name in the closest ``wave`` marker, or the default wave."""
    marker = item.get_closest_marker("wave")
    if marker is None:
        if not default:
            raise pytest.UsageError(f"{item.nodeid}: the test has no wave marker and waves_default is not set")
        return default
    if len(marker.args) != 1 or marker.kwargs or not isinstance(marker.args[0], str):
        raise pytest.UsageError(f'{item.nodeid}: wave marker must have the form wave("name"), not {_written(marker)}')
    if marker.args[0] not in waves:
        raise pytest.UsageError(f"{item.nodeid}: wave {marker.args[0]!r} is not declared in the waves setting")
    return marker.args[0]


def _group(item: pytest.Item) -> tuple[str, str]:
    """The kind and the key of the group given by the closest ``wave_group`` marker, or of the module or the file.

    A test that no pytest.Module collected is grouped by its file (open item
    23): a test that another plugin collects from a file with a pytest.File
    of its own, as pytest-ruff and pytest-mypy do, beside the module of the
    same path, and a test that a hook adds with no file above it (_file_key
    gives the key).  pytest's doctest collectors are modules.  by="module"
    and by="class" give such a test its file group.
    """
    marker = item.get_closest_marker("wave_group")
    # Either form may have stop_on_failure and no_partial_selection as well; _stops and _whole check them.
    keywords = set(marker.kwargs) - {"stop_on_failure", _KEYWORD} if marker is not None else set()
    if marker is None:
        by = "module"
    elif len(marker.args) == 1 and not keywords and isinstance(marker.args[0], str):
        return "name", marker.args[0]
    elif not marker.args and keywords == {"by"} and marker.kwargs["by"] in ("module", "class", "function"):
        by = marker.kwargs["by"]
    else:
        raise _wrong_form(item, marker)

    # The keys come from the collection tree, not from splitting the node id of the test: a
    # parametrized id may itself contain "::" or "[", and so may the name of a directory or a file.
    if by == "function":
        if isinstance(item, pytest.Function):
            # All parametrized cases of the function.
            return "function", f"{item.parent.nodeid}::{item.originalname}"
        return "function", item.nodeid
    if by == "class":
        cls = item.getparent(pytest.Class)
        if cls is not None:
            return "class", cls.nodeid
    module = _outermost(item, pytest.Module)
    return ("module", module.nodeid) if module is not None else ("file", _file_key(item))


def _file_key(item: pytest.Item) -> str:
    """The key of the file group of a test that no pytest.Module collected (open items 23 and 28).

    That is the node id of its file.  For a test that a hook adds with no
    file above it, it is the node id of the directory it is added under, or
    "" directly under the session, where its own node id begins with that.
    A hook can give it another node id, and then the key is the path that
    this names.
    """
    file = _outermost(item, pytest.File)
    if file is not None:
        return file.nodeid
    above = (item.getparent(pytest.Directory) or item.session).nodeid
    return above if item.nodeid.startswith(f"{above}::") else item.nodeid.split("::", 1)[0]


def _outermost(node: pytest.Item | pytest.Collector, kind: type[pytest.File]) -> pytest.File | None:
    """The first collector of this kind on the way down to the node, itself included: a plugin can make a pytest.Module in
    a module."""
    return next((one for one in node.listchain() if isinstance(one, kind)), None)


def _stops(item: pytest.Item) -> bool:
    """Whether the closest ``wave_group`` marker makes the group of the test stop at its first failure.

    A marker without the keyword, and a test without a ``wave_group`` marker,
    count as False.  The keyword takes True or False only.  A group by
    function does not stop: it holds one test, or the parametrized cases of
    one function, which are separate cases.
    """
    marker = item.get_closest_marker("wave_group")
    if marker is None or "stop_on_failure" not in marker.kwargs:
        return False
    stop = marker.kwargs["stop_on_failure"]
    if not isinstance(stop, bool):
        raise _wrong_form(item, marker)
    if marker.kwargs.get("by") == "function":
        raise pytest.UsageError(
            f'{item.nodeid}: a group by="function" does not stop at its first failure, '
            f"so its wave_group marker takes no stop_on_failure: {_written(marker)}"
        )
    return stop


def _whole(item: pytest.Item, kind: str) -> bool:
    """Whether the closest ``wave_group`` marker gives the group of the test no partial selection (open item 21).

    A marker without the keyword, and a test without a ``wave_group``
    marker, count as False.  The keyword takes True or False only, and goes
    with a group by module or by class (decisions 1, 5 and 9; a file group,
    open item 23, decision 4).  For a group keyed by the module, the node
    that holds the marker must be the module collector of the file, a test
    directly under it or a class directly under it, where the check can see
    it without collecting (decisions 3 and 16).  For a group by class, for
    the same reason, it must not be a collector that a plugin makes in the
    class, nor a test below one (open item 28).  These are errors whatever the
    value.
    """
    marker = item.get_closest_marker("wave_group")
    if marker is None or _KEYWORD not in marker.kwargs:
        return False
    whole = marker.kwargs[_KEYWORD]
    if not isinstance(whole, bool):
        raise _wrong_form(item, marker)
    if kind in _NO_KEYWORD:
        raise pytest.UsageError(
            f"{item.nodeid}: no_partial_selection goes with a group by module or by class, "
            f"not with {_NO_KEYWORD[kind]}: {_written(marker)}"
        )
    holder, _ = next(item.iter_markers_with_node("wave_group"))
    if kind == "class":
        # A node between the class and the test is no class, since the class is the nearest one above the test.
        cls = item.getparent(pytest.Class)
        if item.parent is not cls and cls in holder.listchain()[:-1]:
            raise pytest.UsageError(
                f"{item.nodeid}: no_partial_selection of a group by class does not go on what a plugin collects inside "
                f"the class: write it on the class, {cls.nodeid}, not on {holder.nodeid}: {_written(marker)}"
            )
    if kind == "module":
        module = _outermost(item, pytest.Module)
        if not (holder is module or (holder.parent is module and isinstance(holder, (pytest.Item, pytest.Class)))):
            note = " (the marker may come from a base class of it)" if isinstance(holder, pytest.Class) else ""
            raise pytest.UsageError(
                f"{item.nodeid}: no_partial_selection of a group keyed by the module goes in the module's "
                f"pytestmark or on a test or a class directly in the module, not on {holder.nodeid}{note}: "
                f"{_written(marker)}"
            )
    return whole


#: The kinds of group that take no no_partial_selection, and how its error names them.
_NO_KEYWORD = {"name": "a named group", "function": 'a group by="function"', "file": "a file group"}


def _not_selected(
    items: Sequence[pytest.Item], groups: dict[str, Group], collection: Collection
) -> Iterator[pytest.Item]:
    """The tests that are not selected and are classified all the same, each once, in the order of the collection.

    They are classified (open item 21, decisions 13, 14 and 16) in the
    module collectors of a file where a selected test is in a group keyed by
    the module and a wave_group marker at a place of decision 16 asks for no
    partial selection for such a group, whatever its wave; and in the class
    of a selected test in a group by class, when a wave_group marker asks for
    it for its group by class (_class_asks).  There they are the tests whose
    nearest class is that class, also those below a collector that a plugin
    made in the class (open item 28).  Only True itself asks.
    """
    seen = {item.nodeid for item in items}
    tests: list[pytest.Item] = []
    for key in dict.fromkeys(group.key for group in groups.values() if group.kind == "module"):
        modules = collection.modules(key)
        if any(_module_asks(module, collection) for module in modules):
            for module in modules:
                tests += _tests(module, collection)
    classes = dict.fromkeys(item.getparent(pytest.Class) for item in items if groups[item.nodeid].kind == "class")
    for cls in classes:
        if _class_asks(cls, collection):
            tests += _tests(cls, collection, nested_classes=False)
    for test in tests:
        if test.nodeid not in seen:
            seen.add(test.nodeid)
            yield test


def _module_asks(module: pytest.Module, collection: Collection) -> bool:
    """Whether the module, a test directly in it or a class directly in it asks for a group keyed by the module.

    That is read without collecting: a class shows its markers, its bases'
    included, once its node's object is read, which runs no hook.  Where that
    fails or skips, the class has the markers that its node has, and the run
    goes on as without pytest-waves: a wrong marker, as with
    pytestmark = "slow", is an error where the class is collected, by pytest
    or for the check, and a class that a plugin makes can have a name that its
    module does not have.
    """
    if _asks(module, ("module", "class")):
        return True
    for child in collection.children(module):
        if isinstance(child, pytest.Item) and _asks(child, ("module", "class")):
            return True
        if isinstance(child, pytest.Class):
            try:
                _ = child.obj
            except (Exception, pytest.skip.Exception, pytest.fail.Exception):
                child.__dict__.pop("_obj", None)  # pytest keeps the object first, and would not read its markers again
            if _asks(child, ("module",)):
                return True
    return False


def _class_asks(cls: pytest.Class, collection: Collection) -> bool:
    """Whether a wave_group marker asks for a group by class: that of a test directly in the class or, where a plugin
    made a collector in the class, that of the class itself.

    The tests of such a collector have the class's marker as well, and the
    keyword is an error on the collector and on its tests (_whole), so this is
    read without collecting it.
    """
    children = collection.children(cls)
    if any(isinstance(child, pytest.Item) and _asks(child, ("class",)) for child in children):
        return True
    return any(not isinstance(child, (pytest.Item, pytest.Class)) for child in children) and _asks(cls, ("class",))


def _asks(node: pytest.Item | pytest.Collector, by: tuple[str, ...]) -> bool:
    """Whether the closest ``wave_group`` marker of the node asks for no partial selection with one of these ``by=``.

    Only a marker in a form shown asks, with no_partial_selection=True
    itself (open item 21, decisions 14 and 21): no name, no keyword but by,
    stop_on_failure and no_partial_selection, and stop_on_failure True or
    False if it is given.  Any other marker asks for nothing, and is an
    error where its test is classified.
    """
    marker = node.get_closest_marker("wave_group")
    return (
        marker is not None
        and not marker.args
        and set(marker.kwargs) <= {"by", "stop_on_failure", _KEYWORD}
        and marker.kwargs.get("by") in by
        and marker.kwargs.get(_KEYWORD) is True
        and isinstance(marker.kwargs.get("stop_on_failure", False), bool)
    )


def _tests(collector: pytest.Collector, collection: Collection, *, nested_classes: bool = True) -> list[pytest.Item]:
    """Every test below the collector, as the reports list them: without ``nested_classes``, not those of a class below."""
    tests = []
    for child in collection.children(collector):
        if isinstance(child, pytest.Item):
            tests.append(child)
        elif nested_classes or not isinstance(child, pytest.Class):
            tests += _tests(child, collection, nested_classes=nested_classes)
    return tests


def _partial(config: pytest.Config, group: Group, tests: list[pytest.Item]) -> str:
    """The error of a partial selection: the group, up to five of the tests left out, and how to run the whole group."""
    names = ", ".join(test.nodeid for test in tests[:5])
    if len(tests) > 5:
        others = len(tests) - 5
        names += f" and {others} other{'s' if others > 1 else ''}"
    return (
        f"{title(group)} {group.key!r} of wave {group.wave!r} allows no partial selection ({_KEYWORD}=True), "
        f"but the run leaves out {names}: select the whole group, as with: {_command(config, group, tests[0])}"
    )


def _command(config: pytest.Config, group: Group, test: pytest.Item) -> str:
    """The command that runs the whole group, as the user would type it in the directory of this run.

    Its argument is the path of the file of the group, from the directory of
    the run: a node id is relative to the root directory.  Where pytest does
    not take that path, the command is one for the directory of the file:
    there the name of the file is enough, and where pytest does not take the
    name either, the directory is what it takes.  For a group by class, and
    for a pytest.Module that a plugin makes in a file of its own, the names of
    the collectors below the file follow, by which pytest looks for them.
    They are left out where they would not run the whole group: where pytest
    does not find it by them, and where a plugin gives the class or that
    module, or a collector around it in the file, the node id of what is
    around that, since other collectors in there can then have the node id of
    the group as well.  A class that a plugin makes with no file above it is
    run by the path of its directory, after which pytest takes no names.
    """
    collector = test.getparent(pytest.Class) if group.kind == "class" else _outermost(test, pytest.Module)
    file = _outermost(collector, pytest.File)  # not that of the test: a class that a plugin makes can have files in it
    above = file or collector.getparent(pytest.Directory) or test.session
    argument, directory, note = _argument(_from_run(config, above.path)), "", ""
    if argument is None:
        argument, directory = _argument(above.path.name), f" in the directory '{_from_run(config, above.path.parent)}'"
        note = ' (pytest takes no path with "[" or "::" as an argument)'
    if group.kind == "module" and group.key == above.nodeid:
        # Every module to which a plugin gives the node id of the file is in one group, which the path alone runs.
        collector = above
    chain = collector.listchain()[len(above.listchain()) - 1 :]
    parts = [argument, *(node.name for node in chain[1:])]
    shared = len({node.nodeid for node in chain}) < len(chain)
    if file is None or argument is None or shared or _cut(parts) != parts:
        return f"pytest {argument or '.'}{directory}, which runs the other tests there as well{note}"
    return f"pytest {'::'.join(parts)}{directory}{note}"


def _cut(parts: list[str]) -> list[str]:
    """What pytest makes of an argument that joins these parts: it cuts it at each "::" up to the first "[".

    It finds a collector only where it gets the names back as they are.
    """
    before, bracket, after = "::".join(parts).partition("[")
    *first, last = before.split("::")
    return [*first, last + bracket + after]


def _argument(path: str) -> str | None:
    """The path as an argument of pytest, or None where pytest takes none for it.

    pytest reads what follows "[" or "::" as a test in the file.  It reads an
    argument that begins with "-" as options, and one that begins with "@" as
    a file of arguments, and "./" before the path helps there.
    """
    if "[" in path or "::" in path:
        return None
    return f"./{path}" if path.startswith(("-", "@")) else path


def _one_node_id(config: pytest.Config, nodeid: str, first: Path, second: Path) -> str:
    """The error for two files that pytest collects with the same node id (open item 25)."""
    return (
        f"{_from_run(config, first)} and {_from_run(config, second)} have the same node id, {nodeid!r}: pytest makes a "
        f"node id relative to the root directory ({_from_run(config, config.rootpath)}), and for a file outside it "
        "relative to an argument of the run, and pytest-waves tells tests and groups apart by their node ids. Choose a "
        "root directory above both files: a configuration file in a directory above both, or --rootdir together with "
        "-c and the configuration file"
    )


def _from_run(config: pytest.Config, path: Path) -> str:
    """A path as the user would give it to a run from the directory of this run.

    It has "/" between its parts, as node ids have.  A path on another drive
    than that directory (Windows) has no relative path, and the absolute one
    is given.
    """
    try:
        relative = os.path.relpath(path, config.invocation_params.dir)
    except ValueError:
        relative = str(path)
    return relative.replace(os.sep, "/")


def _wrong_form(item: pytest.Item, marker: pytest.Mark) -> pytest.UsageError:
    return pytest.UsageError(
        f'{item.nodeid}: wave_group marker must have the form wave_group("name") or '
        f'wave_group(by="module" | "class" | "function"), with stop_on_failure=True or False if wanted, '
        f'and with by="module" | "class" no_partial_selection=True or False if wanted, not {_written(marker)}'
    )


def _written(marker: pytest.Mark) -> str:
    """The marker rebuilt as a call, close to how it is written in the test file."""
    arguments = [repr(value) for value in marker.args]
    arguments += [f"{name}={value!r}" for name, value in marker.kwargs.items()]
    return f"{marker.name}({', '.join(arguments)})"
