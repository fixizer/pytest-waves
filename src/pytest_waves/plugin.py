"""The pytest plugin, registered under the name ``waves``.

It registers the options, the settings and the markers, puts the tests in wave
order, skips the tests of blocked waves and prints the plan.  This is the
sequential run, stage 1 of section 7 in docs/design/pytest-waves-architecture.md.
The parallel run with pytest-xdist comes with the later stages.
"""
from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence

import pytest

from pytest_waves.classify import Classification, Group, classify
from pytest_waves.state import WaveState


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("waves")
    group.addoption(
        "--waves-plan",
        action="store_true",
        default=False,
        help="Print the waves with their groups and tests, and run no test.",
    )
    group.addoption(
        "--no-waves",
        action="store_true",
        default=False,
        help="Turn pytest-waves off: no ordering, distribution, blocking or configuration errors.",
    )
    parser.addini("waves", "Wave names in run order.", type="args", default=[])
    parser.addini("waves_default", "Wave of the tests without a wave marker.", type="string", default="")
    parser.addini(
        "waves_continue_on_failure",
        "Waves whose failure does not block the next wave.",
        type="args",
        default=[],
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "wave(name): put the test in the wave of this name.")
    config.addinivalue_line(
        "markers",
        "wave_group(name=None, *, by=None): put the test in the group of this name, "
        'or group the tests by="module" (the default), "class" or "function".',
    )
    # Turned off, pytest-waves registers its markers and settings and does nothing else.
    if not config.getoption("no_waves"):
        config.stash[_run_key] = run = _Run()
        config.pluginmanager.register(run)


class _Run:
    """Order and blocking in one pytest run."""

    def __init__(self) -> None:
        #: None before collection has finished, and in a run that pytest-waves leaves alone.
        self.classification: Classification | None = None
        self._state: WaveState | None = None

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_finish(self, session: pytest.Session) -> None:
        """Classify the tests and put them in order.

        This is the very end of collection.  Every other reordering, such as
        --ff, is done by now and cannot move a test out of its wave.
        """
        self.classification = classify(session.config, session.items)
        if self.classification is not None:
            _put_in_order(session.items, self.classification)
            self._state = WaveState(self.classification.waves, self.classification.continue_on_failure)

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item: pytest.Item) -> None:
        """Skip the test of a blocked wave before any of its fixtures is set up.

        The tests are in wave order, so the waves before this one have finished.
        """
        wave = self._wave(item.nodeid)
        if wave is not None:
            cause = self._state.blocked_by(wave)
            if cause is not None:
                pytest.skip(f"wave {wave!r} is blocked: wave {cause!r} failed")

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        wave = self._wave(report.nodeid)
        if wave is not None:
            self._state.add_report(wave, report)

    def _wave(self, nodeid: str) -> str | None:
        if self.classification is None:
            return None
        group = self.classification.groups.get(nodeid)
        return group.wave if group is not None else None


_run_key = pytest.StashKey[_Run]()


def _put_in_order(items: list[pytest.Item], classification: Classification) -> None:
    """Sort the tests by wave and, inside a wave, group after group.

    A group stands where its first test stood.  The tests of a group keep the
    order pytest gave them.
    """
    wave_index = {wave: index for index, wave in enumerate(classification.waves)}
    first: dict[Group, int] = {}
    for position, item in enumerate(items):
        first.setdefault(classification.groups[item.nodeid], position)

    def key(item: pytest.Item) -> tuple[int, int]:
        group = classification.groups[item.nodeid]
        return wave_index[group.wave], first[group]

    items.sort(key=key)


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session: pytest.Session) -> bool | None:
    """Print the plan in place of running the tests.

    This does not depend on what else pytest-waves does in the run: with
    --waves-plan no test is run, also when pytest-waves is turned off or leaves
    the run alone.  There is no plan then, and one line says why.
    """
    config = session.config
    if not config.getoption("waves_plan"):
        return None
    if session.testsfailed and not config.getoption("continue_on_collection_errors"):
        return None  # pytest stops the run because of the collection errors
    run = config.stash.get(_run_key, None)
    lines: Iterable[str]
    if run is None:
        lines = ["no plan: pytest-waves is turned off (--no-waves)"]
    elif run.classification is None:
        lines = ["no plan: this run uses none of the pytest-waves settings and markers"]
    else:
        lines = _plan(run.classification, session.items)
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    write = reporter.write_line if reporter is not None else print
    if reporter is not None and config.get_verbosity() >= 0:
        write("")  # set the plan off from the header, as --collect-only does with its tree
    for line in lines:
        write(line)
    return True


def _plan(classification: Classification, items: Sequence[pytest.Item]) -> Iterator[str]:
    """The lines of the plan: every wave with its groups, every group with its tests."""
    for wave in classification.waves:
        yield f"wave {wave} (continue on failure)" if wave in classification.continue_on_failure else f"wave {wave}"
        tests: dict[Group, list[str]] = {}
        for item in items:
            group = classification.groups.get(item.nodeid)
            if group is not None and group.wave == wave:
                tests.setdefault(group, []).append(item.nodeid)
        for group, nodeids in tests.items():
            yield f"  group {group.key}"
            yield from (f"    {nodeid}" for nodeid in nodeids)
