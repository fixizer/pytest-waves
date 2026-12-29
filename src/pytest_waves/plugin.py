"""The pytest plugin, registered under the name ``waves``.

It registers the options, the settings and the markers, puts the tests in wave
order, skips the tests of blocked waves and prints the plan.  This is the
sequential run, stage 1 of section 7 in docs/design/pytest-waves-architecture.md.
A group that stops at its first failure (stage 6) has its remaining tests
skipped by the process that runs it, a worker as well as a sequential run.

In the parallel run with pytest-xdist, stages 2 to 5, the workers put their
classification into the channel, and if they found a configuration error,
the controller ends the run with it.  Otherwise the scheduler hands the
groups to the workers, wave after wave.  The controller decides from the
reports of all workers whether a wave runs and puts the verdict into the
channel, and the workers skip the tests of a blocked wave.  When pytest stops
the run or a worker crashes, no later wave starts.  A worker crash ends the
run, and if pytest-xdist has no test to report as failed for the worker, the
controller reports an error for the worker.

A test that failed to collect has no known wave, so a run with collection
errors runs no test, also with --continue-on-collection-errors (open item
18).  pytest stops a sequential run without the option itself; with the
option, pytest-waves stops it the same way at the start of the run phase.
In a parallel run, the scheduler stops it before it hands out any test,
while no worker sends its test list again (open item 26).

Every report of a test carries the attribute waves (stage 7, open item 19):
the wave and the group of the test and, on the setup report of a test that
pytest-waves skips, the skip with its cause.  The process that runs the test
sets it, and the controller sets it on the report of a worker crash, which
pytest-xdist makes there.

A group that allows no partial selection (stage 8, open item 21) is checked
by the process that collects the tests, a worker as well as a sequential
run, at the end of a whole collection: the tests of such a group come from
a copy of the children of every collector's report but the session's, and the
collectors without a report that hold tests of the group, or whose report can
list more of it, are collected for the check.

A failure counts, for its wave and for the stop of its group, only if a
plugin does not run its attempt again (state.py; open item 28).

A hook can change the tests after pytest-waves has put them in order (open
item 28).  A test whose wave is not known then, or that is not in a place of
its group, ends the run with a configuration error, from the process that
finds it: a worker hands it to the controller.  From the run loop on, a test
is known by its object and not by its node id, and so are its reports.  A
plugin can also start the tests in an order of its own: in a sequential run,
one that starts out of the order of the waves ends the run the same way.
"""
from __future__ import annotations

import os
import re
import sys
from collections import Counter
from collections.abc import Generator, Iterable, Iterator, Mapping, MappingView, Sequence, Set
from copy import deepcopy
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, NoReturn

import pytest
# Not pytest.exit.Exception and pytest.xfail.Exception: a plugin that is loaded before pytest-waves can have put its own functions there.
from _pytest.outcomes import Exit, XFailed
from _pytest.runner import collect_one_node

from pytest_waves.channel import Channel, Verdict
from pytest_waves.classify import Classification, Group, classify, collectors_of_groups, moved, out_of_order, title, unknown
from pytest_waves.scheduler import WaveScheduling
from pytest_waves.state import Failures, WaveState

if TYPE_CHECKING:
    from xdist.workermanage import WorkerController

#: The public names of pytest as they were when pytest-waves was imported.  A plugin can put something else in the place of one, as a
#: function in that of a class, and so can a fixture that is still set up when the next test comes, as with mock.patch.
pytest = SimpleNamespace(**{name: getattr(pytest, name) for name in pytest.__all__})

#: The keys under which a worker of a parallel run finds, in its input, the directory
#: of the channel and the number that the controller gave it.
_CHANNEL = "waves_channel"
_WORKER = "waves_worker"
#: The key under which the controller finds, in the output of a worker, the configuration error with which the worker ended the run.
_ERROR = "waves_error"
#: The key under which the controller finds, in the output of a worker, the test that it left out, and the wave of that test.
_LEFT_OUT = "waves_left_out"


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
        help="Turn pytest-waves off: no ordering, distribution, blocking, stopping, report.waves or configuration errors.",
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
        "wave_group(name=None, *, by=None, stop_on_failure=False, no_partial_selection=False): "
        'put the test in the group of this name, or group the tests by="module" (the default), "class" or "function"; '
        "with stop_on_failure=True, the rest of the group is skipped after its first failure; "
        "with no_partial_selection=True, a group by module or by class may be selected only whole.",
    )
    # The plan comes from a sequential run, even when pytest-xdist is asked to
    # distribute the tests.  pytest-xdist creates its distributed session in a
    # later implementation of this hook, and only when the mode is not "no".
    # Without pytest-xdist there is no dist option, so the default "no" applies.
    if config.getoption("waves_plan") and config.getoption("dist", "no") != "no":
        config.option.dist = "no"
    # When turned off, pytest-waves registers its markers and settings and does nothing else.
    if not config.getoption("no_waves"):
        config.stash[_run_key] = run = _Run(config)
        config.pluginmanager.register(run)
        if run.worker is None:
            config.pluginmanager.register(_Controller(config))
            if config.getini("waves"):
                # A worker crash ends the run, so pytest-xdist is not to start a worker in place of one
                # that crashed.  It reads the limit when it creates its distributed session, in a
                # later implementation of this hook.
                config.option.maxworkerrestart = "0"


class _Run:
    """Ordering, blocking and the stop of groups in a process that collects the tests and runs them.

    That is the sequential run, or one worker of a parallel run.  One worker
    runs the whole of a group, so the stop of a group is kept here.
    """

    def __init__(self, config: pytest.Config) -> None:
        #: None before collection has finished, in a run that pytest-waves leaves alone, and in
        #: a worker that found a configuration error.
        self.classification: Classification | None = None
        #: The wave state of a sequential run.  A worker of a parallel run has none: it runs only
        #: some of the tests, so it reads the verdicts that the controller writes into the channel.
        self._state: WaveState | None = None
        # pytest-xdist gives a worker its input before it configures the plugins.
        workerinput = getattr(config, "workerinput", None)
        #: The worker number of this process in a parallel run.  None in every other process.
        self.worker: int | None = None if workerinput is None else workerinput[_WORKER]
        self._channel = None if workerinput is None else Channel(workerinput[_CHANNEL])
        #: The verdicts that this worker has read (_verdict).
        self._verdicts: dict[str, Verdict] = {}
        #: The failures of the tests that this process ran, for the wave state and for the stop of a group.
        self._failures = Failures()
        #: The skip of each test that this process skipped when it was last set up, with its cause, for the setup report.
        self._skips: dict[str, dict[str, object]] = {}
        #: For the stop of a group (take_turn): the tests of the present row by their id(), since two of a group can have one node id,
        #: those of the rows before it, and the last test that came, with the one that it named as the next.
        self._row: dict[int, str] = {}
        self._came: set[str] = set()
        self._last_pair: tuple[str | None, str | None] = None, None
        #: The last test that came, if it has failed itself and came with its whole group once more.
        self._with_group: str | None = None
        #: The tests that have had a failed report, also one of an attempt that a plugin has run again.
        self._had_failure: set[str] = set()
        #: The note of each test of the run by its id(), since a hook can give it another node id, and before 9.2 pytest hashes a test
        #: by its node id: the test itself, so that no later one has its id() once a hook has taken it out of the run, and the node id
        #: under which it was classified.
        self._tests: dict[int, tuple[pytest.Item, str]] = {}
        #: For each collection of the session, the groups of its tests in the order in which they were put then (compare).
        self._orders: list[list[Group]] = []
        #: Whether a run loop has begun since the last collection, and whether the tests were compared when the first one started
        #: since then (compare).
        self._begun = self._compared = False
        #: The tests that have run in this process, with None for what is no test of the run, and those that have started since the
        #: collection, which are waited for also once a hook has taken them out of the session (_in_order).
        self._over: set[str | None] = {None}
        self._started: dict[str, None] = {}
        #: Whether pytest is collecting the tests of the run (pytest_collection).  The session while its tests have to start in the order
        #: of the waves, and the place among the waves of the last one of which a test has started since the collection (_in_order).
        self._collects = False
        self._ordered: pytest.Session | None = None
        self._latest = 0
        #: The test that this process runs, the innermost where a plugin runs one inside another.
        self.running: pytest.Item | None = None
        #: The hooks that are to be outside of all others.  They are registered once the collection is over.
        self._around = _Around(self)
        #: The children of the collectors' reports, for whole-group selection (open item 21).  The copy
        #: is kept for the session: the reports of an earlier collection of the session count (decision 25).
        self._collection = _Collection()
        #: The exception that was pending when the wrapper of pytest_collection_modifyitems was entered
        #: in the collection that is under way (decision 15): None if there was none, and where the
        #: wrapper was never entered.  pytest_collection_finish resets it once it is read.
        self._pending: BaseException | None = None

    @pytest.hookimpl(wrapper=True, trylast=True)
    def pytest_make_collect_report(self, collector: pytest.Collector) -> Generator[None, pytest.CollectReport, pytest.CollectReport]:
        """Copy the children of every collector's report but the session's, for whole-group selection (open item 21), and note
        the files, for two with one node id (open item 25).

        The copy is kept with the collector, not under its node id: a
        module's DoctestModule has the module's node id.  The wrapper is
        trylast, so it resumes before the plain wrapper of --lf, which drops
        tests from a module's report, in place: a copy keeps them.  What a
        hook gives a report in place of a list can be such that it can be read
        only once, as an iterator or a progress bar over one, and pytest reads
        it after this: it is read into a list first, and pytest gets an
        iterator again in place of one (open item 28).
        """
        own, self._collection.own = self._collection.own, isinstance(collector, pytest.Session)
        try:
            report = yield
            children = report.result
            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read
                children = list(children)
                report.result = iter(children) if isinstance(report.result, Iterator) else children
        finally:
            self._collection.own = own
        self._collection.add(collector, children)
        if isinstance(collector, pytest.File):
            self._collection.files.append(collector)
        return report

    def pytest_collectstart(self, collector: pytest.Collector) -> None:
        """Count a collector as one that reported, without children, once its collection starts (open item 28).

        pytest makes no report where the collection ends with an exception
        such as SystemExit, but another plugin can make one that the wrapper
        above does not see.  So the check does not collect the collector
        again, except after an exception with which pytest ends the run
        (_Collection.children).  Among the files (open item 25) it does not
        count yet.
        """
        self._collection.add(collector, [])

    def pytest_deselected(self, items: Sequence[pytest.Item]) -> None:
        """Note the tests that are left out by an option such as -k: pytest came to them all the same (open item 28).

        A plugin can hand over objects of its own in their place, which have
        no parent and no node id, as pytest-testmon does.  They count for
        nothing.
        """
        self._collection.tests.extend(item for item in items if isinstance(item, pytest.Item))

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_collection(self) -> Generator[None, object, object]:
        """Note that pytest collects the tests of the run: what the session collects later, it collects for a plugin (_in_order)."""
        before, self._collects = self._collects, True
        try:
            return (yield)
        finally:
            self._collects = before

    @pytest.hookimpl(wrapper=True)
    def pytest_collection_modifyitems(self) -> Generator[None, None, None]:
        """Note the exception that is pending when this wrapper is entered (open item 21, decision 15).

        Whole-group selection is checked on a whole collection only (see
        _whole).  pytest calls this hook only at the end of a collection that
        no exception ended, and pytest_collection_finish in every case, with
        the exception that ended the collection pending.  The exception
        pending when this wrapper is entered, if any, is one that an outer
        frame is handling, as when pytest.main() is called in an except
        clause, and it is still pending at the end of a whole collection.
        The note is made on entry: an implementation inside the wrapper may
        raise an exception that a wrapper outside it catches, and the
        collection is whole all the same.  It is whole as well where a
        wrapper outside this one raises before its yield and another catches
        the exception: pluggy does not enter this wrapper then, and nothing
        is noted, which is right while no outer frame handles an exception.
        The note is for one collection: pytest_collection_finish resets it.

        What the session collects now it collects for a hook (open item 28).
        """
        self._pending = sys.exc_info()[1]
        self._collection.own = False
        try:
            return (yield)
        finally:
            self._collection.own = True

    def _whole(self, session: pytest.Session) -> bool:
        """Whether the collection is whole, at its very end (pytest_collection_finish; decision 15)."""
        pending = sys.exc_info()[1]
        return (
            (pending is None or pending is self._pending)
            and not session.shouldfail
            and not session.shouldstop
        )

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_finish(self, session: pytest.Session) -> None:
        """Classify the tests and put them in order.

        This is the very end of collection.  Every other reordering, such as
        --ff, is done by now and cannot move a test out of its wave.  A worker
        of a parallel run has not yet told the controller that it has finished
        its collection: pytest-xdist does that in a later implementation of
        this hook.  So when the controller reads the channel, it finds what the
        worker writes there now.

        Whole-group selection is checked on a whole collection only (open
        item 21, decision 15): once -x or --maxfail is reached, or pytest
        stops the run otherwise, session.shouldfail or session.shouldstop is
        set, and pytest would stop the collection for the check.  The note
        of the wrapper is reset once it is read: a plugin can make the
        session collect again, and a collection in which the wrapper is
        never entered must not find the note of an earlier one.
        """
        try:
            self._collection.tests.extend(session.items)
            collection = self._collection if self._whole(session) else None
            self._pending = None
            classification = classify(session.config, session.items, collection, self._collection.files)
        except pytest.UsageError as error:
            if self.worker is None:
                raise
            # Every worker finds the error, and the controller of pytest-xdist 3.8.0 sees a worker
            # that exits with it only as a worker that has exited.  So the worker carries on, and
            # the controller ends the run with the error, once.
            self._channel.write_configuration_error(self.worker, str(error))
            return
        if classification is not None:
            self.classification = classification.with_earlier(self.classification)
            if self.worker is not None:
                self._channel.write_classification(self.worker, self.classification)
            else:
                self._state = WaveState(
                    self.classification.waves, self.classification.continue_on_failure, self._failures
                )
            if not hasattr(session.items, "sort"):  # a hook can set another sequence, as a tuple, which pytest takes
                session.items = list(session.items)
            _put_in_order(session.items, self.classification)
            self._begun = self._compared = False
            self._ordered = session if self.worker is None and self._collects else None
            self._latest = 0
            self._started = {}
            self._orders.append([self.classification.groups[item.nodeid] for item in session.items])
            self._tests.update((id(item), (item, item.nodeid)) for item in session.items)
            if not session.config.pluginmanager.is_registered(self._around):  # a session can end its collection more than once
                session.config.pluginmanager.register(self._around)

    @property
    def sequential(self) -> bool:
        """Whether this process is a sequential run that pytest-waves takes part in.

        Only such a run has a wave state: a worker reads the verdicts from the
        channel, the controller of a parallel run collects nothing, and a run
        that pytest-waves leaves alone has no classification.
        """
        return self._state is not None

    def compare(self, items: Sequence[pytest.Item], config: pytest.Config, *, begun: bool = False) -> None:
        """End the run if a hook has put a test into it, or moved one out of the places of its group, since they were put in order.

        The groups of the tests have to come in the order in which they were
        put, each at most as often as it had tests in that place: a test may
        be gone, and may change places inside its group.  Before the run loop
        begins, a test may not have a node id either that no test of its
        group had.  From then on (``begun``) it is known by its object: a run
        loop of a plugin's own can give each test another node id right
        before it starts it, as pytest-loop 1.0.13 does.  Where a plugin has
        the session collect more than once, it is the order of one of the
        collections: tests of an earlier one that a hook puts beside those of
        the last have no place, unless one of the collections has a place for
        all of the tests.  A run loop begins anew after each.
        """
        if self.classification is None:
            return
        groups = self.classification.groups
        begun = begun or self._begun  # a plugin can begin the run loop once more
        notes = [self._note(item) for item in items]
        for item, test in notes:
            if test not in groups or not begun and item.nodeid not in groups:
                self._end(unknown(item.nodeid), config)

        def misplaced(order: list[Group]) -> str | None:
            rest = iter(order)
            for item, test in notes:
                if not begun and groups[item.nodeid] != groups[test] or groups[test] not in rest:  # "in" goes on there
                    return item.nodeid
            return None

        if all(map(misplaced, reversed(self._orders))):
            self._end(moved(misplaced(self._orders[-1])), config)
        self._tests.update((id(note[0]), note) for note in notes)  # one that a hook put in the place of another has none yet
        if not begun:
            self._begun = True

    def before(self, item: pytest.Item) -> None:
        """Take note of the test that is about to start in this process, if it was classified.

        Before the first one after each collection the tests are compared
        once more: a pytest_runtestloop of a plugin or of a conftest file
        that is not tryfirst comes after the one below.  The comparison
        counts only when it has found nothing, since a plugin can keep the
        error for the end and go on with the next test, as
        pytest-robotframework does.
        """
        if not self._compared:
            self.compare(item.session.items, item.config, begun=True)
            self._compared = True
        if self._test_of(item) is not None:
            self._tests[id(item)] = self._note(item)

    def start(self, item: pytest.Item) -> None:
        """End the run at the start of a test that was not classified, or that is out of the order of the waves."""
        if id(item) not in self._tests:
            self._end(unknown(item.nodeid), item.config)
        self._in_order(item.nodeid, self._test_of(item))

    def _in_order(self, nodeid: str, test: str | None) -> None:
        """End a sequential run at the start of a test that is out of the order of the waves (open item 28).

        The tests are in that order when the run loop begins (compare), but a
        plugin can have a run loop of its own, and a hook can move them while
        they run.  When the first test of a wave starts, no test of an
        earlier wave may be left in the session or be under way, and after
        that none may start.  One that a hook has taken out of the session
        before it started is not waited for.  A test that has run can start
        again at any time: a plugin can run a failed one once more, or run
        them all again.  In a parallel run the scheduler gives out the tests.
        And once a plugin has the session collect while the tests run, nothing
        is looked at until the tests of the run are collected anew: the runner
        of buildkite-test-collector collects whole files for the tests that it
        was given, and runs only these.
        """
        if self._ordered is None or test in self._over:
            return
        waves, wave = self.classification.waves, self._wave(test)
        place = waves.index(wave)
        if place < self._latest:
            raise out_of_order(nodeid, wave, waves[self._latest], late=True)
        if place > self._latest:
            for left in (*self._started, *map(self._test_of, self._ordered.items)):
                if left not in self._over and waves.index(self._wave(left)) < place:
                    raise out_of_order(nodeid, wave, self._wave(left), late=False)
            self._latest = place
        self._started[test] = None

    def _made(self, report: pytest.TestReport, item: pytest.Item, call: pytest.CallInfo[None]) -> None:
        """Take a report that pytest makes of a test, for the order of the waves.

        A plugin can run a test without pytest_runtest_protocol, as
        pytest-asyncio-concurrent does with its tests, after all others.  The
        first report of its setup or its call says that such a test has
        started, unless the setup was skipped or ended with pytest.xfail, as
        with the mark skip or xfail(run=False): then its body does not run.
        And a test has run when the report of its teardown is made: a plugin
        can log none, or run another test before pytest_runtest_protocol is
        over.
        """
        test = self._test_of(item)
        if report.when == "teardown":
            self._over.add(test)
        elif test != self._current():
            # pytest makes the report of an xfail one of a skip in a wrapper that resumes after this one.
            skipped = report.skipped or call.excinfo and isinstance(call.excinfo.value, XFailed)
            if report.when != "setup" or not skipped:
                self._in_order(item.nodeid, test)

    def finish(self, item: pytest.Item) -> None:
        """Take note that a test has run in this process, or was skipped."""
        self._over.add(self._test_of(item))

    def _end(self, error: pytest.UsageError, config: pytest.Config) -> NoReturn:
        """End the run with a configuration error once the collection is over.

        A worker hands it to the controller, which ends the run with it: to
        pytest-xdist 3.8.0 a worker that ends with an error of this kind has
        ended normally.
        """
        if self.worker is not None:
            config.workeroutput[_ERROR] = str(error)
        raise error

    def leave_out(self, item: pytest.Item, nextitem: pytest.Item | None) -> bool | None:
        """In a worker, leave out a test released without a next item before its wave had a verdict.

        A worker runs a test only once it has received the item after it, or
        the shutdown command, which leaves the test without a next item.  When
        the controller ends the workers after an interrupt, the end of the
        channel to the worker does the same.  The scheduler sends the item
        after a test only once the wave of the test has its verdict.  So a
        test without a verdict and without a next item was released while it
        waited for its wave, in a run that is being stopped, and is to be
        neither run nor reported; or nothing stops the run, and then the test
        is lost: the worker does not find the verdict that its wave has,
        nothing gives one, or a plugin has shut down this worker alone.  Only
        the controller knows whether the run was stopped, so it is told of
        the test (_Controller.pytest_runtestloop).
        """
        if self.worker is not None and nextitem is None:
            wave = self._wave(self._test_of(item))
            if wave is not None and self._verdict(wave) is None:
                item.config.workeroutput[_LEFT_OUT] = (self._test_of(item), _plain(wave))
                return True
        return None

    def take_turn(self, item: pytest.Item, nextitem: pytest.Item | None) -> None:
        """Take note that a test has come, and of a failed one whether it comes with its whole group (open item 28).

        pytest gives each test the one that comes next, and so do the plugins
        that repeat tests.  So the tests come in rows, each of which is what a
        plugin runs in one go: a row ends where another test comes than the
        last one has named, or one that is in the row.  Where a plugin runs a
        test again at once, with the same next one, what its last turn has
        shown still holds.
        """
        test, after = self._test_of(item), self._test_of(nextitem) if isinstance(nextitem, pytest.Item) else None
        if after is not None and (test, after) == self._last_pair:
            return
        if test != self._last_pair[1] or id(item) in self._row:
            self._came.update(self._row.values())
            self._row = {}
        self._last_pair = test, after
        self._with_group = test if self._failures.first(id(item)) is not None and self._comes_whole(test, after) else None
        self._row[id(item)] = test

    def _comes_whole(self, test: str, after: str | None) -> bool:
        """Whether a failed test comes with its whole group once more, as far as the tests before it and the next one show it.

        Every test of the group has to have come in an earlier row, since a
        plugin can run a failed test once more between tests that are new.
        Those that stand before it in the order of the collection have to
        come before it in this row, and the one that follows it there, if
        there is one, has to be the next.  And one of these has to be without
        a failed report: a plugin that runs the failed tests once more comes
        to those that have one as well, also where the stop has skipped such
        a test and a fixture of its module failed in the teardown.
        """
        groups = self.classification.groups
        tests = [other for other in groups if groups[other] == groups[test]]
        place = tests.index(test)
        before, follower = tests[:place], tests[place + 1:place + 2]
        return (
            self._came.issuperset(tests)
            and set(self._row.values()).issuperset(before)
            and follower in ([], [after])
            and not self._had_failure.issuperset(before + follower)
        )

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item: pytest.Item) -> None:
        """Skip a test of a blocked wave, or of a stopped group, before any of its fixtures are set up.

        In a sequential run the tests start in wave order, so the waves
        before this one have finished, but for the limits of open item 28,
        and the wave state gives the verdict.  A worker reads it from the
        channel.  If the verdict is not there, the test has a next item (see
        leave_out): something is broken, and the test is reported as an error
        instead of being run.  Only then comes the stop of the group, so that
        it hides neither that error nor the reason of a block.  It does not
        reach a test that has failed itself, which is none of the remaining
        tests of the group: a plugin can run it once more and say so in no
        report, as the runner of buildkite-test-collector does.  A test that
        was skipped has not failed itself, also where a fixture of its module
        then fails in its teardown.  Where a plugin runs the whole group once
        more, as pytest-stress does, the stop reaches the failed test as
        well, which would run without the tests before it (take_turn).

        A skip is noted with its cause, for the setup report (_put_attribute):
        the wave that caused the block, as the reason names it, or the first
        failed test of the group, with its wave and its group, which are
        those of this test.  The reason of a stop says the kind of a named
        group and of a file group (see classify.title).
        """
        test = self._test_of(item)
        self._skips.pop(test, None)
        wave = self._wave(test)
        if wave is None:
            return
        if self._state is not None:
            cause = self._state.blocked_by(wave)
        else:
            verdict = self._verdict(wave)
            if verdict is None:
                message = f"wave {wave!r} has no verdict, so the test was not run (pytest-waves malfunction)"
                pytest.fail(message, pytrace=False)
            cause = verdict.blocked_by
        if cause is not None:
            self._skips[test] = {"kind": "blocked", "cause": _place(cause, None, None)}
            pytest.skip(f"wave {wave!r} is blocked: wave {cause!r} failed")
        if self._failures.first(id(item)) is not None and test != self._with_group:
            return
        group = self.classification.groups[test]
        failed = self._failures.first(group) if group in self.classification.stops else None
        if failed is not None:
            self._skips[test] = {"kind": "stopped", "cause": _place(group.wave, group, failed)}
            pytest.skip(f"{title(group)} {group.key!r} is stopped: {failed} failed")

    @pytest.hookimpl(wrapper=True, trylast=True)
    def pytest_runtest_makereport(
        self, item: pytest.Item, call: pytest.CallInfo[None]
    ) -> Generator[None, pytest.TestReport, pytest.TestReport]:
        """Put the attribute waves on each report of a test that pytest-waves classified (open item 19).

        It holds the wave and the group of the test and, on the setup report
        of a test that pytest_runtest_setup skipped, the skip that it noted.
        pytest calls pytest_runtest_logreport with a report only once this
        hook has returned it, and a worker sends the report to the controller
        from its own implementation of that hook, so every implementation of
        it, and of the hooks after it, sees the attribute, in the worker and
        in the controller, also where a plugin has made the report anew in
        between (_Around.pytest_runtest_logreport).  The wrapper is
        trylast, so it resumes before every plain and tryfirst wrapper of
        this hook, also those registered before this plugin, such as one in
        the conftest of the root directory, and before the trylast wrappers
        registered before this plugin, and they find the attribute when they
        resume.  pluggy puts each new trylast wrapper first, so a
        trylast wrapper registered after this plugin, which pytest-waves
        registers in pytest_configure, resumes before it and finds none: one
        in a conftest that pytest loads during collection, or one that a
        plugin registers later.  That is an accepted limit (open item 19).
        """
        report = yield
        self._put_attribute(report, self._test_of(item))
        self._made(report, item, call)
        return report

    def complete(self, report: pytest.TestReport) -> None:
        """Put the attribute on a report that is logged without it: a plugin made it, or made one anew from that of pytest."""
        if not hasattr(report, "waves"):
            self._put_attribute(report, self._test(report.nodeid))

    def _put_attribute(self, report: pytest.TestReport, test: str | None) -> None:
        """Put the attribute on a report of this test, on a setup report with the skip of the test, if there is one.

        The note of the skip stays until the test is set up again: a plugin can
        make the setup report anew, which gets the attribute as well, with
        dicts of its own.
        """
        if test is not None:
            skip = deepcopy(self._skips.get(test)) if report.when == "setup" else None
            report.waves = _attribute(self.classification.groups[test], skip)

    def pytest_runtest_logstart(self, nodeid: str) -> None:
        """Take the start of a test, or of an attempt that a plugin makes of it, for the failures that count.

        The controller of a parallel run gets the starts of the workers'
        tests here as well, but it takes no reports here (see
        pytest_runtest_logreport), so nothing rests on them.
        """
        test = self._test(nodeid)
        if test is not None:
            self._failures.start(test)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Take a report of a test that this process runs, for the wave state and for the stop of its group.

        pytest makes the reports of a test, those of its teardown included,
        before the next test starts, and calls this hook with them in the
        process that runs the test.  So a worker knows of every earlier
        failure in the groups it runs.  The controller of a parallel run gets
        the reports of the workers here as well, but it has no classification
        of its own and does nothing with them.

        A test that is not in pytest_runtest_protocol has run once a plugin
        logs its call or its teardown, or a setup that did not pass.  That it
        starts here the report does not say, since a plugin can make one
        itself: of a test that it leaves out, or with a result that it has
        kept.
        """
        test = self._test(report.nodeid, made=hasattr(report, "waves"))
        if test is not None:
            running = self._current()
            itself = test == running and test not in self._skips
            self._failures.add(self.classification.groups[test], test, report, id(self.running) if itself else None)
            if report.failed or report.outcome == "rerun":
                self._had_failure.add(test)
            if test != running and (report.when != "setup" or not report.passed):
                self._over.add(test)

    def _note(self, item: pytest.Item) -> tuple[pytest.Item, str]:
        """The note of a test (_tests), or the one that it gets if it has none.

        A test that a hook has put into the run since the last collection, in
        the place of another or as a copy of it, goes by the node id that it
        has, also where a plugin has the session collect more than once.
        """
        return self._tests.get(id(item)) or (item, item.nodeid)

    def _test_of(self, item: pytest.Item) -> str | None:
        """The node id under which this test was classified, whatever its node id is now, or None if it was not."""
        if self.classification is None:
            return None
        _, test = self._note(item)
        return test if test in self.classification.groups else None

    def _current(self) -> str | None:
        """The node id under which the test in pytest_runtest_protocol was classified, the innermost, or None if there is none."""
        return None if self.running is None else self._test_of(self.running)

    def _test(self, nodeid: str, *, made: bool = False) -> str | None:
        """The test of a start or of a report with this node id, as it was classified, or None for what is of no test.

        It is the test that runs if that has this node id now, which can be
        the one of another test, and otherwise the test that was classified
        under it.  With any other node id, a report that pytest made for a
        test (``made``: it has the attribute waves) is of the test that runs:
        a plugin gave the report alone another node id.
        """
        tests = self.classification.groups if self.classification is not None else ()
        if self.running is not None and (nodeid == self.running.nodeid or made and nodeid not in tests):
            return self._test_of(self.running)
        return nodeid if nodeid in tests else None

    def _wave(self, test: str | None) -> str | None:
        return None if test is None else self.classification.groups[test].wave

    def _verdict(self, wave: str) -> Verdict | None:
        """In a worker: the verdict for the wave, or None if the controller has not written it.

        The worker reads a verdict once and keeps it: a test can remove the
        channel, as one does that empties the temporary directory.
        """
        if wave not in self._verdicts:
            verdict = self._channel.read_verdict(self.classification.waves.index(wave))
            if verdict is None:
                return None
            self._verdicts[wave] = verdict
        return self._verdicts[wave]


_run_key = pytest.StashKey[_Run]()


#: The attribute of each test and collector that a report lists, which keeps its place (_Collection.place) as it is then: a hook can
#: give a test another name later.  It is on the node, not in a dict of the nodes, since before 9.2 pytest hashes a node by its
#: node id, which pytest-xdist 3.8.0 changes with --dist loadgroup; and not in its stash, which is one for all copies that a hook
#: makes with copy.copy.
_PLACE = "_waves_place"

#: How many collectors with one node id report before the check looks whether they lie in each other without end
#: (_Collection.children).
_MANY = 50


class _Around:
    """The hooks around each test and around each report of this process, outside of those of all plugins and conftest files.

    Of the tryfirst wrappers of a hook, pluggy calls the one first that was
    registered last, and pytest registers a conftest file below the root
    directory only when it collects that directory.  So this is registered
    once the collection is over (_Run.pytest_collection_finish).
    """

    def __init__(self, run: _Run) -> None:
        self._run = run

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item: pytest.Item) -> Generator[None, object, object]:
        """Keep the test that runs, for the reports of it: a plugin can give it another node id, or run a test inside another.

        A test has run when this is over, also where a plugin runs it in a way
        of its own and pytest makes no report of it, but not where it ends
        with an exception: _Run.start has refused the test, or it did not come
        to its end.
        """
        run = self._run
        run.before(item)
        around, run.running = run.running, item
        try:
            result = yield
            run.finish(item)
            return result
        finally:
            run.running = around

    @pytest.hookimpl(specname="pytest_runtest_protocol", tryfirst=True)
    def pytest_runtest_protocol_start(self, item: pytest.Item, nextitem: pytest.Item | None) -> bool | None:
        """End the run at a test that is new or out of the order of the waves, and leave out one that waits when the run is stopped.

        In between comes the note of its turn, for the stop of its group.  All
        three (_Run.start, take_turn, leave_out) come before any other hook
        can run the test, but for a tryfirst one that is registered later,
        such as that of a conftest file that a later collection loads.  They
        are not in the wrapper: a plugin can enter the wrappers alone, with an
        object that is no test and never starts.  pytest-asyncio-concurrent
        does so with one that stands for the tests that it runs together.
        """
        self._run.start(item)
        self._run.take_turn(item, nextitem)
        return self._run.leave_out(item, nextitem)

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_logreport(self, report: pytest.TestReport) -> Generator[None, object, object]:
        """Put the attribute waves on a report that has none, before any other implementation of the hook sees it."""
        self._run.complete(report)
        return (yield)


class _Collection:
    """The collection as the check of whole-group selection reads it (open item 21; classify.Collection).

    It keeps a copy of what each collector's report lists, with the collector
    itself, and of a collector that reports again the last one.  What the
    reports list are the tests that pytest runs, so a test or a collector is
    known by the report that lists it (place), not by its node id: a module's
    DoctestModule has the module's node id.  Nor is it known by the object:
    pytest can make two Module objects of one file, with --keep-duplicates,
    with --pyargs for the name of a module and its path, and without an
    option for the node ids of two tests with the path of another file of the
    directory between them.  With --keep-duplicates it can also collect one
    Module twice, with new children each time.  The copy is kept for the
    session (decision 25): a plugin can make a session collect more than
    once, each time with new collector objects below the session, and the
    reports of an earlier collection count like those of the one that ends.
    """

    def __init__(self) -> None:
        #: The file collectors that reported in the session, whatever their reports (open item 25).
        self.files: list[pytest.File] = []
        #: What the last report of each collector lists, by the id() of the collector, which can get another node id later.
        self._children: dict[int, list[pytest.Item | pytest.Collector]] = {}
        #: The collectors that reported, by node id, and the last of them at each place.
        self._reported: dict[str, list[pytest.Collector]] = {}
        self._last: dict[object, pytest.Collector] = {}
        #: The collectors that a report lists, by node id and by place: the last object of each.
        self._listed: dict[str, dict[object, pytest.Collector]] = {}
        #: The name under which the last report at each place lists a test or a collector, which can get another name later as well.
        self._names: dict[object, str] = {}
        #: What a hook gives of a class or of a module in the report of a collector outside of it, by its node id and by place.
        self._given: dict[str, dict[str, dict[object, pytest.Item | pytest.Collector]]] = {"class": {}, "module": {}}
        #: The classes and the modules (_typed) of which the reports tell all that pytest runs, each with the collectors, by id(),
        #: in which the reports list it (_through).
        self._told: dict[tuple[object, str | None], dict[int, pytest.Collector]] = {}
        #: False while a collector other than the session is being collected, and in pytest_collection_modifyitems: it is a collector
        #: of a project or a hook, not pytest itself, that has the session collect then (_in_the_run).  What a hook has it collect at
        #: another time, as in pytest_sessionstart, is taken for what pytest collects (a limit, open item 28).
        self.own = True
        #: The tests to which pytest came, those of the run and those that it was told are left out (pytest_deselected), until it is
        #: asked for them, and the places of the collectors that pytest itself had the session collect, then also of all that is around
        #: those tests.
        self.tests: list[pytest.Item] = []
        self._came: set[object] = set()
        #: The classes and the modules that no report lists and that were collected for the check (_in_file).
        self._apart: set[tuple[str, str | None]] = set()
        #: The errors of the collectors that failed when they were collected for the check (decision 4), by the id() of each.
        self._failed: dict[int, str] = {}

    def add(self, collector: pytest.Collector, children: Sequence[pytest.Item | pytest.Collector]) -> None:
        """Take a copy of what a collector's report lists, and give each node its place there.

        The report of the session lists what the arguments name, so nothing is
        read from it.

        A hook can give a collector in its own report, or in that of one to
        which pytest comes from it, as to have a module run twice: a file is
        collected once more then, and its last report says what it has.  Its
        place is in the report that gave it last, so the places of all that a
        report lists are taken before one of them is given.
        """
        if isinstance(collector, pytest.Session):
            return
        self._children[id(collector)] = list(children)
        self._reported.setdefault(collector.nodeid, []).append(collector)
        self._last[self.place(collector)] = collector
        if self.own:
            self._came.add(self.place(collector))
        before: Counter[object] = Counter()
        places = []
        for child in children:
            label = _label(child)
            places.append(self._place(child, collector, before[label]))
            before[label] += 1
        for child, place in zip(children, places):
            child.__dict__[_PLACE] = place
            self._names[place] = child.name
            if isinstance(child, pytest.Collector):
                self._listed.setdefault(child.nodeid, {})[place] = child
            if child.parent is not collector:  # one of its own is of the groups that it is of itself
                around = {kind: _in_file(holder) for kind, holder in collectors_of_groups(collector).items()}
                for kind, holder in collectors_of_groups(child).items():
                    if holder is child:
                        continue
                    if _in_file(holder) != around.get(kind):
                        self._given[kind].setdefault(holder.nodeid, {})[place] = child
                    through = self._through(collector, holder)
                    if through is not None:
                        self._told.setdefault(_typed(holder), {})[id(through)] = through

    def _through(self, collector: pytest.Collector, holder: pytest.Collector) -> pytest.Collector | None:
        """The collector in which the reports list all that pytest runs of a module or a class of which this one lists something.

        It is the outermost in the file on the way to this one where the
        module or the class is on that way, or a collector around it.  And it
        is the directory of the file, or a collector that the report of its
        own directory has in place of the file, with the node id or the path
        of the file.  None where a hook gives it elsewhere, as in the report
        of another file or of another directory, also of one above that of the
        file: that says nothing of what the module or the class has.
        """
        if _of_directory(collector):
            return collector if _directory(collector) == _directory(holder) else None
        way = [collector, *self._way(collector)]
        in_file = [one for one in way if one is collector or _file(one) == _file(holder)]
        if not {*map(_typed, holder.listchain())}.isdisjoint(map(_typed, in_file)):
            return in_file[-1]
        first, file = way[-1], _collector_of_file(holder)
        directory = self._lister(first)
        if file is None or first is not _collector_of_file(first) or directory is None or _directory(directory) != _directory(first):
            return None
        return first if Path(first.path) == Path(file.path) or first.nodeid == file.nodeid else None

    def of_module(self, modules: Sequence[pytest.Module]) -> list[pytest.Item | pytest.Collector]:
        """What the reports list of a group by module, given the module objects of its selected tests.

        That is each module collector in the run (_in_the_run) with the node
        id that is the key of the group, those that reported before the
        others: the Module of the file, with --doctest-modules its
        DoctestModule, and those of other plugins, which have the node id of
        the file unless the plugin gives them one.  Those of an earlier
        collection of the session are among them (decision 25).  One that a
        plugin makes inside another, with its node id, is read with that one
        as well.  One inside a module of the same path with another node id is
        of the group of that one, and a file that a plugin collects in a
        module is a group of its own.  And it is what a hook gives of the
        module in the report of a collector outside of it, as for a class
        (of_class).
        """
        nodes = [node for node in self._like(modules) if isinstance(node, pytest.Module)]
        nodes = [node for node in nodes if collectors_of_groups(node)["module"].nodeid == modules[0].nodeid]
        return self._with_given("module", modules, nodes)

    def of_class(self, classes: Sequence[pytest.Class]) -> list[pytest.Item | pytest.Collector]:
        """What the reports list of a group by class (open item 28), given the class objects of its selected tests.

        That is each class in the run (_in_the_run) with the node id that is
        the key of the group: one alone, but where a plugin gives several
        classes one node id, as pytest-describe does with a class of one name
        in each of two blocks to which it gives one name.  Of several objects
        of a class (place), it is each that holds a selected test, or for one
        without a report the last that reported, and where none holds one the
        last, with the children of the last that reported.  And it is each
        test, and each collector in the class but a directory (a limit, open
        item 28), that a hook gives in the report of a collector outside of the
        class, as pytest_pycollect_makeitem can give the tests of a class in
        that of the module.  Where the hook gives them in place of the class,
        no report lists the class, and pytest does not collect it.
        """
        holders = {id(self._that_reported(cls)) for cls in classes}
        objects: dict[object, list[pytest.Class]] = {}
        for node in self._like(classes):
            if isinstance(node, pytest.Class):
                objects.setdefault(self.place(node), []).append(node)
        nodes = [node for same in objects.values() for node in [one for one in same if id(one) in holders] or same[-1:]]
        return self._with_given("class", classes, nodes)

    def _with_given(
        self, kind: str, of_selected: Sequence[pytest.Collector], nodes: Iterable[pytest.Collector]
    ) -> list[pytest.Item | pytest.Collector]:
        """These modules or classes of a group, and what a hook gives of them in the report of a collector outside of them.

        A plugin can collect a file in another one as well.  What is in the
        file there counts only where a selected test of the group is in that
        other one: neither pytest nor the check collects it for the others.

        Where no report says which tests the module or the class of a
        selected test has in its file, it is taken itself: where no report
        lists anything of it, as of one that a hook makes for tests that it
        adds, and where a hook gives tests of it in the report of another
        file, and its own has no report and no report lists it.  What a hook
        gives in its place is all that pytest runs of it, and so is what the
        reports have of it through another collector with its node id or with
        that of one around it, as through a module class of a project that
        wraps the module pytest makes, also where that one has a report of its
        own, as with session.genitems.  But the other one, as the
        DoctestModule of a file, is not the module itself.
        """
        files = {_file(one) for one in of_selected}
        paths = {_path(one) for one in of_selected}
        given = self._given[kind].get(of_selected[0].nodeid, {}).items()
        # A directory that a hook makes in one has no place but its path, which does not say whose report lists it.
        given = [one for place, one in given if len(place) > 1 and self._in_the_run(self._last[place[:-1]])]
        nodes, given = ([one for one in some if _file(one) in files or _path(one) not in paths] for some in (nodes, given))
        listed = {_typed(one) for one in nodes}
        for typed, holder in {_typed(one): one for one in of_selected}.items():
            file = _collector_of_file(holder)
            own = file is not None and any(_typed(one) == _typed(file) for one in self._like([file]))
            elsewhere = any(_file(one) == _file(holder) for one in given)
            told = any(map(self._in_the_run, self._told.get(typed, {}).values()))
            if typed not in listed and not told and not (own and elsewhere):
                nodes.append(holder)
        return [*nodes, *given]

    def reports(self) -> int:
        """How many collectors have reported."""
        return len(self._children)

    def collect_around(self, nodes: Sequence[pytest.Collector]) -> None:
        """Collect what has no report and the node id of one of these or of a collector around it below the directories, and the
        same of what these reports list: it can list more of their group.

        pytest does not collect every such collector where the arguments name
        a test: a plugin can give several collectors one node id, and a hook
        can give a test of a class beside the class around its own.  One with
        such a node id in a file with another node id, as a module that a plugin
        makes in one that includes this file, is not collected, and no
        directory is, but for one that a plugin collects as a pytest.File.

        And where a hook gives tests of a module or a class in the report of
        another collector in the file, as where a project sorts the tests of a
        file into sections, any collector in the outermost one around that can
        list more of them: each is collected.  What another collector of the
        file lists, to which pytest does not come from there, is missed (a
        limit, open item 28).
        """
        around = [one for node in nodes for one in node.listchain() if not _of_directory(one)]
        files = {_file(one) for one in around}  # None for a class that a plugin makes in no file, which can have the file in it
        reports = -1
        while reports < self.reports():  # the report of one can list another
            reports = self.reports()
            for nodeid in dict.fromkeys(one.nodeid for one in around):
                for node in self._known(nodeid):
                    if _file(node) in files and not _of_directory(node):
                        self.children(node)  # also one that reported: where it failed to collect here, its error comes again
            for typed in dict.fromkeys(map(_typed, nodes)):
                for one in [*self._told.get(typed, {}).values()]:
                    if _file(one) is not None:  # any other collector in the file can list more
                        self._collect_in(one, set())

    def _collect_in(self, collector: pytest.Collector, read: set[int]) -> None:
        """Collect every collector in this one that has no report.  ``read`` are those read so far, by their id(), since the reports
        can lead back to one of them (add)."""
        read.add(id(collector))
        for child in self.children(collector):
            if isinstance(child, pytest.Collector) and not _of_directory(child) and id(child) not in read:
                self._collect_in(child, read)

    def _like(self, nodes: Sequence[pytest.Collector]) -> list[pytest.Collector]:
        """The collectors in the run with the node id of these, and of these themselves those that reported: a hook can give a
        collector another node id after its report."""
        like = dict.fromkeys([*self._known(nodes[0].nodeid), *(node for node in nodes if id(node) in self._children)])
        return [one for one in like if self._in_the_run(one)]

    def _in_the_run(self, collector: pytest.Collector) -> bool:
        """Whether what a collector's report lists is of the run: pytest came to the collector, or to a test in it.

        A collector of a project, or a hook, can have the session collect a
        module or a class (session.genitems), and give in a report of its own
        the tests that it finds, some of them, or others that it makes.  That
        report counts, and the one of the module or the class does not, but
        where a report that counts lists that one, or where a test in it is in
        the run all the same, selected or told to pytest as left out, as one
        that the hook adds at the end.  Of such a test that a plugin leaves
        out without a word nothing is known (a limit, open item 28).  pytest
        itself has the session collect nothing while it collects another
        collector than the session, and nothing in
        pytest_collection_modifyitems.
        """
        first = [collector, *self._way(collector)][-1]
        place = self.place(self._lister(first) or first)
        if place not in self._came:
            for around in map(self.place, self.tests):
                self._came.update(around[:end] for end in range(1, len(around)))
            self.tests.clear()
        return place in self._came

    def _known(self, nodeid: str) -> list[pytest.Collector]:
        """The collectors with this node id that reported, in the order of their reports, then those that a report lists, of each
        place the last object."""
        return [*self._reported.get(nodeid, []), *self._listed.get(nodeid, {}).values()]

    def listed(self, node: pytest.Item | pytest.Collector) -> bool:
        """Whether a report lists it."""
        return _PLACE in node.__dict__

    def apart(self, item: pytest.Item) -> bool:
        """Whether a module or a class around it was collected for the check though no report lists that one: then its report
        lists the test anew, at another place."""
        return bool(self._apart) and any(_in_file(one) in self._apart for one in item.listchain())

    def _way(self, node: pytest.Collector) -> list[pytest.Collector]:
        """The collectors below the directories by whose reports pytest comes to this one: the one that lists it, or another object
        of it, and so on, each once, since the reports can lead back to one of them (add); none where no report lists it."""
        way: dict[int, pytest.Collector] = {}
        lister = self._lister(node)
        while lister is not None and not _of_directory(lister) and id(lister) not in way:
            way[id(lister)] = lister
            lister = self._lister(lister)
        return [*way.values()]

    def _lister(self, node: pytest.Item | pytest.Collector) -> pytest.Collector | None:
        """The collector whose report lists a node below the directories, or another object of it; None where no report does."""
        place = self.place(node)
        return self._last[place[:-1]] if len(place) > 1 and self._in_a_report(node) else None

    def _in_a_report(self, node: pytest.Item | pytest.Collector) -> bool:
        """Whether a report lists it, or another object of it."""
        return self.listed(node) or self.place(node) in self._listed.get(node.nodeid, {})

    def lists(self, file: pytest.File, node: pytest.File) -> bool:
        """Whether pytest comes to another file from this one, to it or to a collector with its node id: it finds that one by the path
        of the first.

        By a path pytest finds what the report of the directory lists with it,
        and the module that it makes itself of a file: it does not find a
        collector that a hook adds in another one, nor a file or a module of a
        class of its own that a hook adds and that no plugin collects.
        """
        first = [way[-1] for way in map(self._way, self._like([node])) if way]
        return any(one.path == file.path and (type(one) is pytest.Module or self._in_a_report(one)) for one in first)

    def in_another(self, file: pytest.File) -> bool:
        """Whether the reports have the file in another collector with its path, which pytest finds by it, as one that a plugin puts
        around each file."""
        return any(one.path == file.path for one in self._way(file))

    def other_directory(self, kind: str, nodes: Sequence[pytest.Item | pytest.Collector], path: Path) -> Path | None:
        """The directory to run for these, of a group of a kind, where pytest does not find all of them by this path of their file.

        A hook can give a module so, as to run its tests against two backends,
        each with the fixtures of a directory.  By its path pytest finds the
        module only in the report of its own directory, so it is the directory
        around all whose reports lead to these.  Where a hook gives only tests
        of the file in the report of another directory, its path runs them
        all, but not where that one is above the file: pytest collects it on
        the way.  Nor does it find a test that has another path in the
        directory of the file, as that of a file of data beside it.  None as
        well where no path is around all, as on two drives (Windows).
        """
        directories, elsewhere = [], False
        for node in nodes:
            first = [node, *self._way(node)][-1]
            lister = self._lister(first)
            if lister is None:  # a hook added it, or one around it
                continue
            directories.append(lister.path)
            holder = collectors_of_groups(node)[kind]
            whole = holder is node
            by = Path(first.path) if whole and isinstance(first, pytest.File) else path  # of several files that include it, one will do
            found = first.path == by and lister.path == by.parent
            elsewhere |= not found and (whole or _file(first) == _file(holder) and path.is_relative_to(lister.path))
        try:
            return Path(os.path.commonpath(directories)) if elsewhere else None
        except ValueError:
            return None

    def name(self, node: pytest.Item | pytest.Collector) -> str | None:
        """The name by which pytest finds the node, or None where the report of the collector around it does not list it.

        It is the one in the report.  A plugin can give the node another at
        the end of the collection, as pytest-pyspec does to show it.
        """
        place = self.place(node)
        return self._names[place] if self._way(node) and place[:-1] == self.place(node.parent) else None

    def reported(self, collector: pytest.Collector) -> bool:
        """Whether its children are known without collecting it."""
        return id(self._that_reported(collector)) in self._children

    def children(self, collector: pytest.Collector) -> list[pytest.Item | pytest.Collector]:
        """The children of a collector as its report listed them.

        A collector that has no report is collected now, for the check: its
        tests are not added to the session, so they are neither run nor
        counted.  Where another object of the collector (place) reported, in
        this collection or in an earlier one of the session (decision 25), it
        is not collected again, since its hooks and warnings would come twice:
        the children of the last one that did are taken.

        A collector that fails to collect leaves the tests of the group
        unknown, a configuration error (decision 4); one whose collection is
        skipped has no children.  A collector that failed to collect here
        stays failed: its failed report counts as one, with no children, so
        this is asked first, and whenever the check reaches it again, at a
        later end of the collection or in a later collection of the session,
        the error comes again, without collecting it again.  Where a hook ends
        the run in a way of its own, as with a UsageError, the collector has no
        report, so a plugin that has the session collect once more all the
        same, as --looponfail of pytest-xdist does, gets that end again.

        A hook can make a collector anew in each report of one in it, as a
        module in that of its class.  pytest has not come to it, and the check
        would collect one in the other without end.  So once many with one node
        id have reported, one to which three of them lead has no children.
        """
        collector = self._that_reported(collector)
        if id(collector) not in self._children:
            many = len({*map(id, self._reported.get(collector.nodeid, []))}) > _MANY
            if many and [one.nodeid for one in self._way(collector)].count(collector.nodeid) > 2:
                return []
            if not self.listed(collector):
                self._apart.add(_in_file(collector))
            try:
                report = collect_one_node(collector)
            except (KeyboardInterrupt, Exit, pytest.UsageError, pytest.Session.Failed):
                self._children.pop(id(collector), None)
                raise  # pytest ends the run with it in a way of its own
            except BaseException as error:  # pytest makes no report of it, and would end the run with an internal error
                if id(collector) not in self._children:  # it came before pytest_collectstart of pytest-waves
                    self.add(collector, [])
                text = pytest.ExceptionInfo.from_exception(error).exconly()
                report = pytest.CollectReport(collector.nodeid, "failed", text, [])
            if report.failed:
                lines = re.split(r"\n(?=\S)", report.longreprtext)[-1].splitlines()  # the last line, and what is indented below it
                self._failed[id(collector)] = (
                    f"{collector.nodeid}: collected to find the tests of a group that allows no partial selection, "
                    "and it failed to collect" + (f": {' '.join(line.strip() for line in lines)}" if lines else "")
                )
        if id(collector) in self._failed:
            raise pytest.UsageError(self._failed[id(collector)])
        return self._children[id(collector)]

    def _that_reported(self, collector: pytest.Collector) -> pytest.Collector:
        """The object of the collector whose report counts: itself, or where it has none the last other that has one."""
        return collector if id(collector) in self._children else self._last.get(self.place(collector), collector)

    def place(self, node: pytest.Item | pytest.Collector) -> tuple[object, ...]:
        """What tells a test or a collector from every other, also from one with its node id: two objects of one have one place.

        It is the place of the collector whose report lists the node, with
        the label of the node and its number among those of the report with
        that label.  The number tells them apart: pytest-describe can give
        several blocks of a module or a class one name, and stacked
        parametrize decorators two cases of a function.  A node that no report
        lists, as a test that a hook adds, has the place of the first with its
        label in the collector around it.  Two with one label have one place
        if no report lists them, as two files of one node id and one type, or
        if the reports of two collectors of one directory do (open item 28).
        """
        return node.__dict__.get(_PLACE) or self._place(node, node.parent, 0)

    def _place(self, node: pytest.Item | pytest.Collector, around: pytest.Collector | None, number: int) -> tuple[object, ...]:
        """The place of a node in the report of a collector.  It begins with the path of the last directory on the way there by the
        reports: what is above that one does not count."""
        if isinstance(node, pytest.Session):
            return ()
        if isinstance(node, pytest.Directory):
            return (node.path,)
        if isinstance(node, pytest.File) and isinstance(around, pytest.Session):  # of a module in no package, with --pyargs
            return (_directory(node), (_label(node), number))
        return (*self.place(around), (_label(node), number))


def _file(node: pytest.Item | pytest.Collector) -> str | None:
    """The node id of the file that a node is in, or None: a file that a plugin collects in another is in that one."""
    file = _collector_of_file(node)
    return None if file is None else file.nodeid


def _directory(node: pytest.Item | pytest.Collector) -> Path:
    """The directory of the file that a node is in, or that in which a plugin makes a class in no file.  A hook can give a str as
    the path of a collector."""
    file = _collector_of_file(node)
    return Path(node.path) if file is None else Path(file.path).parent


def _collector_of_file(node: pytest.Item | pytest.Collector) -> pytest.Collector | None:
    """The collector of the file that a node is in: the outermost below the directories, which need not be a pytest.File."""
    for one in node.listchain():
        if isinstance(one, pytest.File):
            return one
        if isinstance(one, pytest.Collector) and not isinstance(one, (pytest.Session, pytest.Directory)) and not os.path.isdir(one.path):
            return one
    return None


def _of_directory(node: pytest.Item | pytest.Collector) -> bool:
    """Whether it is the session or the collector of a directory, for which a plugin can make one that is no pytest.Directory."""
    if isinstance(node, (pytest.Session, pytest.Directory)):
        return True
    return not isinstance(node, pytest.File) and str(node.path) != str(node.parent.path) and os.path.isdir(node.path)


def _in_file(node: pytest.Item | pytest.Collector) -> tuple[str, str | None]:
    """The node id of a node and that of its file: a file that a plugin collects in another as well has the same node ids there."""
    return node.nodeid, _file(node)


def _typed(node: pytest.Item | pytest.Collector) -> tuple[object, str | None]:
    """The same with the type of a file (_label), of which several collectors can have one node id, and with whether it is a class:
    a hook can give another collector the node id of one."""
    return _label(node) if isinstance(node, pytest.File) else (node.nodeid, isinstance(node, pytest.Class)), _file(node)


def _path(node: pytest.Item | pytest.Collector) -> object:
    """The path of the nearest file that a node is in, or None: that of a file that a plugin collects in another as well is one
    in both, and that of a class can be another."""
    file = node.getparent(pytest.File) or _collector_of_file(node)
    return None if file is None else file.path


def _label(node: pytest.Item | pytest.Collector) -> object:
    """What the place of a node calls it (_Collection.place): its node id and its name, but a file by its node id and its type.

    A hook can make a class with the name of another, or with the node id of
    another, as to run its tests with a second backend.  With --pyargs, the
    name of a module and its path can make two objects of one file with two
    names, and with --doctest-modules, the DoctestModule and the Module of a
    file have one node id.  The type is given by its names: a hook that has
    the class of its collector in its body makes a new type at each call.
    """
    if isinstance(node, pytest.File):
        return node.nodeid, type(node).__module__, type(node).__qualname__
    return node.nodeid, node.name


class _Controller:
    """The controller of a parallel run.

    pytest-xdist calls its hooks in the process that distributes the tests
    and nowhere else.  Without pytest-xdist they are unknown to pytest, which
    is why they are optional.  pytest calls pytest_sessionstart,
    pytest_runtestloop, pytest_runtest_logstart and pytest_runtest_logreport
    in every run, but a sequential run has no scheduler and no worker that
    leaves out a test, so nothing here is used in it.
    """

    def __init__(self, config: pytest.Config) -> None:
        self._config = config
        self._channel: Channel | None = None
        self._workers = 0
        self._scheduler: WaveScheduling | None = None
        #: The session, whose count of failed collection reports the scheduler reads.  Set when it starts.
        self._session: pytest.Session | None = None
        #: The tests that workers have left out: the worker, the test and its wave.
        self._left_out: list[tuple[str, str, str]] = []
        #: Whether a worker has gone down with an error, which ends the run.
        self._crashed = False

    def pytest_sessionstart(self, session: pytest.Session) -> None:
        """Keep the session for the scheduler, which stops a run with collection errors (open item 18)."""
        self._session = session

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node: WorkerController) -> None:
        """Tell a worker that is about to start where the channel is and which number it has."""
        if self._channel is None:
            self._channel = Channel.create()
            # pytest runs this cleanup after the session-finish hooks, in which pytest-xdist shuts down
            # the workers.  It also runs it when the session failed to start and those hooks were skipped.
            self._config.add_cleanup(self._channel.remove)
        node.workerinput[_CHANNEL] = str(self._channel.directory)
        # The number tells the files of the worker apart from those of the others.  Its id cannot
        # serve that purpose: the user may have chosen it, and then it need not be a valid file name.
        node.workerinput[_WORKER] = self._workers
        self._workers += 1

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_make_scheduler(self, config: pytest.Config) -> WaveScheduling | None:
        """Take the distribution of the tests over from pytest-xdist if the waves are declared.

        pytest-xdist asks for the scheduler after it has started the workers
        and before it takes in any of their test lists, so this rests on the
        configuration alone.  Without a declaration of waves, the run is left
        alone or ends with a configuration error, and pytest-xdist
        distributes the tests itself.  The scheduler gets the stop of a run
        with collection errors, which it makes before it hands out any test
        (while no worker sends its test list again: open item 26), and keeps
        the configuration, as the schedulers of pytest-xdist do, for plugins
        that read it in pytest_handlecrashitem (open item 22).
        """
        if not config.getini("waves"):
            return None
        self._scheduler = WaveScheduling(
            config, self._workers, self._channel, partial(_stop_after_collection_errors, self._session)
        )
        return self._scheduler

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node: WorkerController, ids: Sequence[str]) -> None:
        """End the run with the configuration error that the worker found, if any.

        pytest-xdist calls this before it hands the tests of the worker to its
        scheduler, so no test has run, unless a plugin makes a worker end a
        collection more than once: its later call can come after tests have
        been sent (an accepted limit, open item 26).  A run without a
        declaration of waves comes here as well: pytest-waves does not
        distribute its tests, but a marker on one of them is still an error.
        Otherwise the scheduler gets the worker's classification.  All workers
        that collected the same tests have the same one, and the scheduler
        ends the run if the tests differ.

        pytest-xdist does not call this once it has begun to stop the run, as
        it does for -x after a collection error.  The run then ends as stopped,
        and the configuration error is not reported (open item 11).  A run
        with collection errors is stopped later, by the scheduler, once it
        has compared the test lists of all workers (open item 18).
        """
        classification = self._channel.read_classification(node.workerinput[_WORKER])
        if self._scheduler is not None:
            self._scheduler.classification = classification

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Give the report of a worker's test to the scheduler, which decides the verdicts from the reports.

        In a sequential run, and in a run without the scheduler, there is nothing to do.
        """
        if self._scheduler is not None:
            self._scheduler.add_report(report)

    def pytest_runtest_logstart(self, nodeid: str, location: tuple[str, int | None, str]) -> None:
        """Tell the scheduler that a worker has started a test.

        pytest calls this hook before the setup of a test, and a worker sends
        it on the same channel as any event of its going down, and before it.
        So when the controller handles a worker that went down, the scheduler
        knows whether the worker had started the first test it has not
        finished.  In a sequential run, and in a run without the scheduler,
        there is nothing to do.
        """
        if self._scheduler is not None:
            self._scheduler.add_start(nodeid)

    @pytest.hookimpl(optionalhook=True, wrapper=True)
    def pytest_handlecrashitem(self, crashitem: str, report: pytest.TestReport) -> Generator[None, object, object]:
        """Put the attribute waves on the report of a worker crash, which pytest-xdist makes here (open item 19).

        The report carries nothing from the worker.  pytest-xdist calls this
        hook with it before it reports the test, so the attribute comes from
        the classification of the scheduler.  It is set before the
        implementations that are not wrappers run, and before the wrappers
        that pluggy enters after this one: every trylast wrapper, and the
        plain wrappers registered before this plugin.  A tryfirst wrapper,
        and a plain wrapper registered after this plugin, find it only after
        their yield, an accepted limit (open item 19); every implementation
        of pytest_runtest_logreport finds it.  The hook is firstresult: an
        implementation that returns a value ends the call, also one that a
        plugin registers after this one, which pluggy calls first.  A wrapper
        runs whatever they return.  The crash item is never a test that
        pytest-waves skips, so the skip is None.  In a run without the
        scheduler there is nothing to do.
        """
        if self._scheduler is not None:
            report.waves = _attribute(self._scheduler.classification.groups[crashitem], None)
        return (yield)

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: WorkerController, error: object | None) -> None:
        """Report an error for a worker that went down with an error and has no crash item.

        pytest-xdist reports the crash item of a worker that went down as
        failed, and asks the scheduler for it after this hook.  A worker that
        was not running a test of a wave that has started has none: it had
        no item left, it waited with a test of a later wave, it had the tests
        of a blocked wave, or it was between two tests.  pytest-xdist then
        reports no failure, and the run would end without the later waves as
        if it had passed.  So the worker gets a failed collection report, as
        pytest-xdist gives a worker that collected different tests.  A worker
        that exits normally comes here with no error.

        A worker that ended the run with a configuration error (_Run._end)
        comes here with its output, and the run ends with that error.
        """
        if _ERROR in getattr(node, "workeroutput", {}):  # a worker that has crashed has no output
            raise pytest.UsageError(node.workeroutput[_ERROR])
        if error is None and _LEFT_OUT in node.workeroutput:
            self._left_out.append((node.workerinput["workerid"], *node.workeroutput[_LEFT_OUT]))
        self._crashed = self._crashed or error is not None
        if error is None or self._scheduler is None or self._scheduler.crash_item(node) is not None:
            return
        worker = node.workerinput["workerid"]
        message = f"worker {worker} went down with no test running on it: {error}"
        self._config.hook.pytest_collectreport(report=pytest.CollectReport(worker, "failed", message, []))

    @pytest.hookimpl(wrapper=True, trylast=True)
    def pytest_runtestloop(self) -> Generator[None, object, object]:
        """Report an error for each test that a worker left out in a run that was not stopped (open item 4).

        A worker leaves out the last test it was sent if it finds no verdict
        for the wave of the test (_Run.leave_out).  That is right only in a
        run that is being stopped.  Any other run could pass although the
        test was neither run nor reported: a test has emptied the temporary
        directory, and the channel is gone; a plugin has shut down this
        worker alone while it waited; or a hook has given pytest-xdist
        another scheduler, and nothing gives a verdict.

        At the end of a run that it has stopped, pytest-xdist raises an
        exception here, and only where a worker has crashed does it not.
        Such a crash is a failure, unless the scheduler is another one: then
        nothing may have reported it, and the run could pass.  The errors
        come before the wrappers of other plugins go on, which may read how
        many tests have failed.
        """
        result = yield
        if not self._crashed or not self._session.testsfailed:
            for worker, test, wave in self._left_out:
                message = f"worker {worker} did not run {test}: it did not find the verdict for wave {wave!r} in {self._channel.directory}"
                report = pytest.CollectReport(worker, "failed", message, [])
                self._config.hook.pytest_collectreport(report=report)
        return result


def _attribute(group: Group, skip: dict[str, object] | None) -> dict[str, object]:
    """The value of the attribute waves for a report of a test of ``group``, a new dict (open item 19).

    It is built of dict, str and None only: a worker sends the report to the
    controller through execnet, which sends nothing else.
    """
    return {"wave": _plain(group.wave), "group": _group(group), "skip": skip}


def _group(group: Group) -> dict[str, str]:
    """The group as the attribute gives it, in a new dict: its kind and its key."""
    return {"kind": group.kind, "key": _plain(group.key)}


def _place(wave: str, group: Group | None, test: str | None) -> dict[str, object]:
    """The cause of a skip, as a place in the terms of the attribute: a wave, a group or None, a test or None.

    The most specific of them that is not None names what caused the skip.
    """
    return {"wave": _plain(wave), "group": None if group is None else _group(group), "test": test}


def _plain(name: str) -> str:
    """The name of a wave or a group as a plain str.

    The markers accept a subclass of str as a name, such as a member of an
    enum.StrEnum, and execnet cannot send one: a worker would fail at its
    first report.  str.__str__ gives the same characters as a plain str,
    whatever the subclass makes of str(): for a member of an enum.Enum with
    str as its other base, str() gives the name of its class and member.
    """
    return str.__str__(name)


def _put_in_order(items: list[pytest.Item], classification: Classification) -> None:
    """Sort the tests by wave and, within a wave, group after group.

    Each group takes the place of its first test.  The tests of a group keep
    the order pytest gave them.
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
    """Print the plan instead of running the tests, or stop a run that has collection errors or whose tests a hook has changed.

    With --waves-plan no test runs, whatever else pytest-waves does in the
    run: even when pytest-waves is turned off or leaves the run alone.  There
    is no plan then, and one line says why.  When collection errors make
    pytest stop the run, that is, without --continue-on-collection-errors,
    nothing is printed, and pytest is left to stop it.  With the option, the
    plan is printed: it runs no test, so the collection errors do not stop it.

    Without --waves-plan, a sequential run that pytest-waves takes part in
    runs no test when collection has errors (open item 18).  This hook is
    where pytest stops such a run itself, in its own implementation, which
    comes later, unless the option is given.  With the option, pytest-waves
    stops it here, the same way, but not --collect-only, which lists the
    tests and runs none.  A parallel run is stopped by its scheduler
    (scheduler.py): the controller collects nothing, and a worker runs only
    the tests that the scheduler sends it.

    A run that the collection errors do not stop ends here with a
    configuration error if a hook has changed the tests since pytest-waves
    put them in order (_Run.compare; open item 28), also with --waves-plan
    and --collect-only.  In a parallel run, each worker looks at its own
    tests, unless its collection had errors.
    """
    config = session.config
    run = config.stash.get(_run_key, None)
    runs_no_test = config.getoption("waves_plan") or config.getoption("collectonly")
    if run is not None and run.sequential and config.getoption("continue_on_collection_errors") and not runs_no_test:
        _stop_after_collection_errors(session)
    in_worker = run is not None and run.worker is not None
    if session.testsfailed and (in_worker or not config.getoption("continue_on_collection_errors")):
        return None  # pytest stops the run because of the collection errors, or the scheduler does
    if run is not None:
        run.compare(session.items, config)
    if not config.getoption("waves_plan"):
        return None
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


def _stop_after_collection_errors(session: pytest.Session) -> None:
    """End the run before any test runs if collection has errors, as pytest ends it without the option.

    A test that failed to collect has no known wave: the marker of a module
    that could not be imported is in that module, and a class that fails to
    collect hides the markers of its tests.  So neither the outcome of a wave
    nor the verdicts of the waves after it could be decided (open item 18).
    The message is pytest's own, from the same count of failed collection
    reports, and a line before it says why pytest-waves stops the run.

    The count is that of every failure so far, so this is right where no
    test has run yet: at the start of the run phase of a sequential run,
    and in the scheduler of a parallel run while each worker sends its test
    list once.  When a plugin makes a worker send its list again, the
    scheduler calls this again after tests have been sent, and it takes a
    test that has failed by then for a collection error and ends the run
    (an accepted limit, open item 26).  And a failed report of its own that
    a plugin has logged by then counts as well, and stops the run (a limit,
    open item 28).
    """
    errors = session.testsfailed
    if not errors:
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_line("pytest-waves runs no test: a test that failed to collect has no known wave")
    raise session.Interrupted(f"{errors} error{'s' if errors != 1 else ''} during collection")


def _plan(classification: Classification, items: Sequence[pytest.Item]) -> Iterator[str]:
    """The lines of the plan: every wave with its groups, every group with its tests.

    A group that stops at its first failure, and one that allows no partial
    selection, say so after their key (open items 17 and 21).
    """
    stops, wholes = classification.stops, classification.wholes
    for wave in classification.waves:
        yield f"wave {wave} (continue on failure)" if wave in classification.continue_on_failure else f"wave {wave}"
        tests: dict[Group, list[str]] = {}
        for item in items:
            group = classification.groups[item.nodeid]
            if group.wave == wave:
                tests.setdefault(group, []).append(item.nodeid)
        for group, nodeids in tests.items():
            line = f"  {title(group)} {group.key}"
            flags = [flag for flag, groups in [("stop on failure", stops), ("no partial selection", wholes)] if group in groups]
            yield f"{line} ({', '.join(flags)})" if flags else line
            yield from (f"    {nodeid}" for nodeid in nodeids)
