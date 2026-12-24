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
a copy of the children of every collector's report, and the collectors that
node ids left uncollected in a module that is checked, or that a plugin made
in a class that is checked, are collected for the check.

A failure counts, for its wave and for the stop of its group, only if a
plugin does not run its attempt again (state.py; open item 28).
"""
from __future__ import annotations

import sys
from collections.abc import Generator, Iterable, Iterator, Sequence
from functools import partial
from typing import TYPE_CHECKING

import pytest
from _pytest.runner import collect_one_node

from pytest_waves.channel import Channel, Verdict
from pytest_waves.classify import Classification, Group, classify, title
from pytest_waves.scheduler import WaveScheduling
from pytest_waves.state import Failures, WaveState

if TYPE_CHECKING:
    from xdist.workermanage import WorkerController

#: The keys under which a worker of a parallel run finds, in its input, the directory
#: of the channel and the number that the controller gave it.
_CHANNEL = "waves_channel"
_WORKER = "waves_worker"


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
        #: The failures of the tests that this process ran, for the wave state and for the stop of a group.
        self._failures = Failures()
        #: The skip of each test that this process skipped, with its cause, until the setup report takes it.
        self._skips: dict[str, dict[str, object]] = {}
        #: The children of the collectors' reports, for whole-group selection (open item 21).  The copy
        #: is kept for the session: the reports of an earlier collection of the session count (decision 25).
        self._collection = _Collection()
        #: The exception that was pending when the wrapper of pytest_collection_modifyitems was entered
        #: in the collection that is under way (decision 15): None if there was none, and where the
        #: wrapper was never entered.  pytest_collection_finish resets it once it is read.
        self._pending: BaseException | None = None

    @pytest.hookimpl(wrapper=True, trylast=True)
    def pytest_make_collect_report(self, collector: pytest.Collector) -> Generator[None, pytest.CollectReport, pytest.CollectReport]:
        """Copy the children of every collector's report, for whole-group selection (open item 21).

        The copy is kept with the collector, not under its node id: a
        module's DoctestModule has the module's node id.  The wrapper is
        trylast, so it resumes before the plain wrapper of --lf, which drops
        tests from a module's report, in place: a copy keeps them.
        """
        report = yield
        self._collection.add(collector, report.result)
        return report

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
        """
        self._pending = sys.exc_info()[1]
        return (yield)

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
            collection = self._collection if self._whole(session) else None
            self._pending = None
            self.classification = classify(session.config, session.items, collection, self._collection.files())
        except pytest.UsageError as error:
            if self.worker is None:
                raise
            # Every worker finds the error, and the controller of pytest-xdist 3.8.0 sees a worker
            # that exits with it only as a worker that has exited.  So the worker carries on, and
            # the controller ends the run with the error, once.
            self._channel.write_configuration_error(self.worker, str(error))
            return
        if self.classification is not None:
            if self.worker is not None:
                self._channel.write_classification(self.worker, self.classification)
            else:
                self._state = WaveState(
                    self.classification.waves, self.classification.continue_on_failure, self._failures
                )
            _put_in_order(session.items, self.classification)

    @property
    def sequential(self) -> bool:
        """Whether this process is a sequential run that pytest-waves takes part in.

        Only such a run has a wave state: a worker reads the verdicts from the
        channel, the controller of a parallel run collects nothing, and a run
        that pytest-waves leaves alone has no classification.
        """
        return self._state is not None

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_protocol(self, item: pytest.Item, nextitem: pytest.Item | None) -> bool | None:
        """In a worker, leave out a test released without a next item before its wave had a verdict.

        A worker runs a test only once it has received the item after it, or
        the shutdown command, which leaves the test without a next item.  When
        the controller ends the workers after an interrupt, the end of the
        channel to the worker does the same.  The scheduler sends the item
        after a test only once the wave of the test has its verdict.  So a
        test without a verdict and without a next item was released while it
        waited for its wave: the run is being stopped, and the test is neither
        run nor reported.
        """
        if self.worker is not None and nextitem is None:
            wave = self._wave(item.nodeid)
            if wave is not None and self._verdict(wave) is None:
                return True
        return None

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item: pytest.Item) -> None:
        """Skip a test of a blocked wave, or of a stopped group, before any of its fixtures are set up.

        In a sequential run the tests are in wave order, so the waves before
        this one have finished, and the wave state gives the verdict.  A
        worker reads it from the channel.  If the verdict is not there, the
        test has a next item (see pytest_runtest_protocol): something is
        broken, and the test is reported as an error instead of being run.
        Only then comes the stop of the group, so that it hides neither that
        error nor the reason of a block.

        A skip is noted with its cause, for the setup report (see
        pytest_runtest_makereport): the wave that caused the block, as the
        reason names it, or the first failed test of the group, with its wave
        and its group, which are those of this test.  The reason of a stop
        says the kind of a named group and of a file group (see classify.title).
        """
        wave = self._wave(item.nodeid)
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
            self._skips[item.nodeid] = {"kind": "blocked", "cause": _place(cause, None, None)}
            pytest.skip(f"wave {wave!r} is blocked: wave {cause!r} failed")
        group = self.classification.groups[item.nodeid]
        failed = self._failures.first(group) if group in self.classification.stops else None
        if failed is not None:
            self._skips[item.nodeid] = {"kind": "stopped", "cause": _place(group.wave, group, failed)}
            pytest.skip(f"{title(group)} {group.key!r} is stopped: {failed} failed")

    @pytest.hookimpl(wrapper=True, trylast=True)
    def pytest_runtest_makereport(self, item: pytest.Item) -> Generator[None, pytest.TestReport, pytest.TestReport]:
        """Put the attribute waves on each report of a test that pytest-waves classified (open item 19).

        It holds the wave and the group of the test and, on the setup report
        of a test that pytest_runtest_setup skipped, the skip that it noted:
        the setup report is the first report that pytest makes after that
        hook, so it takes the note.  pytest calls pytest_runtest_logreport
        with a report only once this hook has returned it, and a worker sends
        the report to the controller from its own implementation of that
        hook, so every implementation of it, and of the hooks after it, sees
        the attribute, in the worker and in the controller.  The wrapper is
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
        group = self.classification.groups.get(item.nodeid) if self.classification is not None else None
        if group is not None:
            report.waves = _attribute(group, self._skips.pop(item.nodeid, None))
        return report

    def pytest_runtest_logstart(self, nodeid: str) -> None:
        """Take the start of a test, or of an attempt that a plugin makes of it, for the failures that count.

        The controller of a parallel run gets the starts of the workers'
        tests here as well, but it takes no reports here (see
        pytest_runtest_logreport), so nothing rests on them.
        """
        self._failures.start(nodeid)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Take a report of a test that this process runs, for the wave state and for the stop of its group.

        pytest makes the reports of a test, those of its teardown included,
        before the next test starts, and calls this hook with them in the
        process that runs the test.  So a worker knows of every earlier
        failure in the groups it runs.  The controller of a parallel run gets
        the reports of the workers here as well, but it has no classification
        of its own and does nothing with them.
        """
        group = self.classification.groups.get(report.nodeid) if self.classification is not None else None
        if group is not None:
            self._failures.add(group, report)

    def _wave(self, nodeid: str) -> str | None:
        if self.classification is None:
            return None
        group = self.classification.groups.get(nodeid)
        return group.wave if group is not None else None

    def _verdict(self, wave: str) -> Verdict | None:
        """In a worker: the verdict for the wave, or None if the controller has not written it."""
        return self._channel.read_verdict(self.classification.waves.index(wave))


_run_key = pytest.StashKey[_Run]()


class _Collection:
    """The collection as the check of whole-group selection reads it (open item 21; classify.Collection).

    It keeps a copy of the children of each collector's report with the
    collector itself, from its last report.  Node ids do not tell collectors
    apart: a module's DoctestModule has the module's node id, with
    --keep-duplicates pytest can make two Module objects of one file, or
    collect one twice, with new children each time, and with --pyargs it
    makes two for the name of a module and its path.  The copy is kept for
    the session (decision 25): a plugin can make a session collect more than
    once, each time with new collector objects below the session, and the
    reports of an earlier collection count like those of the one that ends.
    """

    def __init__(self) -> None:
        self._children: dict[pytest.Collector, list[pytest.Item | pytest.Collector]] = {}
        #: The collectors that reported, by node id.
        self._reported: dict[str, list[pytest.Collector]] = {}
        #: The collectors that failed when they were collected for the check, each with its error (decision 4).
        self._failed: dict[pytest.Collector, str] = {}

    def add(self, collector: pytest.Collector, children: Sequence[pytest.Item | pytest.Collector]) -> None:
        """Take a copy of the children of a collector's report."""
        self._children[collector] = list(children)
        self._reported.setdefault(collector.nodeid, []).append(collector)

    def files(self) -> list[pytest.File]:
        """The file collectors that reported in the session, whatever their reports (open item 25)."""
        return [node for nodes in self._reported.values() for node in nodes if isinstance(node, pytest.File)]

    def modules(self, nodeid: str) -> list[pytest.Module]:
        """The module collectors of the file whose node id this is, in the order of their reports.

        That is the Module, with --doctest-modules its DoctestModule, and
        the module collectors of other plugins, which all have the node id of
        the file.  Those of an earlier collection of the session are among
        them (decision 25).
        """
        return [node for node in self._reported.get(nodeid, []) if isinstance(node, pytest.Module)]

    def children(self, collector: pytest.Collector) -> list[pytest.Item | pytest.Collector]:
        """The children of a collector as its report listed them.

        A collector whose node id has no report is collected now, for the
        check: its tests are not added to the session, so they are neither
        run nor counted.  One whose node id has a report is not collected
        again, since its hooks and warnings would come twice: another object
        of the collector (_chain) reported, in this collection
        (--keep-duplicates, --pyargs) or in an earlier one of the session
        (decision 25), and the children of the last one that did are taken.
        Where the reports of the node id are those of other collectors only,
        as of the module around a collector to which a plugin gives the
        module's node id, it counts as one without children (open item 28).
        A collector that fails to collect leaves the tests of the group
        unknown, a configuration error (decision 4); one whose collection is
        skipped has no children.  A collector that failed to collect here
        stays failed: its failed report is a report of its node id as well,
        with no children, so it is asked first, and whenever the check
        reaches it again, at a later end of the collection or in a later
        collection of the session, the error comes again, without collecting
        it again.
        """
        if collector in self._failed:
            raise pytest.UsageError(self._failed[collector])
        if collector in self._children:
            return self._children[collector]
        if collector.nodeid in self._reported:
            same = [other for other in self._reported[collector.nodeid] if _chain(other) == _chain(collector)]
            return self.children(same[-1]) if same else []
        report = collect_one_node(collector)
        if report.failed:
            lines = report.longreprtext.splitlines()  # none for a failure without a text
            self._failed[collector] = (
                f"{collector.nodeid}: collected to find the tests of a group that allows no partial selection, "
                "and it failed to collect" + (f": {lines[-1]}" if lines else "")
            )
            raise pytest.UsageError(self._failed[collector])
        return self._children[collector]


class _Controller:
    """The controller of a parallel run.

    pytest-xdist calls its hooks in the process that distributes the tests
    and nowhere else.  Without pytest-xdist they are unknown to pytest, which
    is why they are optional.  pytest calls pytest_sessionstart and
    pytest_runtest_logreport in every run, but without the scheduler nothing
    uses what they do, so in a sequential run nothing here is used.
    """

    def __init__(self, config: pytest.Config) -> None:
        self._config = config
        self._channel: Channel | None = None
        self._workers = 0
        self._scheduler: WaveScheduling | None = None
        #: The session, whose count of failed collection reports the scheduler reads.  Set when it starts.
        self._session: pytest.Session | None = None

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
        """
        if error is None or self._scheduler is None or self._scheduler.crash_item(node) is not None:
            return
        worker = node.workerinput["workerid"]
        message = f"worker {worker} went down with no test running on it: {error}"
        self._config.hook.pytest_collectreport(report=pytest.CollectReport(worker, "failed", message, []))


def _chain(collector: pytest.Collector) -> list[tuple[str, ...]]:
    """What tells a collector from the others with its node id: the type of its file, and the type and the name of each
    collector below the file down to it, or below the session where no file is above it.

    Two objects of one file can have other directories above them, and
    another name: with --pyargs, where one argument is the name of the module
    and another its path.  The types are compared by their names: a hook that
    has the class of its collector in its body makes a new type at each call.
    """
    nodes = collector.listchain()
    nodes = nodes[next((place for place, node in enumerate(nodes) if isinstance(node, pytest.File)), 0) :]
    names = ["", *(node.name for node in nodes[1:])]  # not the name of the file
    return [(type(node).__module__, type(node).__qualname__, name) for node, name in zip(nodes, names)]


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
    """Print the plan instead of running the tests, or stop a sequential run that has collection errors.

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
    """
    config = session.config
    run = config.stash.get(_run_key, None)
    if not config.getoption("waves_plan"):
        if (
            run is not None
            and run.sequential
            and config.getoption("continue_on_collection_errors")
            and not config.getoption("collectonly")
        ):
            _stop_after_collection_errors(session)
        return None
    if session.testsfailed and not config.getoption("continue_on_collection_errors"):
        return None  # pytest stops the run because of the collection errors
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
    (an accepted limit, open item 26).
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
            group = classification.groups.get(item.nodeid)
            if group is not None and group.wave == wave:
                tests.setdefault(group, []).append(item.nodeid)
        for group, nodeids in tests.items():
            line = f"  {title(group)} {group.key}"
            flags = [flag for flag, groups in [("stop on failure", stops), ("no partial selection", wholes)] if group in groups]
            yield f"{line} ({', '.join(flags)})" if flags else line
            yield from (f"    {nodeid}" for nodeid in nodeids)
