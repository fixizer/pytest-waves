"""Helpers of the functional tests.

A test builds a small project with ``pytester`` and runs pytest on it through
the ``run`` fixture.  Every test that has to hold in a sequential and in a
parallel run alike (section 6 of docs/design/pytest-waves-architecture.md)
goes through ``run``, so the way of running is chosen in one place.  So far it
is the sequential run only.
"""
from __future__ import annotations

from collections.abc import Callable

import pytest

pytest_plugins = "pytester"


class _Recorder:
    """Plugin of the inner run: keeps each test report with the status pytest gives it."""

    def __init__(self) -> None:
        self.reports: list[tuple[pytest.TestReport, str]] = []

    def pytest_configure(self, config: pytest.Config) -> None:
        self._config = config

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        status = self._config.hook.pytest_report_teststatus(report=report, config=self._config)[0]
        self.reports.append((report, status))


class Run:
    """What one pytest run did."""

    def __init__(self, result: pytest.RunResult, reports: list[tuple[pytest.TestReport, str]]) -> None:
        self.ret = result.ret
        self.stdout = result.stdout
        self.stderr = result.stderr
        self._reports = reports

    @property
    def order(self) -> list[str]:
        """Node ids of the tests that were run or skipped, in that order."""
        return list(dict.fromkeys(report.nodeid for report, _ in self._reports))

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
    def skip_reasons(self) -> dict[str, str]:
        """Reason of each skipped test."""
        return {
            report.nodeid: report.longrepr[2].removeprefix("Skipped: ")
            for report, status in self._reports
            if status == "skipped"
        }

    @property
    def errors(self) -> list[str]:
        """The errors pytest ended with instead of running, as it prints them."""
        return [line for line in self.stderr.lines if line.startswith("ERROR: ")]

    @property
    def plan(self) -> dict[str, list[tuple[str, list[str]]]]:
        """The printed plan: for each wave its groups in order, each with its tests in order."""
        plan: dict[str, list[tuple[str, list[str]]]] = {}
        for line in self.stdout.lines:
            if line.startswith("wave "):
                groups = plan.setdefault(line.split()[1], [])
            elif not plan:
                continue
            elif line.startswith("  group "):
                groups.append((line.removeprefix("  group "), []))
            elif line.startswith("    "):
                groups[-1][1].append(line.strip())
            else:
                break
        return plan

    @property
    def no_plan(self) -> list[str]:
        """The lines that say why no plan is printed."""
        return [line for line in self.stdout.lines if line.startswith("no plan: ")]


@pytest.fixture
def run(pytester: pytest.Pytester) -> Callable[..., Run]:
    """Run pytest on the project in the pytester directory."""

    def run(*args: str) -> Run:
        recorder = _Recorder()
        result = pytester.runpytest_inprocess(*args, plugins=[recorder])
        return Run(result, recorder.reports)

    return run
