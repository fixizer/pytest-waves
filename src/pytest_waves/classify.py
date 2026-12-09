"""Classification: the wave and the group of every selected test, and which groups stop at their first failure.

It also finds the configuration errors and identifies the runs that
pytest-waves leaves alone (section 2 of docs/design/pytest-waves-architecture.md).
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

import pytest


class Group(NamedTuple):
    """A group: its wave, its kind and its key.  The same key in another wave, or of another kind, is another group."""

    wave: str
    #: What the key is: "module", "class", "function", "name" or "file".  A group given a name that
    #: equals the node id of a module is not the group of that module, and the group of a file is
    #: not that of the module with the same path (open item 23).
    kind: str
    #: The node id of the module, class or function, the name of the group, or for a file group the
    #: path part of the node id of its tests: a file, a directory, or "" directly under the session.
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


def classify(config: pytest.Config, items: Sequence[pytest.Item]) -> Classification | None:
    """Determine the wave and the group of every selected test.

    Returns None for a run that pytest-waves leaves alone: no setting is used
    and no selected test has a marker.  Raises ``pytest.UsageError`` for a
    configuration error.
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

    groups = {}
    # For each group, the first selected test with each value of stop_on_failure.
    stop_values: dict[Group, dict[bool, str]] = {}
    for item in items:
        wave = _wave(item, waves, default)
        group = groups[item.nodeid] = Group(wave, *_group(item))
        stop_values.setdefault(group, {}).setdefault(_stops(item), item.nodeid)
    # Picking one of two values would be a silent guess, as with a wave declared twice.
    for group, tests in stop_values.items():
        if len(tests) > 1:
            raise pytest.UsageError(
                f"{tests[True]} and {tests[False]} are in one {title(group)}, {group.key!r} of wave {group.wave!r}, "
                "but only the first has stop_on_failure=True: the tests of a group must agree on it"
            )
    stops = frozenset(group for group, tests in stop_values.items() if True in tests)
    return Classification(waves, frozenset(continue_on_failure), groups, stops)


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

    A test that no pytest.Module collected is grouped by its file, by the
    path part of its node id (open item 23): a test that another plugin
    collects from a file with a pytest.File of its own, as pytest-ruff and
    pytest-mypy do, beside the module of the same path, and a test that a
    hook adds with no file above it, whose key is the path that its node id
    names: that of the directory it is added under, or "" directly under the
    session.  pytest's doctest collectors are modules.  by="module" and by="class" give such a test its
    file group.
    """
    marker = item.get_closest_marker("wave_group")
    # Either form may have stop_on_failure as well; _stops checks its value.
    keywords = set(marker.kwargs) - {"stop_on_failure"} if marker is not None else set()
    if marker is None:
        by = "module"
    elif len(marker.args) == 1 and not keywords and isinstance(marker.args[0], str):
        return "name", marker.args[0]
    elif not marker.args and keywords == {"by"} and marker.kwargs["by"] in ("module", "class", "function"):
        by = marker.kwargs["by"]
    else:
        raise _wrong_form(item, marker)

    # The class and function keys come from the collection tree, not from splitting
    # the node id of the test: a parametrized id may itself contain "::" or "[".
    if by == "function":
        if isinstance(item, pytest.Function):
            # All parametrized cases of the function.
            return "function", f"{item.parent.nodeid}::{item.originalname}"
        return "function", item.nodeid
    if by == "class":
        cls = item.getparent(pytest.Class)
        if cls is not None:
            return "class", cls.nodeid
    kind = "module" if item.getparent(pytest.Module) is not None else "file"
    return kind, item.nodeid.split("::", 1)[0]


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


def _wrong_form(item: pytest.Item, marker: pytest.Mark) -> pytest.UsageError:
    return pytest.UsageError(
        f'{item.nodeid}: wave_group marker must have the form wave_group("name") or '
        f'wave_group(by="module" | "class" | "function"), with stop_on_failure=True or False if wanted, '
        f"not {_written(marker)}"
    )


def _written(marker: pytest.Mark) -> str:
    """The marker rebuilt as a call, close to how it is written in the test file."""
    arguments = [repr(value) for value in marker.args]
    arguments += [f"{name}={value!r}" for name, value in marker.kwargs.items()]
    return f"{marker.name}({', '.join(arguments)})"
