"""Classification: the wave and the group of every selected test, and which groups stop at their first failure.

It also finds the configuration errors, among them two files with one node
id, two selected tests with one node id in two groups, and a partial
selection of a group that allows none, and identifies the runs that
pytest-waves leaves alone (section 2 of
docs/design/pytest-waves-architecture.md).
"""
from __future__ import annotations

import os
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple, Protocol

import pytest
# Not pytest.fail.Exception and pytest.skip.Exception: a plugin that is loaded before pytest-waves can have put its own functions there.
from _pytest.outcomes import Failed, Skipped

#: The public names of pytest as they were when pytest-waves was imported: a plugin can put something else in the place of one.
pytest = SimpleNamespace(**{name: getattr(pytest, name) for name in pytest.__all__})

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
    #: of the file.  For the file group of a test that a hook adds without a file, it is that of the directory
    #: it is added under, "" directly under the session, or the path that the node id of the test names (see
    #: _file_key).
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
    #: The group of every selected test, by node id, also of those of the earlier collections of the session (with_earlier).
    groups: dict[str, Group]
    #: The groups that stop at their first failure.  The flag is kept beside the groups, not in
    #: them: a group is its wave, its kind and its key, and tests that disagree on it are an error.
    stops: frozenset[Group]
    #: The groups that allow no partial selection, kept beside the groups as the stops are, for the
    #: plan.  The channel does not carry them: the plan comes from a sequential run, and each worker
    #: checks the selection of its own collection.
    wholes: frozenset[Group] = frozenset()

    def with_earlier(self, earlier: Classification | None) -> Classification:
        """This one with the tests and the groups of an earlier collection of the session, which a plugin can still run (open item 28)."""
        if earlier is None:
            return self
        return self._replace(
            groups={**earlier.groups, **self.groups}, stops=earlier.stops | self.stops, wholes=earlier.wholes | self.wholes
        )


class Collection(Protocol):
    """The collection as the check of whole-group selection reads it; plugin.py keeps it (open item 21)."""

    def of_module(self, modules: Sequence[pytest.Module]) -> list[pytest.Item | pytest.Collector]:
        """The module collectors of a group by module, given those of its selected tests, and what a hook gives of them elsewhere."""

    def of_class(self, classes: Sequence[pytest.Class]) -> list[pytest.Item | pytest.Collector]:
        """The classes of a group by class, given those of its selected tests, and what a hook gives of them in another report."""

    def collect_around(self, nodes: Sequence[pytest.Collector]) -> None:
        """Collect what has the node id of one of these or of a collector around it below the directories, and where a hook gives
        tests of one of these in the report of another collector in its file, every collector in the outermost one around that:
        it can list more of their group."""

    def reports(self) -> int:
        """How many collectors have reported.  More than before: what was collected for the check can list more of a group."""

    def listed(self, node: pytest.Item | pytest.Collector) -> bool:
        """Whether a report lists it."""

    def apart(self, item: pytest.Item) -> bool:
        """Whether a module or a class around it was collected for the check though no report lists that one."""

    def lists(self, file: pytest.File, node: pytest.File) -> bool:
        """Whether pytest comes to another file from this one."""

    def in_another(self, file: pytest.File) -> bool:
        """Whether the reports have the file in another collector with its path."""

    def other_directory(self, kind: str, nodes: Sequence[pytest.Item | pytest.Collector], path: Path) -> Path | None:
        """The directory to run for these, of a group of a kind, where pytest does not find all of them by this path of their
        file."""

    def name(self, node: pytest.Item | pytest.Collector) -> str | None:
        """The name by which pytest finds the node, or None where it finds it by none."""

    def reported(self, collector: pytest.Collector) -> bool:
        """Whether its children are known without collecting it."""

    def children(self, collector: pytest.Collector) -> list[pytest.Item | pytest.Collector]:
        """The children of a collector as its report listed them, collected first if it has none."""

    def place(self, node: pytest.Item | pytest.Collector) -> tuple[object, ...]:
        """What tells a test or a collector from the others, also from one with its node id."""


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
    The classification keeps tests and groups under their node ids, so two
    files with one node id are a configuration error (open item 25), and so
    are two selected tests with one node id in two groups (open item 28).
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
        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path
        if paths.setdefault(file.nodeid, path) != path:
            raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], path))

    groups = {}
    selected: list[tuple[pytest.Item, Group]] = []  # beside the groups, since two tests can have one node id
    # For each group, the first selected test with each value of stop_on_failure, and the first
    # classified test with each value of no_partial_selection, the selected tests first.
    stop_values: dict[Group, dict[bool, str]] = {}
    whole_values: dict[Group, dict[bool, str]] = {}
    for item in items:
        wave = _wave(item, waves, default)
        group = Group(wave, *_group(item))
        if groups.setdefault(item.nodeid, group) != group:
            raise _two_groups(item.nodeid, groups[item.nodeid], group)
        selected.append((item, group))
        stop_values.setdefault(group, {}).setdefault(_stops(item), item.nodeid)
        whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)
    # Picking one of two values would be a silent guess, as with a wave declared twice.
    for group, tests in stop_values.items():
        if len(tests) > 1:
            raise _disagree(group, tests, "stop_on_failure")
    # The tests that are not selected, where they are classified: every error of their own markers
    # counts, and their agreement on no_partial_selection, but not on stop_on_failure (decision 18).
    left_out: dict[Group, dict[str, pytest.Item]] = {}
    if collection is not None:
        asking = {(group.kind, group.key) for group, tests in whole_values.items() if True in tests}
        for kind, item in _not_selected(selected, asking, collection):
            group = Group(_wave(item, waves, default), *_group(item))
            _stops(item)
            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)
            if group.kind == kind:  # its own group is read as well, but not in each copy of its file (_Collection._with_given)
                left_out.setdefault(group, {}).setdefault(item.nodeid, item)
    for group, tests in whole_values.items():
        if len(tests) > 1:
            raise _disagree(group, tests, _KEYWORD)
    wholes = frozenset(group for _, group in selected if True in whole_values[group])
    for group, others in left_out.items():
        if group in wholes:
            raise pytest.UsageError(_partial(config, group, list(others.values()), collection))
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
    and by="class" give such a test its file group, but by="class" the group
    of its class where a plugin makes a pytest.Class with no module around it.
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
    # Only for a test that a hook adds with no file above it can the node id say more (_file_key).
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
    """The first collector of this kind on the way down to the node, itself included, that has the path of the nearest file.

    A plugin can make a pytest.Module in a module, as pytest-describe does,
    with the path of the module.  One with another path is that of a file
    that a plugin collects in this one, and a file of its own.  The node is
    not asked for its file: a test can answer getparent itself, as those of
    sybil do, which know no file.
    """
    chain = node.listchain()
    file = next((one for one in reversed(chain) if isinstance(one, pytest.File)), None)
    return next((one for one in chain if isinstance(one, kind) and one.path == file.path), None)


def collectors_of_groups(node: pytest.Item | pytest.Collector) -> dict[str, pytest.Collector]:
    """The collectors of whose groups a test is, by the kind of the group: its nearest class and the module of its file."""
    holders = {"class": node.getparent(pytest.Class), "module": _outermost(node, pytest.Module)}
    return {kind: holder for kind, holder in holders.items() if holder is not None}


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
    that holds the marker must be at a place of decision 16 (_at_place), and
    for a group by class, for the same reason, it must not be a collector
    that a plugin makes in the class, nor a test below one (open item 28).
    These are errors whatever the value.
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
    if kind == "module" and not _at_place(holder, item):
        note = " (the marker may come from a base class of it)" if isinstance(holder, pytest.Class) else ""
        raise pytest.UsageError(
            f"{item.nodeid}: no_partial_selection of a group keyed by the module goes in the module's "
            f"pytestmark or on a test or a class directly in the module, not on {holder.nodeid}{note}: "
            f"{_written(marker)}"
        )
    return whole


def _at_place(holder: pytest.Item | pytest.Collector, node: pytest.Item | pytest.Collector) -> bool:
    """Whether the holder of a marker of the node is a place of no_partial_selection for a group keyed by the module.

    That is the module collector with none above it, a test directly under it
    or a class directly under it, where the check can see the marker without
    collecting (open item 21, decisions 3 and 16).  For a file that a plugin
    collects in a module, it is the module around it (open item 28).
    """
    module = next(one for one in node.listchain() if isinstance(one, pytest.Module))
    return holder is module or (holder.parent is module and isinstance(holder, (pytest.Item, pytest.Class)))


#: The kinds of group that take no no_partial_selection, and how its error names them.
_NO_KEYWORD = {"name": "a named group", "function": 'a group by="function"', "file": "a file group"}


def _not_selected(
    selected: list[tuple[pytest.Item, Group]], asking: set[tuple[str, str]], collection: Collection
) -> list[tuple[str, pytest.Item]]:
    """The tests that are not selected and are classified all the same, each with the kind of the group for which it was read: those
    of the groups by module, then those of the groups by class, each group in the order of the collection.

    They are classified (open item 21, decisions 13, 14 and 16) in the
    module collectors of a file where a selected test is in a group keyed by
    the module and a wave_group marker at a place of decision 16 asks for no
    partial selection for such a group, whatever its wave; and in a group by
    class of a selected test, when a wave_group marker asks for it for a
    group by class in it (_class_asks).  ``asking`` has the kind and the key
    of each group in which a selected test has the keyword with True.  In a
    group by class they are the tests whose nearest class has the node id that
    is the key of the group, also those below a collector that a plugin made
    in the class.  What a hook gives of such a module or class in the report
    of another collector is of it as well, after the tests of its own report,
    and what a hook gives of the directory or of another module in the report
    of a module is not of that module (open item 28).  Only True itself asks.

    The tests are told apart by their places, not by their node ids: in two
    blocks of one name, and as two cases of stacked parametrize decorators,
    two tests can have one node id.  A selected test that no report lists, as
    one that a hook puts in the place of a test, has no place of its own: it
    counts for one test with its node id (open item 28).
    """
    in_groups: dict[str, dict[str, list[pytest.Item]]] = {"module": {}, "class": {}}
    for item, group in selected:
        if group.kind in in_groups:
            in_groups[group.kind].setdefault(group.key, []).append(item)
    tests: list[tuple[str, pytest.Item]] = []
    reports = -1
    while reports < collection.reports():  # what is collected for one group can list more of it, or of another
        reports = collection.reports()
        tests = []
        for key, items in in_groups["module"].items():
            modules = list(dict.fromkeys(_outermost(item, pytest.Module) for item in items))
            known = dict.fromkeys([*modules, *collection.of_module(modules)])
            if ("module", key) in asking or any(_module_asks(key, node, collection) for node in known):
                collection.collect_around(modules)
                for node in collection.of_module(modules):
                    tests += [("module", test) for test in _tests(node, key, _in_module, collection)]
        for key, items in in_groups["class"].items():
            classes = list(dict.fromkeys(item.getparent(pytest.Class) for item in items))
            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):
                collection.collect_around(classes)
                for node in collection.of_class(classes):
                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]
    chosen = {item for item, _ in selected} if tests else set()
    places = {collection.place(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test
    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place
    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])
    left_out = []
    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates
        place = collection.place(test)
        if place in places:
            continue
        if replacing[test.nodeid]:
            replacing[test.nodeid] -= 1
            places[place] = test
        else:
            left_out.append((kind, test))
    return left_out


def _module_asks(key: str, node: pytest.Item | pytest.Collector, collection: Collection) -> bool:
    """Whether a module collector, or a test or a class directly in it, asks for a group keyed by the module.

    ``node`` is one of what the reports list of the module, a module
    collector or what a hook gives of it in another report, or the module
    object of a selected test, which can have no report.

    That is read without collecting: a class shows its markers, its bases'
    included, once its node's object is read, which runs no hook.  Where that
    fails or skips, the class has the markers that its node has, and the run
    goes on as without pytest-waves: a wrong marker, as with
    pytestmark = "slow", is an error where the class is collected, by pytest
    or for the check, and a class that a plugin makes can have a name that its
    module does not have.  Where a hook gives a test of a class in the report
    of the module, the class asks, not the test (open item 28).
    """
    if _child(key, node) is None and _asks(node, ("module", "class")):  # the module itself, not a pytest.Module in it
        return True
    nodes = [node]
    if isinstance(node, pytest.Module) and collection.reported(node):
        nodes += collection.children(node)
    for child in (_child(key, one) for one in nodes):
        if isinstance(child, pytest.Item) and _asks(child, ("module", "class")):
            return True
        if isinstance(child, pytest.Class):
            try:
                _ = collection.listed(child) and child.obj
            except (Exception, Skipped, Failed):
                child.__dict__.pop("_obj", None)  # pytest keeps the object first, and would not read its markers again
            if _asks(child, ("module",)):
                return True
    return False


def _child(key: str, node: pytest.Item | pytest.Collector) -> pytest.Item | pytest.Collector | None:
    """The node directly in the module with the node id ``key`` that this one is or is in.

    None for the module itself, for one of the directory or of another module,
    which a hook can give in the report of the module as well (open item 28),
    and for a file that a plugin collects in the module.
    """
    module = _outermost(node, pytest.Module)
    if module is None or module.nodeid != key:
        return None
    return next((one for one in node.listchain() if one.parent is module), None)


def _in_module(node: pytest.Item | pytest.Collector, key: str) -> bool:
    """Whether a test or a collector is in the module with the node id ``key``."""
    return _child(key, node) is not None


def _class_asks(key: str, known: list[pytest.Item | pytest.Collector], collection: Collection) -> bool:
    """Whether a wave_group marker asks for the group by class: that of a test directly in the class or, where a plugin
    made a collector in the class, that of the class itself.

    ``known`` is what the reports list of the class.  The tests of such a
    collector have the class's marker as well, and the keyword is an error on
    the collector and on its tests (_whole), so this is read without
    collecting it.  A class that has no report, as where a hook gives a test
    of it beside it and only that test is selected, is not collected to find
    out either (open item 28).
    """
    nodes = []
    for node in known:
        if not isinstance(node, pytest.Class):
            nodes.append(node)
        elif collection.reported(node):
            nodes += [child for child in collection.children(node) if _in_class(child, key)]
    asking = [
        node if isinstance(node, pytest.Item) and isinstance(node.parent, pytest.Class) else node.getparent(pytest.Class)
        for node in nodes
    ]
    return any(_asks(node, ("class",)) for node in asking)


def _in_class(node: pytest.Item | pytest.Collector, key: str) -> bool:
    """Whether the nearest class of a test or a collector, which a class itself is, has the node id ``key``."""
    cls = node.getparent(pytest.Class)
    return cls is not None and cls.nodeid == key


def _asks(node: pytest.Item | pytest.Collector, by: tuple[str, ...]) -> bool:
    """Whether the closest ``wave_group`` marker of the node asks for no partial selection with one of these ``by=``.

    Only a marker in a form shown asks, with no_partial_selection=True
    itself (open item 21, decisions 14 and 21): no name, no keyword but by,
    stop_on_failure and no_partial_selection, and stop_on_failure True or
    False if it is given.  For a group keyed by the module it asks at a place
    of decision 16 alone.  Any other marker asks for nothing, and is an error
    where its test is classified.
    """
    marker = node.get_closest_marker("wave_group")
    return (
        marker is not None
        and not marker.args
        and set(marker.kwargs) <= {"by", "stop_on_failure", _KEYWORD}
        and marker.kwargs.get("by") in by
        and marker.kwargs.get(_KEYWORD) is True
        and isinstance(marker.kwargs.get("stop_on_failure", False), bool)
        and ("module" not in by or _at_place(next(node.iter_markers_with_node("wave_group"))[0], node))
    )


def _tests(
    node: pytest.Item | pytest.Collector,
    key: str,
    inside: Callable[[pytest.Item | pytest.Collector, str], bool],
    collection: Collection,
    read: dict[int, list[pytest.Item | pytest.Collector]] | None = None,
) -> list[pytest.Item]:
    """A test itself, or every test below a collector that is in the module or the class with the node id ``key``, as the reports
    list them.  ``inside`` says whether a node is.  What is not, is not collected.  ``read`` has what each report read so far lists,
    by its id(): each is read once, also that of a directory that a hook gives in the report of a module in it."""
    if isinstance(node, pytest.Item):
        return [node]
    read = {} if read is None else read
    children = collection.children(node)
    if id(children) in read:
        return []
    read[id(children)] = children
    tests = []
    for child in children:
        if inside(child, key):
            tests += _tests(child, key, inside, collection, read)
    return tests


def _partial(config: pytest.Config, group: Group, tests: list[pytest.Item], collection: Collection) -> str:
    """The error of a partial selection: the group, up to five of the tests left out, and how to run the whole group."""
    names = ", ".join(test.nodeid for test in tests[:5])
    if len(tests) > 5:
        others = len(tests) - 5
        names += f" and {others} other{'s' if others > 1 else ''}"
    return (
        f"{title(group)} {group.key!r} of wave {group.wave!r} allows no partial selection ({_KEYWORD}=True), "
        f"but the run leaves out {names}: select the whole group, as with: {_command(config, group, tests[0], collection)}"
    )


def _command(config: pytest.Config, group: Group, test: pytest.Item, collection: Collection) -> str:
    """The command that runs the whole group, as the user would type it in the directory of this run.

    Its argument is the path of the file in which pytest finds the group, from
    the directory of the run: a node id is relative to the root directory.
    Where pytest does not take that path, the command is one for the directory
    of the file: there the name of the file is enough, and where pytest does
    not take the name either, the directory is what it takes.  For a group by
    class, and for a pytest.Module that a plugin makes in a file of its own or
    in another module, the names of the collectors below the file follow, by
    which pytest looks for them.  They are left out where they would not run
    the whole group: where pytest does not find all of it by them, as where a
    hook gives tests of a class in the report of the module, in place of the
    class or beside it, or where a plugin gives one node id to two classes
    with two names, or in two collectors with two names.  But a class with one
    node id in two files is named in one of them, and so is such a module
    where both have one path.  A class that a plugin makes with no file above
    it is run by the path of its directory, after which pytest takes no names,
    and a module that a hook gives in the reports of other directories by that
    of the directory around all in whose reports the group is
    (Collection.other_directory).
    """
    collector = test.getparent(pytest.Class) if group.kind == "class" else _outermost(test, pytest.Module)
    nodes = collection.of_class([collector]) if group.kind == "class" else collection.of_module([collector])
    file = _first_file(collector, collection)  # not that of the test: a class that a plugin makes can have files in it
    above = file or collector.getparent(pytest.Directory) or test.session
    elsewhere = collection.other_directory(group.kind, nodes, above.path)
    path = elsewhere or above.path
    argument, directory, note = _argument(_from_run(config, path)), "", ""
    if argument is None:
        argument, directory = _argument(path.name), f" in the directory '{_from_run(config, path.parent)}'"
        note = ' (pytest takes no path with "[" or "::" as an argument)'
    if group.kind == "module" and group.key == above.nodeid:
        nodes = [above]  # every module to which a plugin gives the node id of the file is in one group, which the path alone runs
    names = None if elsewhere else _names(nodes[0], collection)
    # What is below the first is run with it.
    found = names is not None and all((_names(node, collection) or [])[: len(names)] == names for node in nodes)
    parts = [argument, *(names or [])]
    if argument is None or not found or _cut(parts) != parts:
        return f"pytest {argument or '.'}{directory}, which runs the other tests there as well{note}"
    return f"pytest {'::'.join(parts)}{directory}{note}"


def _first_file(node: pytest.Item | pytest.Collector, collection: Collection) -> pytest.File | None:
    """The first pytest.File on the way down to the node whose path exists.

    Where the file is directly in a directory, pytest finds what is in it by
    its path and the names after that, also a module to which a plugin gives
    another path, as that of a file that it includes or one of which there is
    no file.  But it does not find a module there to which the reports do not
    come from that file (Collection.lists), as where a hook adds a test of
    another file at the end, or gives the module in the report of the
    directory: that file it finds by its own path.  It takes no path that does
    not exist, as that of a module that a hook makes up, and finds no file to
    which a hook gave a str as its path.
    """
    file = None
    for one in node.listchain():
        if isinstance(one, pytest.File) and isinstance(one.path, Path) and one.path.exists():
            if file is None or one.path != file.path and not collection.lists(file, one):
                file = one
    return file


def _names(node: pytest.Item | pytest.Collector, collection: Collection) -> list[str] | None:
    """The names after the path of its file by which pytest finds the node, or None where it does not find it by them.

    So it is after the path of a directory, which a plugin can collect as a
    pytest.File, and where the reports have the file in another collector with
    its path, as in one that a plugin puts around each file: that one pytest
    finds by it.
    """
    file = _first_file(node, collection)
    if file is None:
        return None
    chain = node.listchain()[len(file.listchain()) :]
    if chain and (file.path.is_dir() or collection.in_another(file)):
        return None
    names = [collection.name(one) for one in chain]
    return None if None in names else names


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


def _two_groups(nodeid: str, first: Group, second: Group) -> pytest.UsageError:
    """The error for two selected tests with one node id in two groups, which can differ by the wave alone (open item 28)."""
    names = " and ".join(f"the {title(group)} {group.key!r} of wave {group.wave!r}" for group in (first, second))
    return pytest.UsageError(
        f"two tests have the same node id, {nodeid!r}, but not the same group: {names}. pytest-waves tells tests apart by their "
        "node ids: rename one of the two, or put both in one group of one wave"
    )


def unknown(nodeid: str) -> pytest.UsageError:
    """The error for a test of the run that no test was classified under the node id of (open item 28)."""
    return pytest.UsageError(
        f"{nodeid}: a hook put this test into the run, or gave it this node id, after pytest-waves had read the tests at the end "
        "of the collection, so its wave is not known. Do it in pytest_collection_modifyitems instead; with anyio, put its marker "
        "in the test file or set anyio_mode = auto; with a plugin that collects while the tests run, as pytest-cleanslate does, "
        "run without waves (--no-waves)"
    )


def moved(nodeid: str) -> pytest.UsageError:
    """The error for a test of the run for whose group no place is left where it stands (open item 28).

    It is the first such test, which need not be the one that the hook
    touched: a test that a hook puts first leaves no place for those of the
    groups before its own.
    """
    return pytest.UsageError(
        f"{nodeid}: this test is not in a place of its group: after pytest-waves had put the tests in order at the end of the "
        "collection, a hook moved a test, put one in once more or one of an earlier collection, or gave one the node id of a test "
        "of another group. So the waves and the groups would not run in their order. Do it in pytest_collection_modifyitems instead"
    )


def out_of_order(nodeid: str, wave: str, other: str, *, late: bool) -> pytest.UsageError:
    """The error for a test that starts while one of an earlier wave has not run, or once one of a later wave has started (open item 28)."""
    when = f"after a test of wave {other!r}" if late else f"while tests of wave {other!r} have not run yet"
    return pytest.UsageError(
        f"{nodeid}: this test of wave {wave!r} starts {when}: a plugin or a hook runs the tests in an order of its own, so the waves "
        "do not hold. Run without it, or without waves (--no-waves)"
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
