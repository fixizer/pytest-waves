"""Helpers for the functional tests.

A test builds a small project with ``pytester`` and runs pytest on it through
the ``run`` fixture.  Every test that must hold in sequential and parallel
runs alike (section 6 of docs/design/pytest-waves-architecture.md) goes
through ``run``, so the way of running is chosen in one place.

``run`` runs pytest sequentially.  A module whose tests hold in a parallel run
as well asks for both ways:

    pytestmark = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

Section 7 of the architecture says from which stage on a set of tests runs
both ways.  The tests that run only in parallel are in test_parallel.py and
test_channel.py, and a few in test_changes.py and test_reruns.py; they pass
``-n`` themselves.
One in test_whole.py, on the node ids that pytest-xdist changes, asks for the
parallel way alone.

The parallel runs need pytest-xdist (CLAUDE.md says how to set it up).  Its
controller runs here, in the test process, and starts the workers as
separate processes.

A run that has not ended after ``TIME_LIMIT`` seconds is interrupted, where
the platform allows it (not on Windows).  A parallel run can hang: when a
worker waits for an item that the scheduler never sends, the controller waits
for that worker.  The interruption turns such a hang into a failed test, so
that the other tests, and the mutation check, go on.
"""
from __future__ import annotations

import contextlib
import importlib.util
import signal
import sys
from collections.abc import Iterator, Sequence

import pytest

pytest_plugins = "pytester"

#: The number of workers in a parallel run.  Two are enough for every worker to have another one beside it.
WORKERS = 2

#: How long a run may take, in seconds.  The runs of these tests take a few seconds at most.
TIME_LIMIT = 20


def pytest_configure(config: pytest.Config) -> None:
    if importlib.util.find_spec("xdist") is None:
        raise pytest.UsageError(
            "the tests of pytest-waves need pytest-xdist: pip install -e . pytest-xdist (CLAUDE.md, When implementing)"
        )


class _Recorder:
    """Plugin of the inner run: keeps each test report with the status pytest gives it.

    In a parallel run it is a plugin of the controller.
    """

    def __init__(self) -> None:
        self.reports: list[tuple[pytest.TestReport, str]] = []
        self.workers: list[str] = []
        self.collection_errors: list[str] = []
        self.collection_reports: list[pytest.CollectReport] = []

    def pytest_configure(self, config: pytest.Config) -> None:
        self._config = config

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        status = self._config.hook.pytest_report_teststatus(report=report, config=self._config)[0]
        self.reports.append((report, status))

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        self.collection_reports.append(report)
        if report.failed:
            self.collection_errors.append(report.nodeid)

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node) -> None:
        """pytest-xdist is about to start this worker."""
        self.workers.append(node.workerinput["workerid"])


class Run:
    """What one pytest run did."""

    #: What stands for the attribute ``waves`` of a report that does not have it.  It is not None, so that a
    #: test tells such a report from one that has the attribute with the value None.
    NO_ATTRIBUTE = "no attribute"

    def __init__(self, result: pytest.RunResult, recorder: _Recorder) -> None:
        self.ret = result.ret
        self.stdout = result.stdout
        self.stderr = result.stderr
        self._reports = recorder.reports
        #: The workers that were started, for example ``["gw0", "gw1"]``.  Empty in a sequential run.
        #: A worker that pytest-xdist starts in place of one that crashed is in the list as well.
        self.workers = recorder.workers
        #: The node ids of the failed collection reports.  Besides the files that could not be
        #: collected, they name the workers that pytest-waves reports an error for.
        self.collection_errors = recorder.collection_errors
        self._collection_reports = recorder.collection_reports

    @property
    def order(self) -> list[str]:
        """Node ids of the tests that were run or skipped, in the order of their first reports.

        In a parallel run this is the order in which the reports reached the
        controller.  For tests of different workers, it means little.
        """
        return list(dict.fromkeys(report.nodeid for report, _ in self._reports))

    @property
    def worker_orders(self) -> list[list[str]]:
        """What each process ran or skipped, in the order it did so.

        A sequential run has one process.  In a parallel run, every worker that
        got a test has its own list.  The list of lists is sorted, because which
        worker takes which tests is not fixed.
        """
        orders: dict[str | None, dict[str, None]] = {}
        for report, _ in self._reports:
            # pytest-xdist marks each report with the id of the worker it comes from.
            orders.setdefault(getattr(report, "worker_id", None), {})[report.nodeid] = None
        return sorted(list(order) for order in orders.values())

    def worker_of(self, nodeid: str) -> str | None:
        """The id of the worker that reported the test, or None in a sequential run."""
        return next(getattr(report, "worker_id", None) for report, _ in self._reports if report.nodeid == nodeid)

    def ran_together(self, *nodeids: str) -> bool:
        """Whether one process ran these tests one right after the other, in this order."""
        for order in self.worker_orders:
            if nodeids[0] in order:
                start = order.index(nodeids[0])
                return order[start : start + len(nodeids)] == list(nodeids)
        return False

    @property
    def times(self) -> dict[str, tuple[float, float]]:
        """When each test began and ended: the start of its setup and the end of its teardown.

        The times are those of the clock of the machine, so the times of
        different workers can be compared.
        """
        times: dict[str, tuple[float, float]] = {}
        for report, _ in self._reports:
            start = times[report.nodeid][0] if report.nodeid in times else report.start
            times[report.nodeid] = (start, report.stop)
        return times

    @property
    def durations(self) -> dict[str, float]:
        """The duration of each test as pytest measures it: setup, call and teardown together."""
        durations: dict[str, float] = {}
        for report, _ in self._reports:
            durations[report.nodeid] = durations.get(report.nodeid, 0) + report.duration
        return durations

    @property
    def outcomes(self) -> dict[str, str]:
        """Outcome of each test in pytest's words, for example ``passed`` or ``passed, error``."""
        outcomes: dict[str, list[str]] = {}
        for report, status in self._reports:
            statuses = outcomes.setdefault(report.nodeid, [])
            if status:
                statuses.append(status)
        return {nodeid: ", ".join(statuses) for nodeid, statuses in outcomes.items()}

    @property
    def attributes(self) -> dict[tuple[str, str], object]:
        """The attribute ``waves`` of each test report, by node id and phase; ``NO_ATTRIBUTE`` for a report without it.

        The phase is that of the report: ``setup``, ``call`` or ``teardown``, or ``???`` for the report
        that pytest-xdist makes in the controller for the test of a worker that crashed.  In a parallel
        run these are the reports as the controller rebuilt them from what the workers sent.
        """
        return {
            (report.nodeid, report.when): getattr(report, "waves", self.NO_ATTRIBUTE) for report, _ in self._reports
        }

    @property
    def reports(self) -> list[tuple[str, str, str, object]]:
        """Each test report in the order in which it came: the node id, the phase, the outcome, and the attribute ``waves``.

        For runs in which two tests report under one node id; phase and attribute are those of ``attributes``.
        """
        return [
            (report.nodeid, report.when, report.outcome, getattr(report, "waves", self.NO_ATTRIBUTE))
            for report, _ in self._reports
        ]

    @property
    def collection_attributes(self) -> list[object]:
        """The attribute ``waves`` of each collection report that the process of the run saw, or ``NO_ATTRIBUTE``.

        A sequential run sees every collection report.  In a parallel run, the workers pass on to the
        controller only the collection reports that failed; the error that pytest-waves reports for a
        worker is one of them as well.
        """
        return [getattr(report, "waves", self.NO_ATTRIBUTE) for report in self._collection_reports]

    @property
    def skip_reasons(self) -> dict[str, str]:
        """The skip reason of each skipped test."""
        return {
            report.nodeid: report.longrepr[2].removeprefix("Skipped: ")
            for report, status in self._reports
            if status == "skipped"
        }

    @property
    def errors(self) -> list[str]:
        """The errors that pytest ended with instead of running the tests, as it prints them."""
        return [line for line in self.stderr.lines if line.startswith("ERROR: ")]

    @property
    def plan(self) -> dict[str, list[tuple[str, list[str]]]]:
        """The printed plan: for each wave its groups in order, each with its tests in order.

        A group is given as its line says it, without the leading "group ": the key, or for a named
        group and a file group, which say their kind, "named group <key>" or "file group <key>".
        """
        plan: dict[str, list[tuple[str, list[str]]]] = {}
        for line in self.stdout.lines:
            if line.startswith("wave "):
                groups = plan.setdefault(line.split()[1], [])
            elif not plan:
                continue
            elif line.startswith(("  group ", "  named group ", "  file group ")):
                groups.append((line[2:].removeprefix("group "), []))
            elif line.startswith("    "):
                groups[-1][1].append(line.strip())
            else:
                break
        return plan

    @property
    def no_plan(self) -> list[str]:
        """The lines that say why no plan is printed."""
        return [line for line in self.stdout.lines if line.startswith("no plan: ")]


class Runner:
    """Runs pytest on the project in the pytester directory, in one of the two ways."""

    def __init__(self, pytester: pytest.Pytester, *, parallel: bool) -> None:
        self._pytester = pytester
        #: Whether the runs are parallel, for the few things that a test expects to differ.
        self.parallel = parallel

    def __call__(
        self, *args: str, plugins: Sequence[object] = (), no_reraise_ctrlc: bool = False, internal_error: bool = False
    ) -> Run:
        """Run pytest with these arguments.  ``plugins`` are additional plugins of the inner run.

        A run that ends with an interrupt raises KeyboardInterrupt again in the test, as pytester does,
        unless ``no_reraise_ctrlc`` is true: then it is a run that ended with exit code 2.  A run that ends
        with an internal error fails the test, whose outcomes can look right all the same, unless
        ``internal_error`` is true.
        """
        if self.parallel:
            args = ("-n", str(WORKERS), *args)
        recorder = _Recorder()
        with _time_limit(TIME_LIMIT):
            result = self._pytester.runpytest_inprocess(
                *args, plugins=[recorder, *plugins], no_reraise_ctrlc=no_reraise_ctrlc
            )
        assert internal_error or result.ret != pytest.ExitCode.INTERNAL_ERROR, "the run ended with an internal error"
        return Run(result, recorder)


class Hung(Exception):
    """A run did not end within its time limit."""


@contextlib.contextmanager
def _time_limit(seconds: float) -> Iterator[None]:
    """Interrupt what runs inside after ``seconds``, if the platform has the signal for it.

    The run is in this process, so it is interrupted with an exception.  In a
    parallel run, the controller ends the run with an internal error and shuts
    the workers down.
    """
    if not hasattr(signal, "SIGALRM"):
        yield
        return

    def interrupt(signum: int, frame: object) -> None:
        raise Hung(f"the run did not end within {seconds} seconds")

    previous = signal.signal(signal.SIGALRM, interrupt)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


@pytest.fixture(autouse=True)
def _no_bytecode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let no run of a test write bytecode, so that none takes that of an earlier file for a later one.

    A test can write one file twice within a second.  pytest 9.0.0 then takes
    the bytecode of the first for that of the second if the two have one size:
    it compares the size and the whole second of the time.
    """
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")  # for the workers, and for a run in a process of its own


@pytest.fixture
def run(request: pytest.FixtureRequest, pytester: pytest.Pytester) -> Runner:
    """Run pytest on the project in the pytester directory: ``run(*args)`` returns a ``Run``."""
    return Runner(pytester, parallel=getattr(request, "param", "sequential") == "parallel")
