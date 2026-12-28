"""Scheduler: hands the groups of a parallel run to the workers.

pytest-xdist asks the plugin for it, and from then on calls it with what the
workers report (section 2 of docs/design/pytest-waves-architecture.md).  It
compares the test lists of the workers, sends each group to one worker, sees
when every test of a wave has finished (the barrier) and parks workers on the
first test of a later wave until that wave has its verdict.  It writes the
verdicts into the channel, where the workers read them: the verdict for the
first wave before it sends any test, and the verdict for each later wave at
the barrier before it.  The controller gives it the reports of the tests, and
from them the wave state decides the verdicts.

A worker runs an item only once it has received the item after it, or the
shutdown command: pytest needs the next test to know which fixtures to tear
down.  So a worker always has the test it is to run plus a next item.  A
parked worker has only its parked test, and waits for the item after it.

When pytest stops the run, as with -x, or a worker crashes, pytest-xdist sends
the shutdown command to every worker and goes on passing on what the workers
report until they have exited.  From then on, and already when a worker that
waits with a test of a later wave has gone down, the scheduler writes no
verdict, so no wave starts, and a test that the shutdown command releases
without a verdict is neither run nor reported.  Nothing is sent to a worker
that is shutting down, and a send that fails is taken as the worker having
gone down.  For a worker that crashed, the scheduler names the test that
pytest-xdist reports as failed: the test the worker was running, if it had
started, its wave had started and the stop of its group did not skip it.
pytest-xdist passes the scheduler to pytest_handlecrashitem, where a
plugin can read the configuration through it and ask for that test to be
run again.  The scheduler refuses, as the schedulers of pytest-xdist that
cannot run a test again do: a worker crash ends the run (open item 22).

A run with collection errors runs no test (open item 18).  pytest-xdist
calls schedule once every worker has sent its test list, which
add_node_collection has compared with the first, and only once, unless a
plugin makes a worker send its list again, an accepted limit (open item 26).
So that is where the scheduler stops such a run, with the stop that the
controller gives it, before it writes any verdict.
"""
from __future__ import annotations

import difflib
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

import pytest

from pytest_waves.channel import Channel
from pytest_waves.classify import Classification, Group, unknown
from pytest_waves.state import Failures, WaveState

if TYPE_CHECKING:
    from xdist.workermanage import WorkerController


class WaveScheduling:
    """The scheduler that pytest-xdist uses when pytest-waves distributes the tests.

    pytest-xdist reads the four properties and makes the calls below; the
    names are those of its scheduler interface.  Plugins reach the scheduler
    in pytest_handlecrashitem: they read config, which the schedulers of
    pytest-xdist keep as well, and may call mark_test_pending.  Tests are
    known by their index in the test list, which is the same in every worker.
    """

    def __init__(
        self, config: pytest.Config, workers: int, channel: Channel, stop_after_collection_errors: Callable[[], None]
    ) -> None:
        #: The configuration of the run.  pytest-xdist does not read it, but plugins do, through the scheduler
        #: that pytest-xdist passes to pytest_handlecrashitem, as from the schedulers of pytest-xdist.
        self.config = config
        #: The number of workers that pytest-xdist starts.  Collection is complete when each has sent its tests.
        self._workers = workers
        #: Where the workers find the verdicts.
        self._channel = channel
        #: Ends the run if collection has errors, and does nothing otherwise.  The controller gives it.  It
        #: takes every failure counted so far for a collection error, which holds while schedule is called
        #: once, before any test has run (open item 26), and while no plugin of the controller has logged a
        #: failed report of its own by then (open item 28).
        self._stop_after_collection_errors = stop_after_collection_errors
        #: The classification that the controller read from the channel.  It must be set before ``schedule``.
        self.classification: Classification | None = None
        #: The test list of each worker, in the order in which the lists arrived.
        self._collections: dict[WorkerController, list[str]] = {}
        #: For each worker: the items it was sent and has not finished, in the order it runs them.
        self._sent: dict[WorkerController, list[int]] = {}
        #: For each worker: the tests of its group that it has not been sent yet.
        self._rest: dict[WorkerController, list[int]] = {}
        # Set by the first call of schedule.  For each wave, in run order: the groups that no
        # worker has taken, in collection order; and the number of tests that have not finished.
        self._unassigned: list[list[list[int]]] = []
        self._unfinished: list[int] | None = None
        #: The wave of each test, as its position in run order.
        self._wave: list[int] = []
        #: The current wave: the first one that has not finished.  It has its verdict.
        self._current = 0
        #: The failures of all tests, for the wave state and for the crash item.
        self._failures = Failures()
        #: Decides the verdicts from the failures.  Set by the first call of schedule.
        self._state: WaveState | None = None
        #: The tests that a worker has started, by node id: the controller tells the scheduler of each, and the
        #: first report of a test says it as well (add_report).
        self._started: set[str] = set()

    @property
    def nodes(self) -> list[WorkerController]:
        """The workers that have started and have not exited."""
        return list(self._sent)

    @property
    def collection_is_completed(self) -> bool:
        """Whether every worker has sent its test list."""
        return len(self._collections) >= self._workers

    @property
    def tests_finished(self) -> bool:
        """Whether every test has finished.

        pytest-xdist sends the shutdown command to every worker as soon as
        this is true.  Parked workers have one item, which they have not run,
        so this must not become true while any test is still to finish.
        """
        return self._unfinished is not None and not any(self._unfinished)

    @property
    def has_pending(self) -> bool:
        """Whether the tests have been handed out and some have not finished."""
        return self._unfinished is not None and any(self._unfinished)

    def add_node(self, node: WorkerController) -> None:
        """A worker has started.  It collects its tests by itself."""
        self._sent[node] = []
        self._rest[node] = []

    def add_node_collection(self, node: WorkerController, collection: Sequence[str], *_: object) -> None:
        """Take the test list of a worker, and end the run if it differs from the first one.

        From 3.9.0 on, pytest-xdist passes another argument, the names of
        the groups of --dist loadgroup, which this scheduler does not need
        (open item 9).
        """
        tests = list(collection)
        if self._collections:
            first, first_tests = next(iter(self._collections.items()))
            if tests != first_tests:
                raise pytest.UsageError(_difference(_id(first), first_tests, _id(node), tests))
        self._collections[node] = tests

    def schedule(self) -> None:
        """Start handing out the tests.  pytest-xdist calls this once every worker has sent its test list.

        First the run ends if collection has errors (open item 18).  By now
        pytest-xdist has passed on the failed collection reports of every
        worker, which pytest counts as failures, and it has given every test
        list to add_node_collection, which compares it with the first.  So a
        configuration error or workers that collected different tests have
        ended the run already.  Compared here, as the schedulers of
        pytest-xdist compare them, the lists would only be compared after the
        stop.  pytest-xdist calls this only once, before any test has run
        (architecture section 4), so every failure counted by now is a
        collection error, unless a plugin of the controller has logged a
        failed report of its own, which stops the run as well (a limit, open
        item 28).  An accepted limit (open item 26): a worker that a plugin
        makes end a collection more than once sends its list again, and this
        is then called again, after tests have been sent.  If a test has
        failed by then, the stop takes it for a collection error and ends the
        run; if none has, the tests are planned and sent again.
        """
        self._stop_after_collection_errors()
        self._plan()
        self._give_verdict()
        self._pass_finished_waves()
        self._send()

    def add_report(self, report: pytest.TestReport) -> None:
        """Take a report of a test, for the outcome of its wave and for the crash item.

        A worker sends all the reports of a test before the event that the
        test has finished.  So when the last test of a wave has finished, the
        scheduler has every report of the wave.  The first failure of a group
        that stops at its first failure is needed for the crash item: the
        worker that runs the group skips the tests after it.

        A worker sends only the reports of the test that it runs, the first
        one that it has not finished.  So its report counts for the test that
        stood at this place in the worker's list, also with another node id,
        which a hook can have given to the test, and that test has started.
        Any other report is that of a worker crash, one that a plugin of the
        controller made, or one that a worker sends once it has finished all
        its tests: it counts for the test of its node id, and for none if
        there is no such test (open item 28).
        """
        test = report.nodeid
        sent = self._sent.get(getattr(report, "node", None))
        if sent:
            test = self._collections[report.node][sent[0]]
            self._started.add(test)
        elif self.classification is None or test not in self.classification.groups:
            return
        self._failures.add(self.classification.groups[test], test, report)

    def mark_test_complete(self, node: WorkerController, item_index: int, duration: float = 0) -> None:
        """A worker has finished a test: its reports have all arrived.

        No later report takes back its failures, also not that of another
        test with its node id (open item 28).
        """
        self._sent[node].remove(item_index)
        self._failures.start(self._collections[node][item_index])
        self._unfinished[self._wave[item_index]] -= 1
        self._pass_finished_waves()
        self._send()

    def remove_node(self, node: WorkerController) -> str | None:
        """A worker has exited, or it went down with an error.

        Return the test that pytest-xdist reports as failed for the worker,
        or None (see crash_item).  A worker that exits normally after the
        shutdown command has finished the items it was sent before that
        command, so there is none: a parked test that the shutdown command
        releases without a verdict is left out, not run, and its completion
        event arrives as well.  An item sent after that command would be
        left, but it never started, so there is none for it either, and
        pytest-xdist's check at a normal exit, which expects none, does not
        notice it.

        An accepted limit (open item 27): a worker can end its session by
        itself before the shutdown command, as pytest.exit() in one of its
        hooks makes it do, and exit normally.  How the run ends depends on
        what the worker held, and so on the order of the workers' events.
        The tests that it was sent and had not started are left, and nothing
        sends them to another worker: the run does not end while another
        worker is parked on a later wave, whose verdict waits for that of
        their wave, and where none is parked, it ends with pytest-xdist's
        internal error for a run that has no worker left.  A test that it
        had started is returned here, and pytest-xdist's check at a normal
        exit ends the run with an internal error.  A worker that ends after
        it has sent its test list and before it is sent a test is sent
        nothing, and the run passes.  pytest.exit() without a return code,
        or with 2, ends the worker with the exit status of an interrupt
        instead, and with 4 the controller of pytest-xdist 3.9.0 takes it
        for a usage error.
        """
        crash_item = self.crash_item(node)
        del self._sent[node]
        del self._rest[node]
        return crash_item

    def crash_item(self, node: WorkerController) -> str | None:
        """The test that pytest-xdist reports as failed if the worker goes down now, or None.

        That is the first item that the worker was sent and has not finished,
        but only if the worker has started it and its wave has started.  A
        worker that goes down between two tests has received the next test
        without starting it, and a parked test has not started either.  The
        tests of a blocked wave start, but they do not run: a blocked wave has
        not started.  Nor does a test that the stop of its group skips: a
        later test of a stopping group whose first failed test is another
        one.  The failed test itself was running.  The controller handles the
        reports of a test before any later event of the same worker, such as
        the start of its next test or its going down, so the first failure of
        the group is known by then.  The controller reports an error for a
        worker that goes down with an error and has no crash item.
        """
        sent = self._sent.get(node)
        if not sent:
            return None
        test = self._collections[node][sent[0]]
        if test not in self._started:
            return None  # the worker went down before it started the test, which never ran
        wave = self._wave[sent[0]]
        if wave > self._current or self._state.blocked_by(self.classification.waves[wave]) is not None:
            return None
        group = self.classification.groups[test]
        if group in self.classification.stops and self._failures.first(group) not in (None, test):
            return None  # the stop of its group skipped the test, which never ran
        return test

    def add_start(self, nodeid: str) -> None:
        """Take the start of a test: a worker has begun to set it up.

        A worker tells the controller of the start of a test before any event
        of its going down, so the scheduler knows of it when it is asked for
        the crash item.  A plugin that runs a failed test again tells of the
        start of each attempt as well, and a failure counts only if its
        attempt is not run again (see state.Failures).  A test to which a hook
        has given another node id before its start is known here only from its
        first report on (add_report).
        """
        self._started.add(nodeid)
        self._failures.start(nodeid)

    def remove_pending_tests_from_node(self, node: WorkerController, indices: Sequence[int]) -> None:
        """pytest-xdist calls this only after the steal command, which this scheduler does not send."""
        raise NotImplementedError

    def mark_test_pending(self, item: str) -> None:
        """Refuse to run a crashed test again: a worker crash ends the run (open item 22).

        pytest-xdist never calls this.  A plugin may, in pytest_handlecrashitem,
        to have the test that a worker was running when it crashed run again,
        as pytest-rerunfailures does.  The scheduler does not run a crashed
        test again, since a worker crash ends the run (open item 10).  If this
        did not raise, such a plugin could report the crash as a rerun, and
        unless the test then ran again and failed, the crash would disappear
        and the run could pass.  The schedulers of pytest-xdist that cannot
        run a test again raise this error too, and pytest-rerunfailures then
        leaves the test failed.
        """
        raise NotImplementedError

    def _plan(self) -> None:
        """Arrange the tests by wave and group, as the classification of a single worker gives them."""
        assert self.classification is not None
        tests = next(iter(self._collections.values()))
        position = {wave: index for index, wave in enumerate(self.classification.waves)}
        groups: dict[Group, list[int]] = {}
        for index, nodeid in enumerate(tests):
            if nodeid not in self.classification.groups:
                raise unknown(nodeid)  # a hook changed the tests before the worker sent its list
            groups.setdefault(self.classification.groups[nodeid], []).append(index)
        self._unassigned = [[] for _ in position]
        self._unfinished = [0 for _ in position]
        for group, indices in groups.items():
            self._unassigned[position[group.wave]].append(indices)
            self._unfinished[position[group.wave]] += len(indices)
        self._wave = [position[self.classification.groups[nodeid].wave] for nodeid in tests]
        self._state = WaveState(self.classification.waves, self.classification.continue_on_failure, self._failures)

    def _pass_finished_waves(self) -> None:
        """Go on to the next wave when every test of the current one has finished: the barrier.

        The next wave gets its verdict before any worker is sent one of its
        tests, or the item after a test of it that waits.  A wave without
        tests finishes as soon as it gets its verdict.  Once the run is being
        shut down, no wave gets its verdict any more.
        """
        while self._current < len(self._unfinished) and not self._unfinished[self._current]:
            if self._stopping:
                return  # the run ends: a test released by the shutdown command is to find no verdict
            self._current += 1
            if self._current < len(self._unfinished):
                self._give_verdict()

    @property
    def _stopping(self) -> bool:
        """Whether the run is being shut down: every worker is shutting down, or a parked one is.

        pytest-xdist sends the shutdown command to every worker at once when
        pytest stops the run or a worker crashes, and then goes on passing on
        reports and completion events until every worker has exited.  The
        scheduler sends the shutdown command itself only to a worker for which
        no group is left, never to one that has a test of a later wave or
        waits with one.  So as long as a verdict or an item is still to come,
        the workers are all shutting down only if pytest-xdist has shut them
        down or they have gone down by themselves; either way the run is
        ending.  A parked worker is shutting down only if pytest-xdist has
        shut them all down or it went down by itself (or if a plugin has shut
        it down; none is known to do so: open item 28).  Its flag is set as
        soon as its channel closes, before the controller handles that: until
        then, the barrier could be reached, and the next wave would start
        although the run is ending.  The parked test never started, so it is
        no crash item, and the worker gets an error, either way.

        This stops the verdicts.  Items stop for each worker on its own, when
        it is shutting down (_send_one).
        """
        return all(node.shutting_down for node in self.nodes) or any(
            node.shutting_down and sent and self._wave[sent[0]] > self._current for node, sent in self._sent.items()
        )

    def _give_verdict(self) -> None:
        """Write the verdict for the current wave into the channel.

        The waves before it have finished, so the wave state has all it needs.
        """
        wave = self.classification.waves[self._current]
        self._channel.write_verdict(self._current, self._state.blocked_by(wave))

    def _send(self) -> None:
        """Send every worker what it needs to go on.

        First every worker gets a test to run, and only then the item after
        it, so that the groups of a wave are spread over the workers.
        """
        for _ in range(2):
            for node in self.nodes:
                self._send_one(node)

    def _send_one(self, node: WorkerController) -> None:
        """Send the worker its next item, or the shutdown command if there is none left for it.

        Nothing is sent to a worker that is shutting down: it has received the
        shutdown command or gone down, so it would never run an item sent
        now.  pytest-xdist's check at a normal exit would not notice such an
        item, since it never starts; the crash test checks the commands that
        the workers are sent.  A send to a worker whose process has exited
        can fail before its flag is set, with OSError.  That is taken as the
        worker having gone down: pytest-xdist handles that when it hears of
        it.  The shutdown command does the same by itself.
        """
        sent = self._sent[node]
        if node.shutting_down or len(sent) == 2:
            return
        if sent and self._wave[sent[0]] > self._current:
            return  # parked: nothing is sent until the wave of its test has its verdict
        rest = self._rest[node]
        if not rest:
            rest.extend(self._take_group())
        if not rest:
            node.shutdown()
            return
        item = rest[0]
        try:
            node.send_runtest_some([item])
        except OSError:
            return  # the worker has gone down
        rest.remove(item)
        sent.append(item)

    def _take_group(self) -> list[int]:
        """A group that no worker has taken, from the current wave or else from the nearest later wave.

        Taking a group from a later wave parks the worker.  A group from a more
        distant wave could leave no worker for the nearer one.
        """
        for groups in self._unassigned[self._current :]:
            if groups:
                return groups.pop(0)
        return []


def _id(node: WorkerController) -> str:
    return node.workerinput["workerid"]


def _difference(first: str, tests: list[str], other: str, other_tests: list[str]) -> str:
    """The message for two workers that collected different tests."""
    lines = difflib.unified_diff(tests, other_tests, fromfile=first, tofile=other, lineterm="")
    return "\n".join([f"workers {first} and {other} collected different tests:", *lines])
